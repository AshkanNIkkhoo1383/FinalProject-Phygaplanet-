# Generated for admin announcements and customer support inbox.

import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("shop_memory", "0004_knowledgechunk_access_count_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ShopAnnouncement",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField(max_length=180)),
                ("body", models.TextField()),
                ("audience", models.CharField(choices=[("public", "All customers"), ("user", "One customer")], default="public", max_length=12)),
                ("keywords", models.JSONField(blank=True, default=list)),
                ("is_active", models.BooleanField(default=True)),
                ("starts_at", models.DateTimeField(blank=True, null=True)),
                ("ends_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="created_shop_announcements", to=settings.AUTH_USER_MODEL)),
                ("recipient", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="shop_announcements", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "verbose_name": "Shop Announcement",
                "verbose_name_plural": "Shop Announcements",
                "ordering": ["-created_at"],
            },
        ),
        migrations.CreateModel(
            name="ShopSupportTicket",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("reference_id", models.UUIDField(default=uuid.uuid4, editable=False, unique=True)),
                ("user_name", models.CharField(blank=True, max_length=150)),
                ("user_email", models.EmailField(blank=True, max_length=254)),
                ("session_key", models.CharField(blank=True, max_length=100)),
                ("user_message", models.TextField()),
                ("conversation_context", models.JSONField(blank=True, default=list)),
                ("status", models.CharField(choices=[("pending", "منتظر پاسخ"), ("in_progress", "در حال بررسی"), ("answered", "پاسخ داده شده"), ("closed", "بسته شده")], default="pending", max_length=20)),
                ("admin_reply", models.TextField(blank=True)),
                ("internal_note", models.TextField(blank=True)),
                ("replied_at", models.DateTimeField(blank=True, null=True)),
                ("customer_viewed_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("assigned_to", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="assigned_shop_support_tickets", to=settings.AUTH_USER_MODEL)),
                ("replied_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="replied_shop_support_tickets", to=settings.AUTH_USER_MODEL)),
                ("user", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="shop_support_tickets", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "verbose_name": "Shop Support Ticket",
                "verbose_name_plural": "Shop Support Tickets",
                "ordering": ["-created_at"],
            },
        ),
        migrations.AddIndex(
            model_name="shopannouncement",
            index=models.Index(fields=["audience", "is_active", "created_at"], name="sh_ann_aud_act_ct_idx"),
        ),
        migrations.AddIndex(
            model_name="shopannouncement",
            index=models.Index(fields=["recipient", "is_active", "created_at"], name="sh_ann_rec_act_ct_idx"),
        ),
        migrations.AddIndex(
            model_name="shopsupportticket",
            index=models.Index(fields=["status", "created_at"], name="sh_tkt_status_ct_idx"),
        ),
        migrations.AddIndex(
            model_name="shopsupportticket",
            index=models.Index(fields=["user", "status", "created_at"], name="sh_tkt_user_st_ct_idx"),
        ),
    ]
