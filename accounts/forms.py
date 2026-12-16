from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm

from .models import UserProfile

User = get_user_model()


class RegisterForm(UserCreationForm):
    email = forms.EmailField(
        label="ایمیل",
        widget=forms.EmailInput(attrs={
            "placeholder": "name@example.com",
            "autocomplete": "email",
            "class": "auth-input",
            "dir": "ltr",
        }),
    )
    first_name = forms.CharField(
        label="نام",
        max_length=150,
        widget=forms.TextInput(attrs={
            "placeholder": "نام شما",
            "autocomplete": "given-name",
            "class": "auth-input",
        }),
    )
    last_name = forms.CharField(
        label="نام خانوادگی",
        max_length=150,
        widget=forms.TextInput(attrs={
            "placeholder": "نام خانوادگی شما",
            "autocomplete": "family-name",
            "class": "auth-input",
        }),
    )

    class Meta:
        model = User
        fields = (
            "username",
            "email",
            "first_name",
            "last_name",
            "password1",
            "password2",
        )
        widgets = {
            "username": forms.TextInput(attrs={
                "placeholder": "نام کاربری",
                "autocomplete": "username",
                "class": "auth-input",
                "dir": "ltr",
            }),
        }
        labels = {"username": "نام کاربری"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field_name in ("password1", "password2"):
            self.fields[field_name].widget.attrs.update({
                "class": "auth-input",
                "autocomplete": "new-password",
            })
        self.fields["password1"].label = "رمز عبور"
        self.fields["password1"].help_text = (
            "رمز عبور باید حداقل طول تعیین‌شده در تنظیمات Django را داشته باشد "
            "و با اطلاعات شخصی شما بیش از حد مشابه نباشد."
        )
        self.fields["password2"].label = "تکرار رمز عبور"
        self.fields["password2"].help_text = "برای تأیید، همان رمز عبور را دوباره وارد کنید."

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("این ایمیل قبلاً ثبت شده است.")
        return email

    def save(self, commit=True):
        user = super().save(commit=False)
        user.email = self.cleaned_data["email"].strip().lower()
        user.first_name = self.cleaned_data["first_name"].strip()
        user.last_name = self.cleaned_data["last_name"].strip()
        if commit:
            user.save()
            self.save_m2m()
            # The post_save signal also creates profiles for admin-created users.
            UserProfile.objects.get_or_create(user=user)
        return user


class StyledAuthenticationForm(AuthenticationForm):
    """Regular customer login; this form does not grant staff privileges."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].label = "نام کاربری"
        self.fields["username"].widget.attrs.update({
            "placeholder": "نام کاربری",
            "autocomplete": "username",
            "autofocus": True,
            "class": "auth-input",
            "dir": "ltr",
        })
        self.fields["password"].label = "رمز عبور"
        self.fields["password"].widget.attrs.update({
            "placeholder": "رمز عبور",
            "autocomplete": "current-password",
            "class": "auth-input",
        })


class ProfileUpdateForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ("first_name", "last_name", "email")
        labels = {
            "first_name": "نام",
            "last_name": "نام خانوادگی",
            "email": "ایمیل",
        }
        widgets = {
            "first_name": forms.TextInput(attrs={"class": "auth-input", "autocomplete": "given-name"}),
            "last_name": forms.TextInput(attrs={"class": "auth-input", "autocomplete": "family-name"}),
            "email": forms.EmailInput(attrs={"class": "auth-input", "autocomplete": "email", "dir": "ltr"}),
        }

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        exists = User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists()
        if exists:
            raise forms.ValidationError("این ایمیل قبلاً توسط حساب دیگری استفاده شده است.")
        return email


class UserProfileForm(forms.ModelForm):
    class Meta:
        model = UserProfile
        fields = ("display_name",)
        labels = {"display_name": "نام نمایشی"}
        widgets = {
            "display_name": forms.TextInput(attrs={
                "class": "auth-input",
                "placeholder": "نامی که در PhygaPlanet نمایش داده می‌شود",
                "autocomplete": "nickname",
            }),
        }
