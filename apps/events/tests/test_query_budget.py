"""Every events list and detail costs the same queries for 1 row and for 21 (E3-03)."""

from django.urls import reverse
from rest_framework.test import APITestCase

from apps.abstracts.testing import QueryBudgetMixin, clear_cache
from apps.clubs.models import Club
from apps.events.models import Event, EventRegistration, EventWaitlistEntry
from apps.events.tests.test_serializers_filters import event_url, make_event
from apps.users.tests.helpers import make_user


class EventsQueryBudgetTests(QueryBudgetMixin, APITestCase):
    def setUp(self) -> None:
        clear_cache()
        self.student = make_user()
        self.client.force_authenticate(self.student)

    def make_event(self, number: int) -> Event:
        # a new organizer and club per row: a missing select_related would show
        organizer = make_user(f"organizer{number}@kbtu.kz")
        club = Club.objects.create(
            name=f"Club {number}",
            description="Weekly meetings",
            category=Club.Category.ACADEMIC,
            president=organizer,
        )
        event = make_event(organizer, f"Event {number}", club=club)
        EventRegistration.objects.create(event=event, student=self.student)
        EventWaitlistEntry.objects.create(event=event, student=self.student, position=1)
        return event

    def join(self, event: Event, number: int) -> None:
        student = make_user(f"student{number}@kbtu.kz")
        EventRegistration.objects.create(event=event, student=student)
        EventWaitlistEntry.objects.create(event=event, student=student, position=number + 1)

    def test_event_list(self) -> None:
        self.assert_constant_queries(reverse("events_api:event-list"), self.make_event)

    def test_event_list_filtered_and_ordered(self) -> None:
        url = reverse("events_api:event-list")
        params = "?has_spots=true&category=campus&search=event&ordering=-registrations_count"

        self.assert_constant_queries(url + params, self.make_event)

    def test_upcoming(self) -> None:
        self.assert_constant_queries(reverse("events_api:event-upcoming"), self.make_event)

    def test_organized(self) -> None:
        def make_own_event(number: int) -> None:
            event = self.make_event(number)
            Event.objects.filter(pk=event.pk).update(organizer=self.student)

        self.assert_constant_queries(reverse("events_api:event-organized"), make_own_event)

    def test_event_detail_with_many_people(self) -> None:
        event = make_event(make_user("owner@kbtu.kz"), capacity=100)

        self.assert_constant_queries(event_url(event), lambda number: self.join(event, number))

    def test_participants(self) -> None:
        event = make_event(self.student, capacity=100)

        self.assert_constant_queries(
            event_url(event, "participants"), lambda number: self.join(event, number)
        )

    def test_my_registrations(self) -> None:
        self.assert_constant_queries(
            reverse("events_api:event-my-registrations"), self.make_event
        )

    def test_registration_list(self) -> None:
        self.assert_constant_queries(reverse("events_api:registration-list"), self.make_event)

    def test_registration_detail(self) -> None:
        registration = EventRegistration.objects.get(
            event=self.make_event(999), student=self.student
        )
        url = reverse("events_api:registration-detail", args=[registration.pk])

        self.assert_constant_queries(url, self.make_event)

    def test_waitlist(self) -> None:
        self.assert_constant_queries(reverse("events_api:waitlist-list"), self.make_event)
