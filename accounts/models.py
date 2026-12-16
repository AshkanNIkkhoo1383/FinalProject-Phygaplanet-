from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """Project user model; username remains the login identifier."""

    email = models.EmailField(
        "Email address",
        unique=True,
    )

    def save(self, *args, **kwargs):
        # Keep the canonical form consistent for normal model saves.
        if self.email:
            normalized_email = self.email.strip().lower()
            if normalized_email != self.email:
                self.email = normalized_email
                update_fields = kwargs.get("update_fields")
                if update_fields is not None:
                    kwargs["update_fields"] = set(update_fields) | {"email"}
        return super().save(*args, **kwargs)

    def __str__(self):
        return self.username


class UserProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="profile",
    )
    display_name = models.CharField(max_length=60, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.display_name or self.user.username
