from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

from django.db import close_old_connections, connection
from django.test import TransactionTestCase, override_settings, skipUnlessDBFeature
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.tutoring.models import Booking, Subject, TutoringSession, TutorProfile
from apps.users.models import User


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
@skipUnlessDBFeature("has_select_for_update")
class BookingConcurrencyTests(TransactionTestCase):
    """Real simultaneous HTTP requests; SQLite cannot prove row-lock behavior."""

    def setUp(self) -> None:
        self.students = [self.user(f"student-{i}", User.Role.STUDENT) for i in range(2)]
        subject = Subject.objects.create(name="Concurrency")
        start = timezone.now() + timedelta(days=2)
        self.sessions = []
        for i in range(2):
            tutor = TutorProfile.objects.create(
                user=self.user(f"tutor-{i}", User.Role.TUTOR),
                headline="Tutor",
                hourly_rate=10,
            )
            tutor.subjects.add(subject)
            self.sessions.append(
                TutoringSession.objects.create(
                    tutor=tutor,
                    subject=subject,
                    title="Lesson",
                    starts_at=start,
                    ends_at=start + timedelta(hours=1),
                    capacity=1,
                )
            )

    @staticmethod
    def user(name: str, role: str) -> User:
        return User.objects.create_user(
            email=f"{name}@example.com",
            password="test",
            first_name=name,
            last_name="Test",
            role=role,
        )

    def simultaneous(self, jobs: list[tuple[int, int, bool]]) -> list[int]:
        barrier = Barrier(2)

        def post(job: tuple[int, int, bool]) -> int:
            close_old_connections()
            student_id, session_id, use_create = job
            try:
                client = APIClient()
                client.force_authenticate(User.objects.get(pk=student_id))
                barrier.wait(timeout=10)
                if use_create:
                    response = client.post(
                        reverse("tutoring_api:booking-list"), {"session": session_id}
                    )
                else:
                    response = client.post(
                        reverse("tutoring_api:session-book", kwargs={"pk": session_id})
                    )
                return response.status_code
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(post, jobs))
        return sorted(results)

    def test_two_students_compete_for_last_seat_via_both_entrypoints(self) -> None:
        results = self.simultaneous(
            [
                (self.students[0].pk, self.sessions[0].pk, False),
                (self.students[1].pk, self.sessions[0].pk, True),
            ]
        )
        self.assertEqual(results, [201, 400])
        self.assertEqual(Booking.objects.filter(status=Booking.Status.CONFIRMED).count(), 1)

    def test_same_student_cannot_book_overlapping_sessions_simultaneously(self) -> None:
        results = self.simultaneous(
            [
                (self.students[0].pk, self.sessions[0].pk, False),
                (self.students[0].pk, self.sessions[1].pk, True),
            ]
        )
        self.assertEqual(results, [201, 400])
        self.assertEqual(Booking.objects.filter(status=Booking.Status.CONFIRMED).count(), 1)
