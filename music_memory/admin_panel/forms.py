from django import forms
from django.contrib.auth import get_user_model

from music.models import Album, Artist, Genre, Song
from music_memory.models import (
    MusicConversation,
    MusicHumanHandoffRequest,
    MusicKnowledgeDocument,
    MusicSongMemory,
)


def _parse_tags(value, label):
    values = []
    seen = set()
    for raw in (value or "").replace("،", ",").replace("，", ",").split(","):
        item = " ".join(raw.split()).strip()
        if not item:
            continue
        if len(item) > 60:
            raise forms.ValidationError(f"هر برچسب در «{label}» باید حداکثر ۶۰ نویسه باشد.")
        key = item.casefold()
        if key not in seen:
            seen.add(key)
            values.append(item)
    if len(values) > 30:
        raise forms.ValidationError(f"در «{label}» حداکثر ۳۰ برچسب مجاز است.")
    return values


class SongAdminForm(forms.ModelForm):
    mood_tags_text = forms.CharField(
        required=False, label="برچسب‌های حال‌وهوا",
        help_text="با ویرگول جدا کن؛ مانند آرام، پرانرژی، نوستالژیک.",
        widget=forms.TextInput(attrs={"placeholder": "آرام، پرانرژی، نوستالژیک"}),
    )
    activity_tags_text = forms.CharField(
        required=False, label="برچسب‌های فعالیت",
        help_text="مانند مطالعه، ورزش، رانندگی، تمرکز.",
        widget=forms.TextInput(attrs={"placeholder": "مطالعه، ورزش، رانندگی"}),
    )
    search_keywords_text = forms.CharField(
        required=False, label="کلیدواژه‌های جست‌وجوی هوشمند",
        help_text="نام‌های جایگزین، توصیف‌ها و واژه‌های مرتبط را وارد کن.",
        widget=forms.Textarea(attrs={"rows": 2}),
    )

    class Meta:
        model = Song
        fields = [
            "title", "artists", "album", "genres", "description",
            "audio_file", "cover", "duration_seconds", "release_date",
            "language_code", "record_label", "track_number", "is_explicit",
            "tempo_bpm", "energy", "danceability", "valence",
            "acousticness", "instrumentalness", "ai_summary",
            "status", "rights_status", "allow_download",
        ]
        widgets = {
            "artists": forms.SelectMultiple(attrs={"size": 5}),
            "genres": forms.SelectMultiple(attrs={"size": 5}),
            "description": forms.Textarea(attrs={"rows": 3}),
            "ai_summary": forms.Textarea(attrs={"rows": 4}),
            "release_date": forms.DateInput(attrs={"type": "date"}),
            "duration_seconds": forms.NumberInput(attrs={"min": 1}),
            "track_number": forms.NumberInput(attrs={"min": 1}),
            "tempo_bpm": forms.NumberInput(attrs={"min": 1, "max": 300, "step": "0.01"}),
            "energy": forms.NumberInput(attrs={"min": 0, "max": 1, "step": "0.01"}),
            "danceability": forms.NumberInput(attrs={"min": 0, "max": 1, "step": "0.01"}),
            "valence": forms.NumberInput(attrs={"min": 0, "max": 1, "step": "0.01"}),
            "acousticness": forms.NumberInput(attrs={"min": 0, "max": 1, "step": "0.01"}),
            "instrumentalness": forms.NumberInput(attrs={"min": 0, "max": 1, "step": "0.01"}),
        }
        labels = {
            "title": "عنوان قطعه", "artists": "هنرمندان", "album": "آلبوم",
            "genres": "سبک‌ها", "description": "توضیحات",
            "audio_file": "فایل صوتی", "cover": "کاور قطعه",
            "duration_seconds": "مدت‌زمان (ثانیه)", "release_date": "تاریخ انتشار",
            "language_code": "زبان", "record_label": "ناشر موسیقی",
            "track_number": "شماره قطعه", "is_explicit": "دارای محتوای صریح",
            "tempo_bpm": "سرعت (BPM)", "energy": "انرژی (۰ تا ۱)",
            "danceability": "رقص‌پذیری (۰ تا ۱)", "valence": "شادابی (۰ تا ۱)",
            "acousticness": "آکوستیک بودن (۰ تا ۱)",
            "instrumentalness": "بی‌کلام بودن (۰ تا ۱)",
            "ai_summary": "خلاصه مناسب جست‌وجوی هوشمند",
            "status": "وضعیت انتشار", "rights_status": "وضعیت حقوق نشر",
            "allow_download": "اجازه دانلود",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["album"].queryset = Album.objects.order_by("title")
        self.fields["artists"].queryset = Artist.objects.order_by("name")
        self.fields["genres"].queryset = Genre.objects.order_by("name")
        if self.instance and self.instance.pk:
            self.fields["mood_tags_text"].initial = ", ".join(self.instance.mood_tags or [])
            self.fields["activity_tags_text"].initial = ", ".join(self.instance.activity_tags or [])
            self.fields["search_keywords_text"].initial = ", ".join(self.instance.search_keywords or [])
        for field in self.fields.values():
            css = "form-control"
            if isinstance(field.widget, forms.CheckboxInput):
                css = "form-check-input"
            field.widget.attrs["class"] = (field.widget.attrs.get("class", "") + " " + css).strip()

    def clean_mood_tags_text(self):
        return _parse_tags(self.cleaned_data["mood_tags_text"], "حال‌وهوا")

    def clean_activity_tags_text(self):
        return _parse_tags(self.cleaned_data["activity_tags_text"], "فعالیت")

    def clean_search_keywords_text(self):
        return _parse_tags(self.cleaned_data["search_keywords_text"], "کلیدواژه‌ها")


    def clean(self):
        cleaned = super().clean()
        downloadable_rights = {
            Song.RightsStatus.PLATFORM_OWNED,
            Song.RightsStatus.LICENSED,
            Song.RightsStatus.PUBLIC_DOMAIN,
            Song.RightsStatus.AUTHORIZED,
        }
        if cleaned.get("allow_download") and cleaned.get("rights_status") not in downloadable_rights:
            self.add_error(
                "allow_download",
                "برای فعال‌کردن دانلود، وضعیت حقوق نشر باید مالکیت پلتفرم، مجوز، دامنه عمومی یا اجازه آپلودکننده باشد.",
            )
        return cleaned

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.mood_tags = self.cleaned_data.get("mood_tags_text", [])
        obj.activity_tags = self.cleaned_data.get("activity_tags_text", [])
        obj.search_keywords = self.cleaned_data.get("search_keywords_text", [])
        if commit:
            obj.save()
            self.save_m2m()
        return obj


class MusicKnowledgeDocumentForm(forms.ModelForm):
    tags_text = forms.CharField(
        required=False, label="برچسب‌ها",
        help_text="برچسب‌ها را با کاما جدا کن.",
        widget=forms.TextInput(attrs={"placeholder": "Rock, Artist, Listening"}),
    )

    class Meta:
        model = MusicKnowledgeDocument
        fields = [
            "title", "knowledge_type", "question", "answer", "content",
            "source", "priority", "status", "is_protected",
        ]
        labels = {
            "title": "عنوان سند", "knowledge_type": "نوع دانش",
            "question": "پرسش", "answer": "پاسخ", "content": "متن دانش",
            "source": "منبع", "priority": "اولویت بازیابی",
            "status": "وضعیت انتشار", "is_protected": "حفاظت از سند",
        }
        widgets = {
            "question": forms.Textarea(attrs={"rows": 3}),
            "answer": forms.Textarea(attrs={"rows": 4}),
            "content": forms.Textarea(attrs={"rows": 8}),
            "priority": forms.NumberInput(attrs={"min": 1, "max": 5}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.fields["tags_text"].initial = ", ".join(self.instance.tags or [])
        for field in self.fields.values():
            field.widget.attrs["class"] = (
                field.widget.attrs.get("class", "") + " form-control"
            ).strip()

    def clean_tags_text(self):
        return _parse_tags(self.cleaned_data["tags_text"], "برچسب‌ها")

    def clean(self):
        cleaned = super().clean()
        kind = cleaned.get("knowledge_type")
        if kind == MusicKnowledgeDocument.KnowledgeType.FAQ:
            if not (cleaned.get("question") or "").strip():
                self.add_error("question", "برای سند FAQ وارد کردن پرسش الزامی است.")
            if not (cleaned.get("answer") or "").strip():
                self.add_error("answer", "برای سند FAQ وارد کردن پاسخ الزامی است.")
        elif cleaned.get("status") == MusicKnowledgeDocument.Status.PUBLISHED and not (
            (cleaned.get("content") or "").strip()
            or (cleaned.get("answer") or "").strip()
        ):
            self.add_error("content", "برای انتشار، متن محتوا یا پاسخ لازم است.")
        return cleaned

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.tags = self.cleaned_data.get("tags_text", [])
        if commit:
            obj.save()
        return obj


class ArtistAdminForm(forms.ModelForm):
    class Meta:
        model = Artist
        fields = ["name", "bio", "photo"]
        labels = {"name": "نام هنرمند", "bio": "زندگینامه و توضیحات", "photo": "تصویر هنرمند"}
        widgets = {
            "bio": forms.Textarea(attrs={"rows": 5}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = (
                field.widget.attrs.get("class", "") + " form-control"
            ).strip()


class AlbumAdminForm(forms.ModelForm):
    class Meta:
        model = Album
        fields = ["title", "artists", "cover", "release_date", "description"]
        labels = {
            "title": "عنوان آلبوم", "artists": "هنرمندان",
            "cover": "کاور آلبوم", "release_date": "تاریخ انتشار",
            "description": "توضیحات",
        }
        widgets = {
            "artists": forms.SelectMultiple(attrs={"size": 6}),
            "release_date": forms.DateInput(attrs={"type": "date"}),
            "description": forms.Textarea(attrs={"rows": 5}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["artists"].queryset = Artist.objects.order_by("name")
        for field in self.fields.values():
            field.widget.attrs["class"] = (
                field.widget.attrs.get("class", "") + " form-control"
            ).strip()


class GenreAdminForm(forms.ModelForm):
    class Meta:
        model = Genre
        fields = ["name", "description"]
        labels = {"name": "نام سبک", "description": "توضیح کوتاه"}
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = (
                field.widget.attrs.get("class", "") + " form-control"
            ).strip()


class MusicSongMemoryAdminForm(forms.ModelForm):
    class Meta:
        model = MusicSongMemory
        fields = ["is_protected"]
        labels = {"is_protected": "حفاظت از حافظه در بازتنظیم‌های بعدی"}
        widgets = {"is_protected": forms.CheckboxInput(attrs={"class": "form-check-input"})}


class MusicHandoffUpdateForm(forms.ModelForm):
    class Meta:
        model = MusicHumanHandoffRequest
        fields = ["status", "assigned_to", "admin_note"]
        labels = {"status": "وضعیت", "assigned_to": "مسئول رسیدگی", "admin_note": "یادداشت داخلی"}
        widgets = {"admin_note": forms.Textarea(attrs={"rows": 5})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        User = get_user_model()
        self.fields["assigned_to"].queryset = User.objects.filter(is_staff=True).order_by("username")
        self.fields["assigned_to"].required = False


class MusicConversationStatusForm(forms.ModelForm):
    class Meta:
        model = MusicConversation
        fields = ["status"]
        labels = {"status": "وضعیت گفت‌وگو"}
