"""Model Meta and admin review (card E1-02)."""

from datetime import timedelta
from unittest.mock import patch

from django.db import IntegrityError, transaction
from django.db.models import Model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone, translation

from apps.abstracts.testing import QueryBudgetMixin, clear_cache
from apps.events.models import Event, EventRegistration, EventWaitlistEntry
from apps.events.services import register_student
from apps.events.tasks import event_context
from apps.users.models import User
from apps.users.notifications import render_email
from apps.users.tests.helpers import make_user


NOTIFY_CHANGED = "apps.events.tasks.notify_participants_event_changed.delay"
PROMOTE = "apps.events.tasks.promote_from_waitlist.delay"


class EventsTestCase(TestCase):
    """A full event: one seat taken, one student waiting. Logged in as a superuser."""

    def setUp(self) -> None:
        clear_cache()
        self.admin = make_user(
            email="root@kbtu.kz", role=User.Role.ADMIN, is_staff=True, is_superuser=True
        )
        self.student = make_user()
        self.waiting = make_user(email="waiting@kbtu.kz")
        self.event = self.make_event(0)
        self.registration = register_student(self.event.pk, self.student.pk)
        self.entry = EventWaitlistEntry.objects.create(
            event=self.event, student=self.waiting, position=1
        )
        self.client.force_login(self.admin)

    def make_event(self, number: int) -> Event:
        return Event.objects.create(
            title=f"Event {number}",
            description="Test",
            date=timezone.now() + timedelta(days=2),
            location="Hall",
            category=Event.Category.ACADEMIC,
            capacity=1,
            organizer=self.admin,
        )


class EventsMetaTests(EventsTestCase):
    MODELS = (Event, EventRegistration, EventWaitlistEntry)

    def assert_refused(self, constraint: str, model: type[Model], **values: object) -> None:
        with self.assertRaises(IntegrityError) as caught, transaction.atomic():
            model.objects.update(**values)
        self.assertIn(constraint, str(caught.exception))

    def test_every_field_has_translated_help_text(self) -> None:
        inherited = {"id", "created_at", "updated_at", "deleted_at"}
        for language in ("ru", "kk"):
            with translation.override(language):
                for model in self.MODELS:
                    for field in model._meta.local_fields:
                        if field.name not in inherited:
                            # a missing translation falls back to the English text
                            name = f"{language} {model.__name__}.{field.name}"
                            self.assertRegex(str(field.help_text), "[а-яё]", name)
                            self.assertRegex(str(field.verbose_name), "[а-яё]", name)

    def test_database_refuses_bad_rows(self) -> None:
        self.assert_refused("events_title_location_not_blank", Event, title="")
        self.assert_refused("events_title_location_not_blank", Event, location="")
        self.assert_refused("events_capacity_gte_1", Event, capacity=0)
        self.assert_refused("events_valid_category", Event, category="party")
        self.assert_refused("events_waitlist_position_gte_1", EventWaitlistEntry, position=0)

    def test_category_constraint_knows_every_choice(self) -> None:
        for category in Event.Category.values:
            Event.objects.update(category=category)


