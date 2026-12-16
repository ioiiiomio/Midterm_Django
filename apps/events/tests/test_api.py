from datetime import timedelta

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.events.models import Event, EventRegistration
from apps.users.models import User


class EventAPITests(TestCase):
    def setUp(self) -> None:
        self.owner = User.objects.create_user(email="owner@kbtu.kz", password="pass")
        self.other = User.objects.create_user(
            email="student@kbtu.kz", password="pass", role="student"
        )
        self.event = Event.objects.create(
            title="Test",
            description="Test",
            date=timezone.now() + timedelta(days=1),
            location="Hall",
            category="academic",
            capacity=1,
            organizer=self.owner,
        )
        self.client = APIClient()
        self.client.force_authenticate(self.other)
        self.url = f"/api/v1/events/events/{self.event.pk}/"

    def test_other_user_cannot_manage(self) -> None:
        for response in [
            self.client.patch(self.url, {"title": "Changed"}),
            self.client.delete(self.url),
            self.client.get(self.url + "participants/"),
        ]:
            self.assertEqual(response.status_code, 403)
        reg = EventRegistration.objects.create(event=self.event, student=self.other)
        response = self.client.post(f"/api/v1/events/registrations/{reg.pk}/check_in/")
        self.assertEqual(response.status_code, 403)

    def test_register_cancel_rejoin(self) -> None:
        self.assertEqual(self.client.post(self.url + "register/").status_code, 201)
        self.assertEqual(self.client.post(self.url + "register/").status_code, 400)
        self.assertEqual(self.client.post(self.url + "cancel_registration/").status_code, 204)
        self.assertEqual(self.client.post(self.url + "register/").status_code, 201)
        self.assertEqual(EventRegistration.objects.active().count(), 1)

    def test_owner_soft_delete(self) -> None:
        self.client.force_authenticate(self.owner)
        self.assertEqual(self.client.delete(self.url).status_code, 204)
        self.assertTrue(Event.objects.filter(pk=self.event.pk).exists())
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_owner_check_in_cutoff(self) -> None:
        reg = EventRegistration.objects.create(event=self.event, student=self.other)
        self.client.force_authenticate(self.owner)
        url = f"/api/v1/events/registrations/{reg.pk}/check_in/"
        self.assertEqual(self.client.post(url).status_code, 400)
        Event.objects.filter(pk=self.event.pk).update(date=timezone.now() - timedelta(hours=1))
        self.assertEqual(self.client.post(url).status_code, 200)
        reg.refresh_from_db()
        self.assertTrue(reg.attended)

    def test_waitlist_and_own_visibility(self) -> None:
        EventRegistration.objects.create(event=self.event, student=self.owner)
        self.assertEqual(self.client.post(self.url + "join_waitlist/").status_code, 201)
        self.assertEqual(self.client.post(self.url + "join_waitlist/").status_code, 400)
        url = "/api/v1/events/waitlist/"
        entry = self.client.get(url).data["results"][0]
        self.client.force_authenticate(self.owner)
        self.assertEqual(self.client.delete(url + str(entry["id"]) + "/").status_code, 404)
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.delete(url + str(entry["id"]) + "/").status_code, 204)

    def test_tutor_cannot_register(self) -> None:
        self.other.role = "tutor"
        self.other.save()
        self.assertEqual(self.client.post(self.url + "register/").status_code, 403)
        self.assertEqual(self.client.post(self.url + "join_waitlist/").status_code, 403)

    def test_organizer_cannot_be_spoofed(self) -> None:
        response = self.client.post(
            "/api/v1/events/events/",
            {
                "title": "New",
                "description": "New",
                "location": "Hall",
                "date": (timezone.now() + timedelta(days=2)).isoformat(),
                "category": "academic",
                "capacity": 5,
                "organizer": self.owner.pk,
            },
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["organizer"]["id"], self.other.pk)
