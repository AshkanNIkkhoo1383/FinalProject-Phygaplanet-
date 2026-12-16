from django.urls import path

from .views import (
    AccountLoginView,
    AccountLogoutView,
    profile_view,
    register_view,
)

app_name = "accounts"

urlpatterns = [
    path("register/", register_view, name="register"),
    path("login/", AccountLoginView.as_view(), name="login"),
    path("logout/", AccountLogoutView.as_view(), name="logout"),
    path("profile/", profile_view, name="profile"),
]
