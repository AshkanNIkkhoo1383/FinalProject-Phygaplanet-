from django import forms


class ChatMessageForm(forms.Form):
    message = forms.CharField(
        max_length=2000,
        strip=True,
        error_messages={
            "required": "پیامت را بنویس.",
            "max_length": "پیام نباید بیشتر از ۲۰۰۰ کاراکتر باشد.",
        },
    )
    conversation_id = forms.UUIDField(required=False)
