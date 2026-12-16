"""Nested student_profile, annotated counts and query budgets (E3-01)."""

from datetime import timedelta

from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.abstracts.testing import QueryBudgetMixin
from apps.clubs.models import Club, Membership
from apps.events.models import Event, EventRegistration
from apps.users.models import Notification, StudentProfile, User
from apps.users.tests.helpers import make_admin, make_user


ME_URL = reverse("users_api:user-me")


def make_profile(user: User, number: int = 0) -> StudentProfile:
    return StudentProfile.objects.create(
        user=user, student_id=f"24B{number:06d}", faculty="SITE", year_of_study=2
    )


def join_club(user: User, number: int, status: str = Membership.Status.APPROVED) -> Membership:
    club = Club.objects.create(
        name=f"Club {number}",
        description="Weekly meetings",
        category=Club.Category.ACADEMIC,
        president=make_user(f"president{number}@kbtu.kz"),
    )
    membership, _created = Membership.objects.update_or_create(
        club=club, user=user, defaults={"status": status}
    )
    return membership


def register(user: User, number: int) -> EventRegistration:
    event = Event.objects.create(
        title=f"Event {number}",
        description="Talks",
        date=timezone.now() + timedelta(days=3),
        location="Main hall",
        category=Event.Category.ACADEMIC,
        organizer=make_user(f"organizer{number}@kbtu.kz"),
        capacity=10,
    )
    return EventRegistration.objects.create(event=event, student=user)


class NestedFieldTests(APITestCase):
    def setUp(self) -> None:
        self.user = make_user()
        self.client.force_authenticate(self.user)

    def test_student_profile_is_nested(self) -> None:
        profile = make_profile(self.user)

        self.assertEqual(
            self.client.get(ME_URL).data["student_profile"],
            {"id": profile.pk, "student_id": "24B000000", "faculty": "SITE", "year_of_study": 2},
        )

    def test_student_profile_is_null_when_missing_or_deleted(self) -> None:
        self.assertIsNone(self.client.get(ME_URL).data["student_profile"])

        make_profile(self.user).soft_delete()

        self.assertIsNone(self.client.get(ME_URL).data["student_profile"])

    def test_counts_do_not_multiply_each_other(self) -> None:
        """Three Count()s over three joins would answer 12 for every one of them."""
        for number in range(2):
            join_club(self.user, number)
            register(self.user, number)
        for number in range(3):
            Notification.objects.create(user=self.user, title=f"Notice {number}")

        data = self.client.get(ME_URL).data

        self.assertEqual(data["clubs_count"], 2)
        self.assertEqual(data["registrations_count"], 2)
        self.assertEqual(data["unread_notifications"], 3)

    def test_counts_skip_rows_the_user_no_longer_has(self) -> None:
        join_club(self.user, 0, status=Membership.Status.PENDING)
        join_club(self.user, 1).soft_delete()
        join_club(self.user, 2).club.soft_delete()
        register(self.user, 0).soft_delete()
        register(self.user, 1).event.soft_delete()
        Notification.objects.create(user=self.user, title="Read").mark_read()
        Notification.objects.create(user=self.user, title="Deleted").soft_delete()

        data = self.client.get(ME_URL).data

        self.assertEqual(data["clubs_count"], 0)
        self.assertEqual(data["registrations_count"], 0)
        self.assertEqual(data["unread_notifications"], 0)

    def test_counts_are_per_user(self) -> None:
        join_club(make_user("other@kbtu.kz"), 0)

        self.assertEqual(self.client.get(ME_URL).data["clubs_count"], 0)

    def test_set_language_answers_with_the_counts_too(self) -> None:
        Notification.objects.create(user=self.user, title="Hi")

        response = self.client.post(
            reverse("users_api:user-set-language"), {"language": "ru"}, format="json"
        )

        self.assertEqual(response.data["unread_notifications"], 1)
        self.assertEqual(response.data["role_display"], "Студент")


class UsersQueryBudgetTests(QueryBudgetMixin, APITestCase):
    """Every users list and detail costs the same queries for 1 row and for 21."""

    def setUp(self) -> None:
        self.admin = make_admin()
        self.student = make_user()
        self.client.force_authenticate(self.admin)

    def make_student(self, number: int) -> User:
        user = make_user(f"student{number}@kbtu.kz")
        make_profile(user, number)
        return user

    def make_activity(self, number: int) -> None:
        join_club(self.student, number)
        register(self.student, number)
        Notification.objects.create(user=self.student, title=f"Notice {number}")

    def make_notification(self, number: int) -> Notification:
        return Notification.objects.create(user=self.student, title=f"Notice {number}")

    def test_user_list(self) -> None:
        self.assert_constant_queries(reverse("users_api:user-list"), self.make_student)

    def test_user_list_filtered_and_searched(self) -> None:
        url = reverse("users_api:user-list") + "?role=student&search=student&ordering=-created_at"

        self.assert_constant_queries(url, self.make_student)

    def test_user_detail_with_a_lot_of_activity(self) -> None:
        make_profile(self.student)
        url = reverse("users_api:user-detail", args=[self.student.pk])

        self.assert_constant_queries(url, self.make_activity)

    def test_me(self) -> None:
        self.client.force_authenticate(self.student)

        self.assert_constant_queries(ME_URL, self.make_activity)

    def test_student_profile_list(self) -> None:
        self.assert_constant_queries(reverse("users_api:student-profile-list"), self.make_student)

    def test_student_profile_detail(self) -> None:
        profile = make_profile(self.student, 999)
        url = reverse("users_api:student-profile-detail", args=[profile.pk])

        self.assert_constant_queries(url, self.make_student)

    def test_notification_list(self) -> None:
        self.client.force_authenticate(self.student)

        self.assert_constant_queries(
            reverse("users_api:notification-list") + "?unread=true", self.make_notification
        )

    def test_notification_detail(self) -> None:
        self.client.force_authenticate(self.student)
        url = reverse("users_api:notification-detail", args=[self.make_notification(999).pk])

        self.assert_constant_queries(url, self.make_notification)
