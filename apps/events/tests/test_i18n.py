from datetime import timedelta
from unittest.mock import patch

from django.core import mail
from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone, translation
from django.utils.translation import gettext
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.events.models import Event, EventRegistration
from apps.events.tasks import event_context
from apps.users.models import Notification, NotificationDelivery, User
from apps.users.notification_tasks import deliver_notification
from apps.users.notifications import notify


class EventTranslationTests(TestCase):
    def setUp(self) -> None:
        cache.clear()
        limiter = patch("apps.abstracts.ratelimit.hit", return_value=1)
        limiter.start()
        self.addCleanup(limiter.stop)
        self.user = User.objects.create_user(email="i18n@kbtu.kz")
        self.owner = User.objects.create_user(email="owner-i18n@kbtu.kz")
        self.event = Event.objects.create(
            title="Campus talk",
            description="Details",
            location="Hall",
            category="academic",
            date=timezone.now() + timedelta(hours=12),
            capacity=1,
            organizer=self.owner,
        )
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION="Bearer " + str(AccessToken.for_user(self.user)))
        self.url = f"/api/v1/events/events/{self.event.pk}/"

    def test_full_error_in_preferred_language(self) -> None:
        EventRegistration.objects.create(event=self.event, student=self.owner)
        expected = {
            "en": "This event is full.",
            "ru": "Свободных мест нет.",
            "kk": "Бос орындар жоқ.",
        }
        for language, message in expected.items():
            with self.subTest(language=language):
                self.user.preferred_language = language
                self.user.save()
                # User signal invalidation runs only after commit in production.
                cache.clear()
                response = self.client.post(self.url + "register/")
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response["Content-Language"], language)
                self.assertEqual(response.data["detail"][0], message)

    def test_model_and_serializer_errors_in_all_languages(self) -> None:
        cases = [
            ({"title": ""}, "This field may not be blank."),
            ({"date": "bad"}, "Enter a valid date and time."),
            ({"capacity": 0}, "Capacity must be at least one."),
            ({"category": "bad"}, "Select a valid event category."),
            ({"capacity": "bad"}, "Enter a whole number."),
            ({"club": 999999}, "Select an active hosting club."),
            (
                {"date": (timezone.now() - timedelta(days=1)).isoformat()},
                "Choose a future date and time.",
            ),
        ]
        self.client.credentials(
            HTTP_AUTHORIZATION="Bearer " + str(AccessToken.for_user(self.owner))
        )
        for lang in ("en", "ru", "kk"):
            for payload, source in cases:
                with self.subTest(lang=lang, payload=payload), translation.override(lang):
                    response = self.client.patch(self.url + f"?lang={lang}", payload, format="json")
                    self.assertEqual(response.status_code, 400)
                    self.assertIn(gettext(source), str(response.data))
                    if lang != "en":
                        self.assertNotEqual(gettext(source), source)

    def test_action_permission_and_filter_errors_are_localized(self) -> None:
        for lang in ("en", "ru", "kk"):
            with self.subTest(lang=lang), translation.override(lang):
                denied = self.client.patch(self.url + f"?lang={lang}", {"title": "Stolen"})
                self.assertEqual(denied.status_code, 403)
                self.assertEqual(
                    str(denied.data["detail"]),
                    gettext("You do not have permission to perform this action."),
                )
                response = self.client.get("/api/v1/events/events/", {"date": "bad", "lang": lang})
                self.assertEqual(response.data["date"], gettext("Enter a valid date."))
                response = self.client.post(self.url + f"join_waitlist/?lang={lang}")
                self.assertEqual(response.status_code, 400)
                self.assertIn(
                    gettext("Waitlist requires a full upcoming event."), str(response.data)
                )

    def test_every_email_kind_has_localized_subject_body_and_inbox(self) -> None:
        kinds = {
            "event_registration": (
                "Event registration confirmed",
                "You are registered for the event.",
            ),
            "event_changed": ("Event details changed", "The organizer updated your event."),
            "event_reminder": ("Event reminder", "Your event starts within 24 hours."),
            "event_waitlist_promotion": (
                "A waitlist place is yours",
                "You have been automatically registered from the waitlist.",
            ),
        }
        for lang in ("en", "ru", "kk"):
            self.user.preferred_language = lang
            self.user.save()
            for kind, (subject, body) in kinds.items():
                context = event_context(self.event, f"i18n:{lang}:{kind}")
                context["change"] = {
                    "deleted_at": "cancelled",
                    "date": "2026-12-10",
                    "location": "New hall",
                }
                with translation.override("en"):
                    note = notify(self.user.pk, kind, context)
                    self.assertEqual(translation.get_language(), "en")
                with translation.override(lang):
                    self.assertEqual(note.title, gettext(subject))
                    self.assertIn(gettext(body), note.body)
                    if kind == "event_changed":
                        self.assertIn(gettext("Event cancelled"), note.body)
                        self.assertIn(gettext("New date"), note.body)
                        self.assertIn(gettext("New location"), note.body)
                    if lang != "en":
                        self.assertNotEqual(note.title, subject)
                        self.assertNotIn(body, note.body)
                delivery = NotificationDelivery.objects.get(notification=note)
                deliver_notification.run(delivery.pk)
                self.assertEqual(mail.outbox[-1].subject, note.title)
                self.assertEqual(mail.outbox[-1].body, note.body)
        self.assertEqual(Notification.objects.count(), 12)
        self.assertEqual(len(mail.outbox), 12)

    def test_category_labels_and_field_names_are_localized(self) -> None:
        for lang in ("ru", "kk"):
            with self.subTest(lang=lang), translation.override(lang):
                self.assertNotEqual(str(Event.Category.ACADEMIC.label), "Academic Events")
                self.assertEqual(str(Event._meta.get_field("title").verbose_name), gettext("title"))
                self.assertNotEqual(gettext("title"), "title")

    def test_participant_capacity_error_is_localized(self) -> None:
        self.event.capacity = 2
        self.event.save()
        EventRegistration.objects.create(event=self.event, student=self.user)
        EventRegistration.objects.create(event=self.event, student=self.owner)
        self.client.credentials(
            HTTP_AUTHORIZATION="Bearer " + str(AccessToken.for_user(self.owner))
        )
        source = "Capacity cannot be below the participant count."
        for language in ("en", "ru", "kk"):
            with self.subTest(language=language), translation.override(language):
                response = self.client.patch(self.url + f"?lang={language}", {"capacity": 1})
                self.assertEqual(response.status_code, 400)
                self.assertIn(gettext(source), str(response.data))
                if language != "en":
                    self.assertNotEqual(gettext(source), source)
