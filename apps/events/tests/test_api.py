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
