from django.urls import path

from . import views

app_name = "mike_chat"

urlpatterns = [
    path("", views.chat_page, name="home"),
    path("api/message/", views.send_message, name="message"),
    path("api/clear/", views.clear_chat, name="clear"),
]
