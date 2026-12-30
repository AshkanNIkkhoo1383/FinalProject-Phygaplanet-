import json

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.test import RequestFactory, TestCase
from django.urls import reverse
from unittest.mock import patch

from shop_memory.admin_panel.forms import ShopAnnouncementForm
from shop_memory.models import ShopAnnouncement, ShopSupportTicket
from shop_memory.rag.mike import MikeRAG
from shop_memory.views import (
    CHAT_IDENTITY_KEY,
    CONTACT_ADMIN_PENDING_KEY,
    SESSION_HISTORY_KEY,
    _bind_chat_identity,
    _is_contact_admin_request,
    send_message,
)


class _SupportSession(dict):
    session_key = "mike-support-test-session"
    modified = False


class MikeAdminContactFlowTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.User = get_user_model()
        self.customer = self.User.objects.create_user(
            username="customer-one",
            email="customer@example.test",
            password="test-password",
        )

    def _send(self, user, session, message):
        request = self.factory.post(
            "/mike/message/",
            data=json.dumps({"message": message}),
            content_type="application/json",
        )
        request.user = user
        request.session = session
        response = send_message(request)
        payload = json.loads(response.content.decode("utf-8"))
        return response.status_code, payload

    def test_common_persian_contact_admin_phrasings_are_recognized(self):
        for phrase in (
            "می‌خواهم با ادمین صحبت کنم",
            "میخاوم با ادمین صحبت کنم",
            "می‌خوام با پشتیبانی حرف بزنم",
            "یه پیام برای ادمین دارم",
        ):
            with self.subTest(phrase=phrase):
                self.assertTrue(_is_contact_admin_request(phrase))

    def test_contact_phrase_asks_for_message_before_creating_ticket(self):
        session = _SupportSession()
        status, response = self._send(
            self.customer, session, "می‌خواهم با ادمین صحبت کنم"
        )

        self.assertEqual(status, 200)
        self.assertEqual(response["status"], "answered")
        self.assertIn("پیام بعدی", response["answer"])
        self.assertTrue(session[CONTACT_ADMIN_PENDING_KEY])
        self.assertEqual(ShopSupportTicket.objects.count(), 0)

    def test_natural_persian_message_for_admin_phrases_start_contact_flow(self):
        for phrase in (
            "یه پیام برای ادمین بگذار",
            "می‌خوام برای ادمین پیام بگذارم",
            "برای پشتیبانی پیام بگذار",
        ):
            with self.subTest(phrase=phrase):
                session = _SupportSession()
                status, response = self._send(self.customer, session, phrase)
                self.assertEqual(status, 200)
                self.assertEqual(response["status"], "answered")
                self.assertIn("پیام بعدی", response["answer"])
                self.assertTrue(session.get(CONTACT_ADMIN_PENDING_KEY))

    def test_next_message_is_saved_as_customer_ticket_with_recent_context(self):
        session = _SupportSession()
        self._send(self.customer, session, "می‌خواهم با ادمین صحبت کنم")
        status, response = self._send(
            self.customer,
            session,
            "سفارشم هنوز ارسال نشده؛ لطفاً وضعیتش را بررسی کنید.",
        )

        ticket = ShopSupportTicket.objects.get()
        self.assertEqual(status, 200)
        self.assertEqual(response["status"], "human_handoff")
        self.assertIn("شماره پیگیری", response["answer"])
        self.assertEqual(ticket.user, self.customer)
        self.assertEqual(
            ticket.user_message,
            "سفارشم هنوز ارسال نشده؛ لطفاً وضعیتش را بررسی کنید.",
        )
        self.assertEqual(ticket.status, ShopSupportTicket.Status.PENDING)
        self.assertFalse(session.get(CONTACT_ADMIN_PENDING_KEY, False))
        self.assertTrue(ticket.conversation_context)
        self.assertEqual(ticket.conversation_context[-1]["role"], "user")

    def test_anonymous_customer_is_asked_to_login_before_contacting_admin(self):
        status, response = self._send(
            AnonymousUser(),
            _SupportSession(),
            "می‌خواهم با ادمین صحبت کنم",
        )
        self.assertEqual(status, 200)
        self.assertEqual(response["status"], "answered")
        self.assertIn("وارد حساب", response["answer"])
        self.assertEqual(ShopSupportTicket.objects.count(), 0)

    def test_pending_contact_request_cannot_be_submitted_under_another_account(self):
        other_user = self.User.objects.create_user(
            username="customer-changed",
            email="changed@example.test",
            password="test-password",
        )
        session = _SupportSession()
        self._send(self.customer, session, "می‌خواهم با ادمین صحبت کنم")
        status, response = self._send(
            other_user, session, "این پیام متعلق به حساب دیگر است."
        )
        self.assertIn(status, {200, 503})
        self.assertNotIn(CONTACT_ADMIN_PENDING_KEY, session)
        self.assertEqual(ShopSupportTicket.objects.count(), 0)

    def test_switching_accounts_clears_previous_private_chat_and_pending_composition(self):
        other_user = self.User.objects.create_user(
            username="customer-switched",
            email="switched@example.test",
            password="test-password",
        )
        session = _SupportSession({
            CHAT_IDENTITY_KEY: f"user:{self.customer.pk}",
            SESSION_HISTORY_KEY: [
                {"role": "assistant", "content": "پاسخ خصوصی ادمین برای کاربر اول"},
            ],
            CONTACT_ADMIN_PENDING_KEY: self.customer.pk,
        })
        request = self.factory.get("/mike/")
        request.user = other_user
        request.session = session

        _bind_chat_identity(request)

        self.assertNotIn(SESSION_HISTORY_KEY, session)
        self.assertNotIn(CONTACT_ADMIN_PENDING_KEY, session)
        self.assertEqual(session[CHAT_IDENTITY_KEY], f"user:{other_user.pk}")

    def test_admin_reply_is_returned_only_to_ticket_owner_and_hides_internal_note(self):
        other_customer = self.User.objects.create_user(
            username="customer-two",
            email="other@example.test",
            password="test-password",
        )
        ShopSupportTicket.objects.create(
            user=self.customer,
            user_name=self.customer.username,
            user_message="سفارشم را پیگیری کنید.",
            admin_reply="سفارش شما امروز تحویل پست شد.",
            internal_note="یادداشت محرمانه برای ادمین",
            status=ShopSupportTicket.Status.ANSWERED,
        )

        result = MikeRAG.answer("جواب ادمین چی شد؟", user=self.customer)
        self.assertEqual(result["status"], "answered")
        self.assertIn("سفارش شما امروز تحویل پست شد", result["answer"])
        self.assertNotIn("یادداشت محرمانه", result["answer"])
        self.assertIsNotNone(
            ShopSupportTicket.objects.get(user=self.customer).customer_viewed_at
        )

        other_result = MikeRAG.answer("جواب ادمین چی شد؟", user=other_customer)
        self.assertNotIn("سفارش شما امروز تحویل پست شد", other_result["answer"])
        self.assertIn("هنوز درخواستی", other_result["answer"])