class EventsAdminPageTests(QueryBudgetMixin, EventsTestCase):
    def make_full_event(self, number: int) -> None:
        event = self.make_event(number + 1)
        EventRegistration.objects.create(event=event, student=self.student)
        EventWaitlistEntry.objects.create(event=event, student=self.waiting, position=1)

    def add_people(self, number: int) -> None:
        going = make_user(email=f"going{number}@kbtu.kz")
        queued = make_user(email=f"queued{number}@kbtu.kz")
        EventRegistration.objects.create(event=self.event, student=going)
        EventWaitlistEntry.objects.create(event=self.event, student=queued, position=number + 2)

    def test_lists_do_not_query_per_row(self) -> None:
        for number, model in enumerate(("event", "eventregistration", "eventwaitlistentry")):
            with self.subTest(model):
                self.assert_constant_queries(
                    reverse(f"admin:events_{model}_changelist"),
                    lambda row, start=number * 100: self.make_full_event(start + row),
                )

    def test_event_page_does_not_query_per_participant(self) -> None:
        self.assert_constant_queries(
            reverse("admin:events_event_change", args=[self.event.pk]), self.add_people
        )

    def test_counts_are_not_multiplied_and_skip_cancelled(self) -> None:
        self.add_people(0)
        self.add_people(1)
        self.registration.soft_delete()

        response = self.client.get(reverse("admin:events_event_changelist"))

        row = response.context["cl"].result_list[0]
        self.assertEqual((row.active_registrations, row.active_waitlist), (2, 3))

    def test_event_can_be_saved_with_people_on_the_page(self) -> None:
        url = reverse("admin:events_event_change", args=[self.event.pk])
        response = self.client.post(
            url,
            {
                "title": "Renamed",
                "description": "Test",
                "date": timezone.localtime(self.event.date).strftime("%Y-%m-%dT%H:%M"),
                "location": "Hall",
                "category": "academic",
                "capacity": 1,
                "registrations-TOTAL_FORMS": 1,
                "registrations-INITIAL_FORMS": 1,
                "waitlist-TOTAL_FORMS": 1,
                "waitlist-INITIAL_FORMS": 1,
            },
        )

        self.assertRedirects(response, reverse("admin:events_event_changelist"))
        self.event.refresh_from_db()
        self.assertEqual(self.event.title, "Renamed")
        self.assertTrue(EventRegistration.objects.active().filter(event=self.event).exists())

    def test_add_page_opens(self) -> None:
        self.assertEqual(self.client.get(reverse("admin:events_event_add")).status_code, 200)


class EventsAdminActionTests(EventsTestCase):
    def run_action(self, name: str, row: Model) -> list[str]:
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                reverse(f"admin:events_{row._meta.model_name}_changelist"),
                {"action": name, "_selected_action": [row.pk]},
                follow=True,
            )
        row.refresh_from_db()
        return [str(message) for message in response.context["messages"]]

    def test_cancel_and_restore_tell_the_participants(self) -> None:
        with patch(NOTIFY_CHANGED) as notify:
            shown = self.run_action("cancel_events", self.event)
            self.assertIsNotNone(self.event.deleted_at)
            self.assertEqual(shown, ["Events cancelled: 1."])
            self.assertIn("deleted_at", notify.call_args.args[1])

            self.run_action("restore_events", self.event)
            self.assertIsNone(self.event.deleted_at)
            self.assertEqual(notify.call_count, 2)
            restored = notify.call_args.args[1]

        _subject, body = render_email(
            "events/changed", {**event_context(self.event), "change": restored}, "en"
        )
        self.assertIn("The event is on again.", body)
        self.assertNotIn("Event cancelled", body)

    def test_cancel_registration_gives_the_seat_to_the_waitlist(self) -> None:
        with patch(PROMOTE) as promote:
            shown = self.run_action("cancel_registrations", self.registration)

        self.assertIsNotNone(self.registration.deleted_at)
        self.assertEqual(shown, ["Registrations cancelled: 1."])
        promote.assert_called_once_with(self.event.pk)

    def test_remove_from_waitlist(self) -> None:
        shown = self.run_action("remove_from_waitlist", self.entry)

        self.assertIsNotNone(self.entry.deleted_at)
        self.assertEqual(shown, ["Removed from the waitlist: 1."])

    def test_rows_of_a_cancelled_event_are_skipped(self) -> None:
        with patch(NOTIFY_CHANGED):
            self.run_action("cancel_events", self.event)

        self.assertEqual(
            self.run_action("cancel_registrations", self.registration),
            ["Registrations cancelled: 0."],
        )
        self.assertEqual(
            self.run_action("remove_from_waitlist", self.entry),
            ["Removed from the waitlist: 0."],
        )
