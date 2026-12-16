"""API equivalents of the 32 Midterm scenarios; frozen HTML regressions remain separate."""

from datetime import timedelta
from unittest.mock import patch

from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.events.models import Event, EventRegistration
from apps.users.models import User


class MidtermAPIRegressionTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:  # noqa: N802
        cls.owner = User.objects.create_user(email="owner-api@kbtu.kz")
        cls.student = User.objects.create_user(email="student-api@kbtu.kz")
        cls.admin = User.objects.create_user(email="admin-api@kbtu.kz", role="admin")
        cls.event = Event.objects.create(
            title="Campus cleanup",
            description="Help campus",
            location="Hall",
            date=timezone.now() + timedelta(days=3),
            category="volunteering",
            organizer=cls.owner,
            capacity=2,
        )

    def setUp(self) -> None:
        cache.clear()
        counter = patch("apps.abstracts.ratelimit.hit", return_value=1)
        counter.start()
        self.addCleanup(counter.stop)
        self.client = APIClient()
        self.client.force_authenticate(self.student)
        self.list_url = reverse("events_api:event-list")
        self.detail = reverse("events_api:event-detail", args=[self.event.pk])

    def action(self, name: str) -> str:
        return reverse("events_api:event-" + name, args=[self.event.pk])

    def payload(self, **changes: object) -> dict:
        data = {
            "title": "New event",
            "description": "Description",
            "location": "Room 42",
            "date": self.event.date.isoformat(),
            "category": "academic",
            "capacity": 5,
        }
        data.update(changes)
        return data

    def register(self, user: User) -> object:
        self.client.force_authenticate(user)
        return self.client.post(self.action("register"))

    def test_public_list_and_detail(self) -> None:
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(self.list_url).status_code, 401)
        self.assertEqual(self.client.get(self.detail).status_code, 401)
        self.client.force_authenticate(self.student)
        self.assertEqual(self.client.get(self.detail).data["title"], self.event.title)
        self.assertEqual(self.client.get(self.list_url).data["count"], 1)

    def test_filters(self) -> None:
        date = timezone.localdate(self.event.date).isoformat()
        for params, count in [
            ({"date": date}, 1),
            ({"date": "2000-01-01"}, 0),
            ({"category": "volunteering"}, 1),
            ({"category": "academic"}, 0),
            ({"date": date, "category": "volunteering"}, 1),
            ({"date": date, "category": "academic"}, 0),
        ]:
            with self.subTest(params=params):
                self.assertEqual(self.client.get(self.list_url, params).data["count"], count)

    def test_invalid_filters_display_errors(self) -> None:
        for field in ("date", "category"):
            response = self.client.get(self.list_url, {field: "bad"})
            self.assertEqual(response.status_code, 400)
            self.assertIn(field, response.data["errors"])

    def test_create_and_server_assigned_organizer(self) -> None:
        response = self.client.post(self.list_url, self.payload(organizer=self.owner.pk))
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["organizer"]["id"], self.student.pk)

    def test_owner_edits_event(self) -> None:
        self.client.force_authenticate(self.owner)
        self.assertEqual(self.client.patch(self.detail, {"title": "Edited"}).status_code, 200)
        self.event.refresh_from_db()
        self.assertEqual(self.event.title, "Edited")

    def test_delete_confirmation_then_soft_delete(self) -> None:
        self.client.force_authenticate(self.owner)
        self.assertEqual(self.client.delete(self.detail).status_code, 204)
        self.event.refresh_from_db()
        self.assertIsNotNone(self.event.deleted_at)
        self.assertEqual(self.client.get(self.detail).status_code, 404)
        self.assertEqual(self.client.get(self.list_url).data["count"], 0)

    def test_other_user_cannot_edit_or_delete(self) -> None:
        self.assertEqual(self.client.patch(self.detail, {"title": "Stolen"}).status_code, 403)
        self.assertEqual(self.client.delete(self.detail).status_code, 403)

    def test_admin_can_manage(self) -> None:
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.client.patch(self.detail, {"title": "Admin edit"}).status_code, 200)
        self.assertEqual(self.client.delete(self.detail).status_code, 204)

    def test_staff_alone_does_not_grant_ownership(self) -> None:
        self.student.is_staff = True
        self.student.save()
        self.assertEqual(self.client.delete(self.detail).status_code, 403)

    def test_mutations_require_login(self) -> None:
        self.client.force_authenticate(None)
        for method, url, data in [
            ("post", self.list_url, self.payload()),
            ("patch", self.detail, {"title": "bad"}),
            ("delete", self.detail, {}),
            ("post", self.action("register"), {}),
            ("post", self.action("cancel-registration"), {}),
        ]:
            self.assertEqual(getattr(self.client, method)(url, data).status_code, 401)
        self.assertEqual(Event.objects.count(), 1)
        self.assertFalse(EventRegistration.objects.exists())

    def test_get_cannot_register_or_cancel(self) -> None:
        for name in ("register", "cancel-registration", "join-waitlist"):
            self.assertEqual(self.client.get(self.action(name)).status_code, 405)

    def test_csrf_required(self) -> None:
        # JWT replaces session/CSRF authentication for these API endpoints.
        client = APIClient(enforce_csrf_checks=True)
        self.assertEqual(client.post(self.action("register")).status_code, 401)
        client.credentials(HTTP_AUTHORIZATION="Bearer " + str(AccessToken.for_user(self.student)))
        self.assertEqual(client.post(self.action("register")).status_code, 201)

    def test_registration_and_participants(self) -> None:
        self.assertEqual(self.register(self.student).status_code, 201)
        self.assertEqual(self.client.get(self.action("participants")).status_code, 403)
        self.client.force_authenticate(self.owner)
        participants = self.client.get(self.action("participants"))
        self.assertEqual(participants.status_code, 200)
        self.assertEqual(participants.data[0]["student"]["id"], self.student.pk)
        self.assertEqual(self.event.available_spots, 1)

    def test_duplicate_registration_message(self) -> None:
        self.register(self.student)
        response = self.register(self.student)
        self.assertEqual(response.status_code, 400)
        self.assertIn("already registered", str(response.data))
        self.assertEqual(self.event.registration_count, 1)

    def test_duplicate_database_constraint(self) -> None:
        self.register(self.student)
        with self.assertRaises(IntegrityError), transaction.atomic():
            EventRegistration.objects.create(event=self.event, student=self.student)

    def test_full_event(self) -> None:
        self.event.capacity = 1
        self.event.save()
        self.register(self.owner)
        response = self.register(self.student)
        self.assertEqual(response.status_code, 400)
        self.assertTrue(response.data["waitlist_available"])
        self.assertIn("This event is full.", str(response.data))

    def test_cancel_only_own_registration_and_rejoin(self) -> None:
        self.register(self.owner)
        pk = self.register(self.student).data["id"]
        self.client.post(self.action("cancel-registration"), {"student": self.owner.pk})
        self.assertTrue(EventRegistration.objects.active().filter(student=self.owner).exists())
        self.assertEqual(self.event.registration_count, 1)
        self.assertEqual(self.register(self.student).data["id"], pk)

    def test_cancelling_without_registration_is_safe(self) -> None:
        for _ in range(2):
            self.assertEqual(self.client.post(self.action("cancel-registration")).status_code, 204)

    def test_service_cancellation_frees_place_for_another_student(self) -> None:
        self.event.capacity = 1
        self.event.save()
        self.register(self.student)
        self.client.post(self.action("cancel-registration"))
        self.assertEqual(self.register(self.owner).status_code, 201)

    def test_superuser_can_manage(self) -> None:
        self.student.is_superuser = True
        self.student.save()
        self.assertEqual(self.client.patch(self.detail, {"title": "Super"}).status_code, 200)

    def test_admin_pages_and_registration_controls(self) -> None:
        self.register(self.student)
        self.client.force_authenticate(self.admin)
        url = reverse("events_api:registration-list")
        self.assertEqual(self.client.get(url).data["count"], 1)
        self.assertEqual(self.client.post(url, {"event": self.event.pk}).status_code, 405)
        self.assertEqual(self.client.patch(self.detail, {"capacity": 0}).status_code, 400)

    def test_started_event_registration_closed(self) -> None:
        Event.objects.filter(pk=self.event.pk).update(date=timezone.now() - timedelta(hours=1))
        self.assertEqual(self.register(self.student).status_code, 400)
        self.assertFalse(EventRegistration.objects.exists())

    def test_deleted_event_actions_return_404(self) -> None:
        self.event.soft_delete()
        self.client.force_authenticate(self.owner)
        for method, url in [
            ("get", self.detail),
            ("patch", self.detail),
            ("delete", self.detail),
            ("post", self.action("register")),
            ("post", self.action("cancel-registration")),
        ]:
            self.assertEqual(getattr(self.client, method)(url).status_code, 404)

    def test_missing_event_returns_404(self) -> None:
        self.assertEqual(
            self.client.get(reverse("events_api:event-detail", args=[99999])).status_code, 404
        )

    def test_form_validation(self) -> None:
        for invalid in [
            {"date": "bad"},
            {"date": (timezone.now() - timedelta(days=1)).isoformat()},
            {"capacity": 0},
            {"capacity": -1},
            {"category": "bad"},
            {"title": ""},
            {"location": ""},
            {"description": ""},
        ]:
            with self.subTest(invalid=invalid):
                self.assertEqual(
                    self.client.post(self.list_url, self.payload(**invalid)).status_code, 400
                )
        self.assertEqual(self.client.post(self.list_url, self.payload()).status_code, 201)

    def test_unchanged_past_date_can_be_corrected(self) -> None:
        original = timezone.now() - timedelta(hours=1)
        Event.objects.filter(pk=self.event.pk).update(date=original)
        self.client.force_authenticate(self.owner)
        response = self.client.patch(self.detail, {"location": "New hall"})
        self.assertEqual(response.status_code, 200)
        self.event.refresh_from_db()
        self.assertEqual(self.event.date, original)

    def test_invalid_create_does_not_save(self) -> None:
        self.assertEqual(self.client.post(self.list_url, self.payload(capacity=0)).status_code, 400)
        self.assertEqual(Event.objects.count(), 1)

    def test_capacity_cannot_shrink_below_participants(self) -> None:
        self.register(self.owner)
        self.register(self.student)
        self.client.force_authenticate(self.owner)
        self.assertEqual(self.client.patch(self.detail, {"capacity": 1}).status_code, 400)
        self.event.refresh_from_db()
        self.assertEqual(self.event.capacity, 2)

    def test_database_capacity_and_category_constraints(self) -> None:
        for changes in ({"capacity": 0}, {"category": "invalid"}):
            with self.assertRaises(IntegrityError), transaction.atomic():
                Event.objects.filter(pk=self.event.pk).update(**changes)

    def test_model_relationships_and_strings(self) -> None:
        registration = self.register(self.student).data
        self.assertEqual(str(self.event), self.event.title)
        self.assertEqual(registration["event"]["id"], self.event.pk)
        self.assertEqual(self.client.get(self.detail).data["organizer"]["id"], self.owner.pk)

    def test_logged_in_home_navbar_integration(self) -> None:
        response = self.client.get(reverse("events_api:api-root"))
        self.assertEqual(response.status_code, 200)
        self.assertIn("events", response.data)
        self.assertIn("registrations", response.data)
        self.assertIn("waitlist", response.data)