class MikeAdminAnnouncementTests(TestCase):
    def setUp(self):
        self.User = get_user_model()
        self.customer_one = self.User.objects.create_user(
            username="announcement-user-one",
            email="one@example.test",
            password="test-password",
        )
        self.customer_two = self.User.objects.create_user(
            username="announcement-user-two",
            email="two@example.test",
            password="test-password",
        )

    def test_public_and_targeted_announcements_are_scoped_to_the_current_user(self):
        public = ShopAnnouncement.objects.create(
            title="اطلاعیه ارسال سفارش",
            body="ارسال سفارش‌های ثبت‌شده رایگان است.",
            audience=ShopAnnouncement.Audience.PUBLIC,
            keywords=["ارسال", "هزینه"],
        )
        private_one = ShopAnnouncement.objects.create(
            title="پیام اختصاصی مشتری یک",
            body="کد تخفیف اختصاصی شما ACTIVE10 است.",
            audience=ShopAnnouncement.Audience.USER,
            recipient=self.customer_one,
            keywords=["تخفیف", "کد"],
        )
        private_two = ShopAnnouncement.objects.create(
            title="پیام محرمانه مشتری دو",
            body="این پیام فقط برای کاربر دوم است.",
            audience=ShopAnnouncement.Audience.USER,
            recipient=self.customer_two,
        )

        visible_one = MikeRAG._find_relevant_announcements(
            "پیام جدید ادمین", self.customer_one
        )
        visible_ids_one = {item.pk for item in visible_one}
        self.assertEqual(visible_ids_one, {public.pk, private_one.pk})
        self.assertNotIn(private_two.pk, visible_ids_one)

        visible_anonymous = MikeRAG._find_relevant_announcements(
            "پیام جدید ادمین", None
        )
        self.assertEqual({item.pk for item in visible_anonymous}, {public.pk})

    def test_topic_lookup_never_returns_another_customers_private_announcement(self):
        private_notice = ShopAnnouncement.objects.create(
            title="پیام درباره تخفیف",
            body="کد محرمانه VIP-ONLY فقط برای مشتری دوم است.",
            audience=ShopAnnouncement.Audience.USER,
            recipient=self.customer_two,
            keywords=["تخفیف"],
        )
        visible = MikeRAG._find_relevant_announcements(
            "کد تخفیف من چیه؟",
            self.customer_one,
        )
        self.assertNotIn(private_notice, visible)

    def test_mike_displays_admin_notices_without_exposing_other_users_messages(self):
        ShopAnnouncement.objects.create(
            title="اطلاعیه ارسال",
            body="ارسال سفارش‌ها این هفته رایگان است.",
            audience=ShopAnnouncement.Audience.PUBLIC,
        )
        ShopAnnouncement.objects.create(
            title="کد تخفیف خصوصی",
            body="کد خصوصی SECOND20 را وارد کنید.",
            audience=ShopAnnouncement.Audience.USER,
            recipient=self.customer_two,
        )

        answer = MikeRAG.answer("پیام یا اطلاعیه جدید ادمین چیه؟", user=self.customer_one)
        self.assertIn("ارسال سفارش‌ها این هفته رایگان است", answer["answer"])
        self.assertNotIn("SECOND20", answer["answer"])

    def test_matching_store_notice_answers_a_topic_question_before_scope_classifier(self):
        ShopAnnouncement.objects.create(
            title="هزینه ارسال سفارش‌ها",
            body="هزینه ارسال سفارش‌ها در این هفته رایگان است.",
            audience=ShopAnnouncement.Audience.PUBLIC,
            keywords=["ارسال", "هزینه"],
        )
        with patch(
            "shop_memory.rag.mike.ShopScopeGuard.classify",
            side_effect=AssertionError("scope classifier should not run when a store notice matches"),
        ):
            result = MikeRAG.answer(
                "هزینه ارسال سفارش چقدره؟",
                user=self.customer_one,
            )
        self.assertEqual(result["status"], "answered")
        self.assertIn("هزینه ارسال سفارش‌ها در این هفته رایگان است", result["answer"])

    def test_single_generic_album_word_does_not_override_album_followup(self):
        ShopAnnouncement.objects.create(
            title="اطلاعیه آلبوم‌های جدید",
            body="خبر کوتاه درباره آلبوم‌های جدید فروشگاه.",
            audience=ShopAnnouncement.Audience.PUBLIC,
            keywords=["آلبوم"],
        )
        matches = MikeRAG._find_relevant_announcements(
            "حس و حال آلبوم چیه؟",
            self.customer_one,
        )
        self.assertEqual(matches, [])


    def test_inactive_or_expired_announcement_is_not_shown(self):
        from datetime import timedelta
        from django.utils import timezone

        ShopAnnouncement.objects.create(
            title="اطلاعیه منقضی",
            body="این پیام دیگر نباید نشان داده شود.",
            audience=ShopAnnouncement.Audience.PUBLIC,
            ends_at=timezone.now() - timedelta(minutes=1),
        )
        result = MikeRAG.answer("آخرین اطلاعیه ادمین چیه؟")
        self.assertNotIn("این پیام دیگر نباید نشان داده شود", result["answer"])


