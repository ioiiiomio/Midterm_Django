"""Separate read / write serializers, nested fields and the FilterSets (E2-02, E3-03)."""

from datetime import timedelta

from django.urls import reverse
from django.utils import timezone, translation
from rest_framework import status
from rest_framework.test import APITestCase

from apps.abstracts.testing import clear_cache
from apps.clubs.models import Club
from apps.events.filters import EventFilterSet, RegistrationFilterSet, WaitlistFilterSet
from apps.events.models import Event, EventRegistration, EventWaitlistEntry
from apps.users.models import User
from apps.users.tests.helpers import make_admin, make_user


LIST_URL = reverse("events_api:event-list")
REGISTRATIONS_URL = reverse("events_api:registration-list")
WAITLIST_URL = reverse("events_api:waitlist-list")


def make_event(organizer: User, title: str = "Hackathon", **fields: object) -> Event:
    data = {
        "description": "Teams of 3-4",
        "date": timezone.now() + timedelta(days=3),
        "location": "Room 402",
        "category": Event.Category.CAMPUS,
        "capacity": 2,
    }
    data.update(fields)
    return Event.objects.create(title=title, organizer=organizer, **data)


def event_url(event: Event, action: str = "detail") -> str:
    return reverse(f"events_api:event-{action}", args=[event.pk])


class EventsTestCase(APITestCase):
    def setUp(self) -> None:
        clear_cache()
        self.owner = make_user("owner@kbtu.kz", first_name="Aru", last_name="Sadykova")
        self.student = make_user()
        self.club = Club.objects.create(
            name="Robotics Lab",
            description="Line followers",
            category=Club.Category.SCIENCE,
            president=self.owner,
        )
        self.event = make_event(self.owner, club=self.club)
        self.client.force_authenticate(self.student)


class EventSerializerSplitTests(EventsTestCase):
    def payload(self, **overrides: object) -> dict:
        data = {
            "title": "Career fair",
            "description": "Internships",
            "date": (timezone.now() + timedelta(days=5)).isoformat(),
            "location": "Main hall",
            "category": "academic",
            "capacity": 50,
        }
        data.update(overrides)
        return data

    def test_organizer_and_club_are_nested(self) -> None:
        for data in (
            self.client.get(LIST_URL).data["results"][0],
            self.client.get(event_url(self.event)).data,
        ):
            self.assertEqual(
                data["organizer"], {"id": self.owner.pk, "full_name": "Aru Sadykova"}
            )
            self.assertEqual(
                data["club"],
                {"id": self.club.pk, "name": "Robotics Lab", "category": "science"},
            )

    def test_event_without_a_club(self) -> None:
        event = make_event(self.owner, "No club")

        self.assertIsNone(self.client.get(event_url(event)).data["club"])

    def test_list_is_the_same_for_everyone(self) -> None:
        """The list is cached for all users, so per-user fields are only in the detail."""
        row = self.client.get(LIST_URL).data["results"][0]
        detail = self.client.get(event_url(self.event)).data

        self.assertEqual(
            set(detail) - set(row),
            {"waitlist_count", "is_registered", "created_at", "updated_at"},
        )

    def test_create_and_update_answer_like_the_detail_endpoint(self) -> None:
        created = self.client.post(LIST_URL, self.payload(club=self.club.pk), format="json")
        url = reverse("events_api:event-detail", args=[created.data["id"]])
        updated = self.client.patch(url, {"capacity": 10}, format="json")

        self.assertEqual(created.status_code, status.HTTP_201_CREATED)
        self.assertEqual(created.data["club"]["id"], self.club.pk)
        self.assertEqual(updated.data, self.client.get(url).data)
        self.assertEqual(updated.data["available_spots"], 10)

    def test_read_only_fields_in_the_body_are_ignored(self) -> None:
        body = self.payload(organizer=self.owner.pk, available_spots=999, registrations_count=7)

        response = self.client.post(LIST_URL, body, format="json")

        self.assertEqual(response.data["organizer"]["id"], self.student.pk)
        self.assertEqual(response.data["available_spots"], 50)
        self.assertEqual(response.data["registrations_count"], 0)

    def test_registration_nests_event_and_student(self) -> None:
        response = self.client.post(event_url(self.event, "register"))

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["event"]["title"], "Hackathon")
        self.assertEqual(response.data["student"]["email"], "student@kbtu.kz")
        self.assertEqual(
            self.client.get(REGISTRATIONS_URL).data["results"][0], response.data
        )


