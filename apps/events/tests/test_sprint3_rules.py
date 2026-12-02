from datetime import timedelta
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.events.models import Event, EventRegistration, EventWaitlistEntry
from apps.events.services import cancel_registration
from apps.events.tasks import promote_from_waitlist, send_event_reminders
from apps.users.models import User


class Sprint3RuleTests(TestCase):
    def setUp(self) -> None:
        cache.clear()
        counter = patch("apps.abstracts.ratelimit.hit", return_value=1)
        counter.start()
        self.addCleanup(counter.stop)
        self.owner = User.objects.create_user(email="organizer-rules@kbtu.kz")
        self.student = User.objects.create_user(email="student-rules@kbtu.kz")
        self.other = User.objects.create_user(email="other-rules@kbtu.kz")
        self.admin = User.objects.create_user(email="admin-rules@kbtu.kz", role="admin")
        self.event = Event.objects.create(
            title="Rules",
            description="Rules",
            location="Hall",
            date=timezone.now() + timedelta(hours=12),
            category="academic",
            organizer=self.owner,
            capacity=1,
        )
        self.client = APIClient()
        self.url = f"/api/v1/events/events/{self.event.pk}/"

    def login(self, user: User) -> None:
        self.client.force_authenticate(user)

    def test_authentication_for_all_actions(self) -> None:
        reg = EventRegistration.objects.create(event=self.event, student=self.student)
        entry = EventWaitlistEntry.objects.create(event=self.event, student=self.other, position=1)
        routes = [
            ("get", "/api/v1/events/events/"),
            ("post", "/api/v1/events/events/"),
            ("get", self.url),
            ("patch", self.url),
            ("delete", self.url),
        ]
        routes += [
            ("post", self.url + action + "/")
            for action in ("register", "cancel_registration", "join_waitlist")
        ]
        routes += [("get", self.url + "participants/")]
        routes += [
            ("get", "/api/v1/events/events/" + action + "/")
            for action in ("organized", "upcoming", "my_registrations")
        ]
        routes += [
            ("get", "/api/v1/events/registrations/"),
            ("get", f"/api/v1/events/registrations/{reg.pk}/"),
            ("delete", f"/api/v1/events/registrations/{reg.pk}/"),
            ("post", f"/api/v1/events/registrations/{reg.pk}/check_in/"),
            ("get", "/api/v1/events/waitlist/"),
            ("delete", f"/api/v1/events/waitlist/{entry.pk}/"),
        ]
        for method, url in routes:
            with self.subTest(method=method, url=url):
                self.assertEqual(getattr(self.client, method)(url).status_code, 401)

    def test_participants_owner_admin_only(self) -> None:
        for user, expected in [(self.owner, 200), (self.admin, 200), (self.student, 403)]:
            self.login(user)
            self.assertEqual(self.client.get(self.url + "participants/").status_code, expected)

    def test_registration_visibility_and_cancellation(self) -> None:
        reg = EventRegistration.objects.create(event=self.event, student=self.student)
        detail = f"/api/v1/events/registrations/{reg.pk}/"
        for user, expected in [
            (self.student, 200),
            (self.owner, 200),
            (self.admin, 200),
            (self.other, 404),
        ]:
            with self.subTest(user=user.email):
                self.login(user)
                self.assertEqual(self.client.get(detail).status_code, expected)
                self.assertEqual(
                    self.client.get("/api/v1/events/registrations/").data["count"],
                    int(expected == 200),
                )
        self.login(self.other)
        self.assertEqual(self.client.delete(detail).status_code, 404)
        self.login(self.owner)
        self.assertEqual(self.client.delete(detail).status_code, 204)
        self.assertFalse(EventRegistration.objects.active().exists())

    def test_check_in_owner_admin_started_only(self) -> None:
        reg = EventRegistration.objects.create(event=self.event, student=self.student)
        url = f"/api/v1/events/registrations/{reg.pk}/check_in/"
        self.login(self.owner)
        self.assertEqual(self.client.post(url).status_code, 400)
        Event.objects.filter(pk=self.event.pk).update(date=timezone.now() - timedelta(hours=1))
        for user, expected in [
            (self.student, 403),
            (self.other, 404),
            (self.owner, 200),
            (self.admin, 200),
        ]:
            self.login(user)
            self.assertEqual(self.client.post(url).status_code, expected)
        reg.refresh_from_db()
        self.assertTrue(reg.attended)

    def test_check_in_rechecks_registration_after_event_lock(self) -> None:
        reg = EventRegistration.objects.create(event=self.event, student=self.student)
        Event.objects.filter(pk=self.event.pk).update(date=timezone.now() - timedelta(hours=1))
        self.event.refresh_from_db()
        self.login(self.owner)

        def cancellation_wins(pk: int) -> Event:
            cancel_registration(pk, self.student.pk)
            return self.event

        with patch("apps.events.views.lock_event", side_effect=cancellation_wins):
            response = self.client.post(f"/api/v1/events/registrations/{reg.pk}/check_in/")
        self.assertEqual(response.status_code, 404)
        reg.refresh_from_db()
        self.assertFalse(reg.attended)

    def test_upcoming_organized_and_my_registrations(self) -> None:
        EventRegistration.objects.create(event=self.event, student=self.student)
        extra = Event.objects.create(
            title="Later",
            description="Later",
            location="Hall",
            category="academic",
            date=timezone.now() + timedelta(days=8),
            capacity=2,
            organizer=self.other,
        )
        self.login(self.student)
        root = "/api/v1/events/events/"
        self.assertEqual(self.client.get(root + "upcoming/").data["count"], 1)
        self.assertEqual(self.client.get(root + "organized/").data["count"], 0)
        self.assertEqual(len(self.client.get(root + "my_registrations/").data), 1)
        self.login(self.other)
        self.assertEqual(self.client.get(root + "organized/").data["results"][0]["id"], extra.pk)
        self.assertEqual(self.client.get(root + "my_registrations/").data, [])

    def test_waitlist_rules_and_rejoin_position(self) -> None:
        self.login(self.other)
        self.assertEqual(self.client.post(self.url + "join_waitlist/").status_code, 400)
        EventRegistration.objects.create(event=self.event, student=self.student)
        self.login(self.student)
        self.assertEqual(self.client.post(self.url + "join_waitlist/").status_code, 400)
        self.login(self.other)
        first = self.client.post(self.url + "join_waitlist/")
        self.assertEqual(first.status_code, 201)
        self.assertEqual(self.client.post(self.url + "join_waitlist/").status_code, 400)
        detail = f"/api/v1/events/waitlist/{first.data['id']}/"
        self.login(self.owner)
        self.assertEqual(self.client.get("/api/v1/events/waitlist/").data["count"], 0)
        self.assertEqual(self.client.delete(detail).status_code, 404)
        self.login(self.other)
        self.assertEqual(self.client.delete(detail).status_code, 204)
        second = self.client.post(self.url + "join_waitlist/")
        self.assertEqual(second.data["id"], first.data["id"])
        self.assertGreater(second.data["position"], first.data["position"])

    def test_fifo_skips_inactive_student_and_is_idempotent(self) -> None:
        self.student.is_active = False
        self.student.save()
        EventWaitlistEntry.objects.create(event=self.event, student=self.student, position=1)
        EventWaitlistEntry.objects.create(event=self.event, student=self.other, position=2)
        promote_from_waitlist.run(self.event.pk)
        promote_from_waitlist.run(self.event.pk)
        self.assertEqual(EventRegistration.objects.active().get().student_id, self.other.pk)
        self.assertFalse(EventWaitlistEntry.objects.active().exists())

    def test_promotion_does_not_overbook_or_register_started_event(self) -> None:
        EventWaitlistEntry.objects.create(event=self.event, student=self.other, position=1)
        reg = EventRegistration.objects.create(event=self.event, student=self.student)
        promote_from_waitlist.run(self.event.pk)
        self.assertEqual(EventRegistration.objects.active().count(), 1)
        reg.soft_delete()
        Event.objects.filter(pk=self.event.pk).update(date=timezone.now() - timedelta(hours=1))
        promote_from_waitlist.run(self.event.pk)
        self.assertFalse(EventRegistration.objects.active().exists())

    @patch("apps.events.tasks.notify")
    def test_reminders_exclude_past_distant_deleted_and_cancelled(self, notify: object) -> None:
        EventRegistration.objects.create(event=self.event, student=self.student)
        EventRegistration.objects.create(event=self.event, student=self.other).soft_delete()
        for days, deleted in [(-1, False), (2, False), (0.5, True)]:
            event = Event.objects.create(
                title="Excluded",
                description="Excluded",
                location="Hall",
                category="academic",
                date=timezone.now() + timedelta(days=days),
                capacity=1,
                organizer=self.owner,
            )
            EventRegistration.objects.create(event=event, student=self.owner)
            if deleted:
                event.soft_delete()
        send_event_reminders.run()
        send_event_reminders.run()
        self.assertEqual(notify.call_count, 1)
        self.assertEqual(notify.call_args.args[0], self.student.pk)

    def test_registration_delete_authorization_matrix(self) -> None:
        for user, expected in [
            (self.student, 204),
            (self.owner, 204),
            (self.admin, 204),
            (self.other, 404),
        ]:
            with self.subTest(user=user.email):
                reg = EventRegistration.objects.filter(
                    event=self.event, student=self.student
                ).first()
                if reg:
                    reg.deleted_at = None
                    reg.save()
                else:
                    reg = EventRegistration.objects.create(event=self.event, student=self.student)
                self.login(user)
                response = self.client.delete(f"/api/v1/events/registrations/{reg.pk}/")
                self.assertEqual(response.status_code, expected)
                reg.refresh_from_db()
                self.assertEqual(reg.deleted_at is not None, expected == 204)

    def test_cancellation_promotes_and_emails_first_waitlisted_student(self) -> None:
        from django.core import mail

        from apps.events.tasks import notify_waitlist_promotion, send_registration_confirmation
        from apps.users.notification_tasks import deliver_notification

        EventRegistration.objects.create(event=self.event, student=self.student)
        EventWaitlistEntry.objects.create(event=self.event, student=self.other, position=1)
        EventWaitlistEntry.objects.create(event=self.event, student=self.owner, position=2)
        with (
            patch(
                "apps.events.tasks.promote_from_waitlist.delay",
                side_effect=promote_from_waitlist.run,
            ),
            patch(
                "apps.events.tasks.send_registration_confirmation.delay",
                side_effect=send_registration_confirmation.run,
            ),
            patch(
                "apps.events.tasks.notify_waitlist_promotion.delay",
                side_effect=notify_waitlist_promotion.run,
            ),
            patch(
                "apps.users.notification_tasks.deliver_notification.delay",
                side_effect=deliver_notification.run,
            ),
        ):
            with self.captureOnCommitCallbacks(execute=True):
                cancel_registration(self.event.pk, self.student.pk)
        self.assertEqual(EventRegistration.objects.active().get().student_id, self.other.pk)
        self.assertEqual(len(mail.outbox), 2)
        self.assertTrue(all(message.to == [self.other.email] for message in mail.outbox))
        self.assertIn("A waitlist place is yours", [message.subject for message in mail.outbox])