class ShopAdminCommunicationsPanelTests(TestCase):
    def setUp(self):
        self.User = get_user_model()
        self.staff = self.User.objects.create_user(
            username="shop-admin",
            email="admin@example.test",
            password="admin-password",
            is_staff=True,
        )
        self.customer = self.User.objects.create_user(
            username="selected-customer",
            email="selected@example.test",
            password="customer-password",
        )
        self.client.force_login(self.staff)

    def test_non_staff_customer_cannot_open_admin_communications_panel(self):
        self.client.force_login(self.customer)
        response = self.client.get(reverse("shop_memory_admin:communications"))
        self.assertEqual(response.status_code, 302)

    def test_communications_page_is_available_and_uses_its_templates(self):
        response = self.client.get(reverse("shop_memory_admin:communications"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response, "shop_memory/admin_panel/communications.html"
        )

        ticket = ShopSupportTicket.objects.create(
            user=self.customer,
            user_name=self.customer.username,
            user_message="لطفاً با من تماس بگیرید.",
        )
        detail = self.client.get(
            reverse(
                "shop_memory_admin:communication_ticket_update",
                kwargs={"pk": ticket.pk},
            )
        )
        self.assertEqual(detail.status_code, 200)
        self.assertTemplateUsed(
            detail, "shop_memory/admin_panel/communication_ticket.html"
        )

    def test_admin_can_create_public_or_user_specific_announcement(self):
        public_response = self.client.post(
            reverse("shop_memory_admin:communications"),
            {
                "action": "create_announcement",
                "title": "تغییر ساعات ارسال",
                "body": "سفارش‌ها از شنبه ارسال می‌شوند.",
                "audience": "public",
                "recipient": "",
                "keywords_text": "ارسال، سفارش",
                "is_active": "on",
                "starts_at": "",
                "ends_at": "",
            },
        )
        self.assertEqual(public_response.status_code, 302)
        public = ShopAnnouncement.objects.get(title="تغییر ساعات ارسال")
        self.assertEqual(public.audience, ShopAnnouncement.Audience.PUBLIC)
        self.assertIsNone(public.recipient)
        self.assertEqual(public.created_by, self.staff)
        self.assertEqual(public.keywords, ["ارسال", "سفارش"])

        self.client.post(
            reverse("shop_memory_admin:communications"),
            {
                "action": "create_announcement",
                "title": "پیام اختصاصی",
                "body": "برای شما پیام داریم.",
                "audience": "user",
                "recipient": str(self.customer.pk),
                "keywords_text": "",
                "is_active": "on",
                "starts_at": "",
                "ends_at": "",
            },
        )
        targeted = ShopAnnouncement.objects.get(title="پیام اختصاصی")
        self.assertEqual(targeted.recipient, self.customer)

    def test_admin_can_reply_and_customer_can_read_reply_through_mike(self):
        ticket = ShopSupportTicket.objects.create(
            user=self.customer,
            user_name=self.customer.username,
            user_message="آیا سفارش من ارسال شده است؟",
        )
        response = self.client.post(
            reverse(
                "shop_memory_admin:communication_ticket_update",
                kwargs={"pk": ticket.pk},
            ),
            {
                "admin_reply": "بله، سفارش شما تحویل شرکت حمل شد.",
                "internal_note": "با انبار هماهنگ شد.",
                "status": "answered",
                "assigned_to": "",
            },
        )
        self.assertEqual(response.status_code, 302)
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, ShopSupportTicket.Status.ANSWERED)
        self.assertEqual(ticket.admin_reply, "بله، سفارش شما تحویل شرکت حمل شد.")
        self.assertEqual(ticket.internal_note, "با انبار هماهنگ شد.")
        self.assertEqual(ticket.replied_by, self.staff)
        self.assertIsNotNone(ticket.replied_at)

        result = MikeRAG.answer("پاسخ پشتیبانی چی شد؟", user=self.customer)
        self.assertIn("بله، سفارش شما تحویل شرکت حمل شد", result["answer"])
        self.assertNotIn("با انبار هماهنگ شد", result["answer"])
