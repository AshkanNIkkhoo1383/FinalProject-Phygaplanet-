from django.urls import path
from . import views

app_name = "music_memory"

urlpatterns = [
    path("", views.chat_page, name="chat"),
    path("api/message/", views.chat_message, name="chat_message"),
    path("api/conversations/<uuid:public_id>/delete/", views.delete_conversation, name="delete_conversation"),
    path("api/conversations/<uuid:public_id>/messages/", views.conversation_messages, name="conversation_messages"),
]