class EventCountTests(EventsTestCase):
    def test_counts_do_not_multiply_and_skip_cancelled(self) -> None:
        for number in range(2):
            EventRegistration.objects.create(
                event=self.event, student=make_user(f"seat{number}@kbtu.kz")
            )
        for number in range(3):
            EventWaitlistEntry.objects.create(
                event=self.event, student=make_user(f"wait{number}@kbtu.kz"), position=number + 1
            )
        EventRegistration.objects.create(event=self.event, student=self.student).soft_delete()
        EventWaitlistEntry.objects.create(
            event=self.event, student=self.student, position=4
        ).soft_delete()

        data = self.client.get(event_url(self.event)).data

        self.assertEqual(data["registrations_count"], 2)
        self.assertEqual(data["waitlist_count"], 3)
        self.assertEqual(data["available_spots"], 0)
        self.assertFalse(data["is_registered"])

    def test_available_spots_never_go_below_zero(self) -> None:
        for number in range(2):
            EventRegistration.objects.create(
                event=self.event, student=make_user(f"seat{number}@kbtu.kz")
            )
        # only possible past the API: it refuses a capacity below the participant count
        Event.objects.filter(pk=self.event.pk).update(capacity=1)

        self.assertEqual(self.client.get(event_url(self.event)).data["available_spots"], 0)

    def test_is_registered_is_per_user(self) -> None:
        EventRegistration.objects.create(event=self.event, student=self.student)

        mine = self.client.get(event_url(self.event)).data
        self.client.force_authenticate(self.owner)
        theirs = self.client.get(event_url(self.event)).data

        self.assertTrue(mine["is_registered"])
        self.assertFalse(theirs["is_registered"])


class EventFilterTests(EventsTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.full = make_event(
            self.student, "Career fair", capacity=1, category=Event.Category.ACADEMIC,
            date=timezone.now() + timedelta(days=10),
        )
        EventRegistration.objects.create(event=self.full, student=self.owner)

    def titles(self, url: str = LIST_URL, **params: object) -> list[str]:
        response = self.client.get(url, params)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        return [row["title"] for row in response.data["results"]]

    def day(self, days: int) -> str:
        return (timezone.localdate() + timedelta(days=days)).isoformat()

    def test_each_filter(self) -> None:
        for params, expected in (
            ({}, ["Hackathon", "Career fair"]),
            ({"category": "academic"}, ["Career fair"]),
            ({"organizer": self.owner.pk}, ["Hackathon"]),
            ({"club": self.club.pk}, ["Hackathon"]),
            ({"date": timezone.localdate(self.event.date).isoformat()}, ["Hackathon"]),
            ({"date_from": self.day(5)}, ["Career fair"]),
            ({"date_to": self.day(5)}, ["Hackathon"]),
            ({"date_from": self.day(1), "date_to": self.day(20)}, ["Hackathon", "Career fair"]),
            ({"has_spots": "true"}, ["Hackathon"]),
            ({"has_spots": "false"}, ["Career fair"]),
            ({"search": "402", "has_spots": "true"}, ["Hackathon"]),
            ({"ordering": "-registrations_count"}, ["Career fair", "Hackathon"]),
        ):
            with self.subTest(params=params):
                self.assertEqual(self.titles(**params), expected)

    def test_upcoming_and_organized_take_the_same_filters(self) -> None:
        upcoming = reverse("events_api:event-upcoming")
        organized = reverse("events_api:event-organized")

        self.assertEqual(self.titles(upcoming, has_spots="true"), ["Hackathon"])
        self.assertEqual(self.titles(upcoming, category="academic"), [])
        self.assertEqual(self.titles(organized, has_spots="false"), ["Career fair"])
        self.assertEqual(self.titles(organized, has_spots="true"), [])

    def test_a_bad_value_is_a_400(self) -> None:
        for field in ("date", "date_from", "date_to", "category", "organizer"):
            response = self.client.get(LIST_URL, {field: "bad"})

            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, field)
            self.assertIn(field, response.data["errors"])

    def test_registration_filters(self) -> None:
        self.client.force_authenticate(make_admin())
        EventRegistration.objects.create(event=self.event, student=self.student, attended=True)

        def events(**params: object) -> list[str]:
            rows = self.client.get(REGISTRATIONS_URL, params).data["results"]
            return [row["event"]["title"] for row in rows]

        self.assertEqual(events(event=self.event.pk), ["Hackathon"])
        self.assertEqual(events(attended="false"), ["Career fair"])
        self.assertEqual(events(attended="true"), ["Hackathon"])

    def test_waitlist_filter(self) -> None:
        EventWaitlistEntry.objects.create(event=self.full, student=self.student, position=1)

        def count(event: Event) -> int:
            return self.client.get(WAITLIST_URL, {"event": event.pk}).data["count"]

        self.assertEqual(count(self.full), 1)
        self.assertEqual(count(self.event), 0)

    def test_labels_are_translated(self) -> None:
        for filterset in (EventFilterSet, RegistrationFilterSet, WaitlistFilterSet):
            for name in filterset.base_filters:
                if name in ("created_after", "created_before", "attended"):
                    continue  # shared or built from the model field
                labels = set()
                for language in ("en", "ru", "kk"):
                    with translation.override(language):
                        labels.add(str(filterset.base_filters[name].label))
                self.assertEqual(len(labels), 3, (name, labels))
