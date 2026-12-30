import re
import unicodedata

from django import forms

from music.models_extra import Playlist, UserMusicProfile


MOOD_HELP = "عبارت‌ها را با ویرگول جدا کن؛ مثل آرام، پرانرژی، نوستالژیک."
ACTIVITY_HELP = "مثل مطالعه، ورزش، رانندگی و تمرکز."


def _normalise_tag(value):
    value = unicodedata.normalize("NFKC", str(value or ""))
    value = value.replace("ي", "ی").replace("ك", "ک")
    return " ".join(value.split()).strip()


def _parse_tag_list(value, field_label):
    result = []
    seen = set()
    for raw_item in re.split(r"[,،，]", value or ""):
        item = _normalise_tag(raw_item)
        if not item:
            continue
        if len(item) > 60:
            raise forms.ValidationError(
                f"هر عبارت در بخش «{field_label}» باید حداکثر ۶۰ نویسه باشد."
            )
        key = item.casefold()
        if key not in seen:
            seen.add(key)
            result.append(item)
    if len(result) > 30:
        raise forms.ValidationError(
            f"در بخش «{field_label}» حداکثر ۳۰ عبارت وارد کن."
        )
    return result


class UserMusicProfileForm(forms.ModelForm):
    preferred_moods_text = forms.CharField(
        required=False,
        max_length=1800,
        label="حال‌وهوای موردعلاقه",
        help_text=MOOD_HELP,
        widget=forms.TextInput(attrs={
            "placeholder": "آرام، پرانرژی، نوستالژیک",
            "class": "form-control",
            "autocomplete": "off",
        }),
    )
    preferred_activities_text = forms.CharField(
        required=False,
        max_length=1800,
        label="موقعیت‌ها و فعالیت‌ها",
        help_text=ACTIVITY_HELP,
        widget=forms.TextInput(attrs={
            "placeholder": "مطالعه، ورزش، رانندگی",
            "class": "form-control",
            "autocomplete": "off",
        }),
    )

    class Meta:
        model = UserMusicProfile
        fields = [
            "preferred_genres", "energy", "danceability", "valence",
            "acousticness", "instrumentalness",
        ]
        widgets = {
            "preferred_genres": forms.CheckboxSelectMultiple(),
            "energy": forms.NumberInput(attrs={"min": "0", "max": "1", "step": "0.01", "class": "form-control"}),
            "danceability": forms.NumberInput(attrs={"min": "0", "max": "1", "step": "0.01", "class": "form-control"}),
            "valence": forms.NumberInput(attrs={"min": "0", "max": "1", "step": "0.01", "class": "form-control"}),
            "acousticness": forms.NumberInput(attrs={"min": "0", "max": "1", "step": "0.01", "class": "form-control"}),
            "instrumentalness": forms.NumberInput(attrs={"min": "0", "max": "1", "step": "0.01", "class": "form-control"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.fields["preferred_moods_text"].initial = ", ".join(self.instance.preferred_moods or [])
            self.fields["preferred_activities_text"].initial = ", ".join(self.instance.preferred_activities or [])

    def clean_preferred_moods_text(self):
        return _parse_tag_list(self.cleaned_data["preferred_moods_text"], "حال‌وهوا")

    def clean_preferred_activities_text(self):
        return _parse_tag_list(self.cleaned_data["preferred_activities_text"], "فعالیت‌ها")

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.preferred_moods = self.cleaned_data.get("preferred_moods_text", [])
        instance.preferred_activities = self.cleaned_data.get("preferred_activities_text", [])
        if commit:
            instance.save()
            self.save_m2m()
        return instance


class PlaylistForm(forms.ModelForm):
    class Meta:
        model = Playlist
        fields = ["name", "description", "is_public"]
        widgets = {
            "name": forms.TextInput(attrs={
                "placeholder": "مثلاً شب‌های آرام",
                "maxlength": "100",
            }),
            "description": forms.Textarea(attrs={"rows": 3, "maxlength": "300"}),
        }

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split())
        if not name:
            raise forms.ValidationError("نام پلی‌لیست نمی‌تواند خالی باشد.")
        return name
