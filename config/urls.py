"""
URL configuration for config project.

The \`urlpatterns\` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
"""
from django.urls import include, path
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin

urlpatterns = [
    path("", __import__("shop.views", fromlist=["site_home"]).site_home, name="site_home"),
    path("admin/", admin.site.urls),
    path("staff/shop-memory/", include("shop_memory.admin_panel.urls")),
    path("staff/music-memory/", include("music_memory.admin_panel.urls")),
    path("staff/orders/", include("orders.admin_panel.urls")),
    path("mike/", include("shop_memory.urls")),
    path("accounts/", include("accounts.urls")),
    path("shop/", include("shop.urls")),
    path("music/", include("music.urls")),
    path("music-memory/", include("music_memory.urls")),
    path("orders/", include("orders.urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
