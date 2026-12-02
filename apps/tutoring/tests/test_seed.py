"""Task 5.7: the demo data from seed_tutoring works through the API, not only in the admin."""

from io import StringIO

from django.core.management import call_command
from django.test import override_settings
from django.urls import reverse
from redis.exceptions import RedisError
from rest_framework.test import APITestCase

from apps.abstracts.cache import invalidate_prefix
from apps.abstracts.testing import ClearRateLimitsMixin
from apps.tutoring.management.commands.seed_tutoring import DEFAULT_DEMO_PASSWORD
from apps.tutoring.models import Booking, Review, TutoringSession, TutorProfile
from apps.users.models import User


MATH_TUTOR = "demo.math.tutor@example.com"
STUDENT = "demo.student@example.com"


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class SeedTutoringAPITests(ClearRateLimitsMixin, APITestCase):
    def setUp(self) -> None:
        super().setUp()
        try:
            invalidate_prefix("tutoring:")  # cached pages of other tests must not leak in
        except RedisError:
            pass
        call_command("seed_tutoring", stdout=StringIO())

    def login(self, email: str, password: str = DEFAULT_DEMO_PASSWORD) -> None:
        response = self.client.post(
            reverse("users_api:auth-login"), {"email": email, "password": password}
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")

    @staticmethod
    def url(name: str, pk: int | None = None) -> str:
        return reverse(f"tutoring_api:{name}", kwargs={"pk": pk} if pk else None)

    def test_every_demo_account_can_log_in(self) -> None:
        demo_users = User.objects.filter(email__startswith="demo.")
        emails = list(demo_users.values_list("email", flat=True))
        self.assertEqual(len(emails), 6)
        for email in emails:
            with self.subTest(email=email):
                self.client.credentials()
                self.login(email)

    def test_an_existing_unverified_demo_user_is_verified_again(self) -> None:
        User.objects.filter(email=STUDENT).update(is_email_verified=False)
        call_command("seed_tutoring", stdout=StringIO())
        self.assertTrue(User.objects.get(email=STUDENT).is_email_verified)

    def test_the_password_option_is_used_by_the_api_login(self) -> None:
        call_command("seed_tutoring", password="AnotherDemo2026!", stdout=StringIO())
        self.login(STUDENT, "AnotherDemo2026!")

    def test_seeding_twice_creates_no_duplicates(self) -> None:
        counts = (User.objects.count(), TutorProfile.objects.count(), Booking.objects.count())
        call_command("seed_tutoring", stdout=StringIO())
        self.assertEqual(
            counts, (User.objects.count(), TutorProfile.objects.count(), Booking.objects.count())
        )

    def test_student_sees_the_directory_and_own_bookings(self) -> None:
        self.login(STUDENT)
        directory = self.client.get(self.url("tutor-list"))
        self.assertEqual(directory.status_code, 200, directory.data)
        self.assertEqual(directory.data["count"], 3)
        bookings = self.client.get(self.url("booking-my-bookings"))
        self.assertEqual(bookings.status_code, 200, bookings.data)
        self.assertEqual(bookings.data["count"], 3)

    def test_student_can_book_a_free_demo_session(self) -> None:
        self.login(STUDENT)
        workshop = TutoringSession.objects.get(title="Mechanics problem-solving workshop")
        response = self.client.post(self.url("session-book", workshop.pk))
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["status"], Booking.Status.CONFIRMED)

    def test_the_cancelled_demo_session_cannot_be_booked(self) -> None:
        self.login(STUDENT)
        cancelled = TutoringSession.objects.get(title="Cancelled mechanics session")
        response = self.client.post(self.url("session-book", cancelled.pk))
        self.assertEqual(response.status_code, 400, response.data)

    def test_tutor_sees_the_schedule_students_and_rating(self) -> None:
        self.login(MATH_TUTOR)
        profile = self.client.get(self.url("tutor-me"))
        self.assertEqual(profile.status_code, 200, profile.data)
        schedule = self.client.get(self.url("session-my-schedule"))
        self.assertEqual(schedule.data["count"], 3)
        open_session = TutoringSession.objects.get(title="Calculus clinic")
        students = self.client.get(self.url("session-students", open_session.pk))
        self.assertEqual(students.data["count"], 2)
        stats = self.client.get(self.url("tutor-stats", profile.data["id"]))
        self.assertEqual(stats.data["review_count"], 1)
        self.assertEqual(stats.data["average_rating"], 5.0)
        self.assertEqual(stats.data["sessions_taught"], 1)

    def test_demo_review_is_readable_through_the_api(self) -> None:
        self.login(STUDENT)
        reviews = self.client.get(self.url("review-list"))
        self.assertEqual(reviews.status_code, 200, reviews.data)
        self.assertEqual(reviews.data["count"], Review.objects.count())
