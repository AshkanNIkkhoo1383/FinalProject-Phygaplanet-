from django import forms
from django.db.models import Q
from django.contrib.auth import get_user_model

from shop.models import Product
from shop_memory.models import (
    KnowledgeDocument,
    HumanHandoffRequest,
    LLMConfiguration,
    ProductMemory,
    RequestedProduct,
    ShopAnnouncement,
    ShopSupportTicket,
)


class KnowledgeDocumentForm(forms.ModelForm):
    tags_text = forms.CharField(
        label="برچسب‌ها",
        required=False,
        widget=forms.Textarea(attrs={
            "rows": 2,
            "placeholder": "مثلاً: Rock, Vinyl, Gift",
        }),
        help_text="برچسب‌ها را با کاما جدا کن.",
    )

    class Meta:
        model = KnowledgeDocument
        fields = [
            "title", "knowledge_type", "question", "answer",
            "content", "source", "priority", 
            "status", 
        ]
        widgets = {
            "title": forms.TextInput(attrs={"placeholder": "عنوان دانش"}),
            "question": forms.Textarea(attrs={"rows": 3}),
            "answer": forms.Textarea(attrs={"rows": 4}),
            "content": forms.Textarea(attrs={"rows": 7}),
            "source": forms.TextInput(attrs={"placeholder": "منبع یا مرجع اطلاعات، در صورت وجود"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.fields["tags_text"].initial = ", ".join(self.instance.tags or [])

    def clean(self):
        cleaned = super().clean()
        kind = cleaned.get("knowledge_type")
        if kind == KnowledgeDocument.KnowledgeType.FAQ:
            if not cleaned.get("question", "").strip():
                self.add_error("question", "برای FAQ نوشتن سؤال الزامی است.")
            if not cleaned.get("answer", "").strip():
                self.add_error("answer", "برای FAQ نوشتن پاسخ الزامی است.")
        elif not cleaned.get("content", "").strip():
            self.add_error("content", "برای راهنما، مشاوره یا توصیه، متن محتوا الزامی است.")
        return cleaned

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.tags = [
            item.strip() for item in self.cleaned_data.get("tags_text", "").split(",")
            if item.strip()
        ][:30]
        if commit:
            obj.save()
        return obj


class HandoffUpdateForm(forms.ModelForm):
    class Meta:
        model = HumanHandoffRequest
        fields = ["status", "assigned_to", "admin_note"]
        widgets = {
            "admin_note": forms.Textarea(attrs={"rows": 5, "placeholder": "یادداشت داخلی برای تیم پشتیبانی..."}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        User = get_user_model()
        self.fields["assigned_to"].queryset = User.objects.filter(is_staff=True).order_by("username")
        self.fields["assigned_to"].required = False


class LLMConfigurationForm(forms.ModelForm):
    class Meta:
        model = LLMConfiguration
        fields = [
            "name", "provider", "model_name", "base_url", "api_key_env",
            "temperature", "max_output_tokens", "timeout_seconds", "is_active",
        ]
        widgets = {
            "name": forms.TextInput(attrs={"placeholder": "مثلاً Mike Local Qwen"}),
            "model_name": forms.TextInput(attrs={"placeholder": "qwen3:1.7b"}),
            "base_url": forms.URLInput(attrs={"placeholder": "http://127.0.0.1:11434/v1"}),
            "api_key_env": forms.TextInput(attrs={"placeholder": "SHOP_LLM_API_KEY"}),
        }

    def clean(self):
        cleaned = super().clean()
        provider = cleaned.get("provider")
        api_key_env = cleaned.get("api_key_env")
        if provider == LLMConfiguration.Provider.OPENAI_COMPATIBLE and not api_key_env:
            self.add_error("api_key_env", "برای API باید نام متغیر محیطی کلید را وارد کنی.")
        return cleaned


class ProductMemoryAdminForm(forms.ModelForm):
    """Allow staff to tune memory importance without editing generated vectors."""

    class Meta:
        model = ProductMemory
        fields = ["admin_importance", "is_protected"]
        labels = {
            "admin_importance": "اهمیت حافظه (۱ تا ۵)",
            "is_protected": "حفاظت از حافظه در پاک‌سازی خودکار",
        }
        help_texts = {
            "admin_importance": "اهمیت بیشتر، امتیاز و سطح حافظه را افزایش می‌دهد.",
            "is_protected": "حافظه‌های محافظت‌شده از پاک‌سازی کم‌اهمیت‌ها کنار گذاشته می‌شوند.",
        }
        widgets = {
            "admin_importance": forms.NumberInput(attrs={"min": 1, "max": 5, "step": 1}),
            "is_protected": forms.CheckboxInput(),
        }


class RequestedProductAdminForm(forms.ModelForm):
    """Resolve a requested item and optionally link it to a published product."""

    class Meta:
        model = RequestedProduct
        fields = [
            "resolution_status",
            "matched_product",
            "admin_importance",
            "is_protected",
        ]
        labels = {
            "resolution_status": "وضعیت درخواست",
            "matched_product": "محصول مرتبط در فروشگاه",
            "admin_importance": "اهمیت مدیریتی (۱ تا ۵)",
            "is_protected": "حفاظت از این درخواست",
        }
        help_texts = {
            "matched_product": "فقط محصولات منتشرشده قابل انتخاب هستند.",
            "is_protected": "از حذف این درخواست در پاک‌سازی کم‌اهمیت‌ها جلوگیری می‌کند.",
        }
        widgets = {
            "matched_product": forms.Select(),
            "is_protected": forms.CheckboxInput(),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        products = Product.objects.filter(status="published")
        if self.instance and self.instance.matched_product_id:
            products = Product.objects.filter(
                Q(status="published") | Q(pk=self.instance.matched_product_id)
            )
        self.fields["matched_product"].queryset = products.order_by("name")
        self.fields["matched_product"].required = False

    def clean(self):
        cleaned = super().clean()
        status = cleaned.get("resolution_status")
        matched_product = cleaned.get("matched_product")
        if status == RequestedProduct.ResolutionStatus.ADDED and matched_product is None:
            self.add_error(
                "matched_product",
                "برای ثبت وضعیت «اضافه‌شده به فروشگاه»، یک محصول منتشرشده انتخاب کن.",
            )
        elif (
            status == RequestedProduct.ResolutionStatus.ADDED
            and matched_product.status != "published"
        ):
            self.add_error(
                "matched_product",
                "محصول مرتبط باید منتشرشده باشد تا درخواست به وضعیت اضافه‌شده تغییر کند.",
            )
        return cleaned


class ShopAnnouncementForm(forms.ModelForm):
    starts_at = forms.DateTimeField(
        required=False,
        input_formats=["%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S"],
        widget=forms.DateTimeInput(
            attrs={"type": "datetime-local"},
            format="%Y-%m-%dT%H:%M",
        ),
    )
    ends_at = forms.DateTimeField(
        required=False,
        input_formats=["%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S"],
        widget=forms.DateTimeInput(
            attrs={"type": "datetime-local"},
            format="%Y-%m-%dT%H:%M",
        ),
    )
    keywords_text = forms.CharField(
        label="کلیدواژه‌های مرتبط",
        required=False,
        widget=forms.TextInput(attrs={
            "placeholder": "مثلاً: ارسال، تخفیف، آلبوم، موجودی",
        }),
        help_text="با کاما جدا کن تا مایک هنگام پرسش درباره این موضوع اطلاعیه را راحت‌تر پیدا کند.",
    )

    class Meta:
        model = ShopAnnouncement
        fields = [
            "title", "body", "audience", "recipient",
            "is_active", "starts_at", "ends_at",
        ]
        labels = {
            "title": "عنوان پیام",
            "body": "متن پیام",
            "audience": "مخاطب",
            "recipient": "کاربر دریافت‌کننده",
            "is_active": "پیام فعال باشد",
            "starts_at": "شروع نمایش (اختیاری)",
            "ends_at": "پایان نمایش (اختیاری)",
        }
        widgets = {
            "title": forms.TextInput(attrs={"placeholder": "مثلاً اطلاعیه ارسال سفارش‌ها"}),
            "body": forms.Textarea(attrs={"rows": 5, "placeholder": "متن اطلاعیه یا پیام اختصاصی..."}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        User = get_user_model()
        self.fields["recipient"].queryset = User.objects.filter(
            is_active=True, is_staff=False
        ).order_by("username")
        self.fields["recipient"].required = False
        if self.instance and self.instance.pk:
            self.fields["keywords_text"].initial = ", ".join(
                self.instance.keywords or []
            )

    def clean(self):
        cleaned = super().clean()
        audience = cleaned.get("audience")
        recipient = cleaned.get("recipient")
        if audience == ShopAnnouncement.Audience.USER and recipient is None:
            self.add_error("recipient", "برای پیام اختصاصی باید یک کاربر انتخاب کنی.")
        if audience == ShopAnnouncement.Audience.PUBLIC:
            cleaned["recipient"] = None
        return cleaned

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.keywords = [
            item.strip()[:80]
            for item in self.cleaned_data.get("keywords_text", "").replace("،", ",").split(",")
            if item.strip()
        ][:30]
        if commit:
            obj.save()
        return obj


class ShopSupportTicketReplyForm(forms.ModelForm):
    class Meta:
        model = ShopSupportTicket
        fields = ["admin_reply", "internal_note", "status", "assigned_to"]
        labels = {
            "admin_reply": "پاسخ قابل‌نمایش برای کاربر",
            "internal_note": "یادداشت داخلی ادمین",
            "status": "وضعیت درخواست",
            "assigned_to": "مسئول پیگیری",
        }
        widgets = {
            "admin_reply": forms.Textarea(attrs={
                "rows": 6,
                "placeholder": "پاسخی بنویس که کاربر بتواند در گفت‌وگو با مایک دریافت کند...",
            }),
            "internal_note": forms.Textarea(attrs={
                "rows": 3,
                "placeholder": "یادداشت داخلی؛ این متن به کاربر نمایش داده نمی‌شود.",
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        User = get_user_model()
        self.fields["assigned_to"].queryset = User.objects.filter(
            is_staff=True, is_active=True
        ).order_by("username")
        self.fields["assigned_to"].required = False

    def clean(self):
        cleaned = super().clean()
        if (
            cleaned.get("status") == ShopSupportTicket.Status.ANSWERED
            and not (cleaned.get("admin_reply") or "").strip()
        ):
            self.add_error("admin_reply", "برای ثبت وضعیت پاسخ‌داده‌شده، متن پاسخ به کاربر را بنویس.")
        return cleaned
