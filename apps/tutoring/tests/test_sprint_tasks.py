from datetime import datetime, timedelta
from unittest.mock import patch

from django.core import mail
from django.core.cache import cache
from django.core.cache.backends.locmem import LocMemCache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.tutoring.cache import directory_key, rating_key
from apps.tutoring.models import Booking, Review, Subject, TutoringSession, TutorProfile
from apps.tutoring.services import book_session, cancel_session
from apps.tutoring.tasks import (
    notify_students_session_cancelled,
    request_reviews,
    send_booking_confirmation,
    send_session_reminders,
)
from apps.users.models import Notification, User


class TutoringLocMemCache(LocMemCache):
    def delete_pattern(self, pattern: str) -> int:
        self.clear()
        return 1


@override_settings(
    CACHES={
        "default": {
            "BACKEND": "apps.tutoring.tests.test_sprint_tasks.TutoringLocMemCache",
            "LOCATION": "tutoring-sprint-cache-tests",
        }
    },
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"],
)
class TutoringSprintTaskTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.student = cls.create_user("student")
        cls.second_student = cls.create_user("second-student")
        cls.third_student = cls.create_user("third-student")
        cls.tutor_user = cls.create_user("tutor", User.Role.TUTOR)
        cls.subject = Subject.objects.create(name="Sprint tutoring")
        cls.tutor = TutorProfile.objects.create(
            user=cls.tutor_user,
            headline="Tutor",
            hourly_rate=20,
        )
        cls.tutor.subjects.add(cls.subject)

    @staticmethod
    def create_user(name: str, role: str = User.Role.STUDENT) -> User:
        return User.objects.create_user(
            email=f"{name}@example.com",
            password="test-password",
            first_name=name,
            last_name="Test",
            role=role,
            preferred_language=User.Language.EN,
            is_email_verified=True,
        )

    def setUp(self) -> None:
        cache.clear()

    def make_session(self, *, starts_at: datetime, capacity: int = 1) -> TutoringSession:
        return TutoringSession.objects.create(
            tutor=self.tutor,
            subject=self.subject,
            title="Calculus",
            starts_at=starts_at,
            ends_at=starts_at + timedelta(hours=1),
            capacity=capacity,
        )

    def test_tutor_directory_cache_is_cleared_on_profile_and_subject_changes(self) -> None:
        url = reverse("tutoring_api:tutor-list")
        key = directory_key(f"http://testserver{url}", {})
        client = APIClient()
        client.force_authenticate(self.student)
        response = client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(cache.get(key), response.data)

        self.tutor.headline = "Updated headline"
        self.tutor.save()

        self.assertIsNone(cache.get(key))
        cache.set(key, response.data, 300)
        self.tutor.subjects.remove(self.subject)
        self.assertIsNone(cache.get(key))

    def test_rating_cache_is_cleared_when_review_is_saved_or_deleted(self) -> None:
        session = self.make_session(starts_at=timezone.now() - timedelta(days=2))
        booking = Booking.objects.create(student=self.student, session=session)
        key = rating_key(self.tutor.pk)
        cache.set(key, 5.0, 300)

        review = Review.objects.create(booking=booking, rating=4)
        self.assertIsNone(cache.get(key))
        client = APIClient()
        client.force_authenticate(self.student)
        response = client.get(
            reverse("tutoring_api:tutor-stats", kwargs={"pk": self.tutor.pk})
        )
        self.assertEqual(response.data["average_rating"], 4.0)
        self.assertEqual(cache.get(key), 4.0)
        review.delete()
        self.assertIsNone(cache.get(key))

    def test_booking_confirmation_emails_student_and_tutor(self) -> None:
        session = self.make_session(starts_at=timezone.now() + timedelta(days=1))
        booking = Booking.objects.create(student=self.student, session=session)

        send_booking_confirmation.run(booking.pk)

        self.assertEqual(len(mail.outbox), 2)
        self.assertCountEqual(
            [message.to[0] for message in mail.outbox],
            [self.student.email, self.tutor_user.email],
        )
        self.assertEqual(Notification.objects.filter(kind=Notification.Kind.TUTORING).count(), 2)

    def test_session_cancellation_notifies_only_affected_students(self) -> None:
        session = self.make_session(starts_at=timezone.now() + timedelta(days=1), capacity=3)
        booking = Booking.objects.create(student=self.student, session=session)
        unrelated = Booking.objects.create(student=self.second_student, session=session)
        third_booking = Booking.objects.create(student=self.third_student, session=session)
        Booking.objects.filter(pk__in=(booking.pk, unrelated.pk, third_booking.pk)).update(
            status=Booking.Status.CANCELLED
        )

        notify_students_session_cancelled.run(
            session.pk,
            [booking.pk, unrelated.pk, third_booking.pk],
        )

        self.assertEqual(len(mail.outbox), 3)
        self.assertCountEqual(
            [message.to[0] for message in mail.outbox],
            [self.student.email, self.second_student.email, self.third_student.email],
        )

    def test_session_reminders_are_sent_once_to_students_and_tutor(self) -> None:
        session = self.make_session(starts_at=timezone.now() + timedelta(minutes=30))
        Booking.objects.create(student=self.student, session=session)

        self.assertEqual(send_session_reminders.run(), 2)
        session.refresh_from_db()
        self.assertIsNotNone(session.reminder_sent_at)
        self.assertEqual(len(mail.outbox), 2)

        self.assertEqual(send_session_reminders.run(), 0)
        self.assertEqual(len(mail.outbox), 2)

    def test_review_requests_are_sent_once_only_when_no_review_exists(self) -> None:
        session = self.make_session(starts_at=timezone.now() - timedelta(days=2))
        booking = Booking.objects.create(student=self.student, session=session)
        reviewed_session = self.make_session(starts_at=timezone.now() - timedelta(days=3))
        reviewed_booking = Booking.objects.create(
            student=self.second_student,
            session=reviewed_session,
        )
        Review.objects.create(booking=reviewed_booking, rating=5)

        self.assertEqual(request_reviews.run(), 1)
        booking.refresh_from_db()
        self.assertIsNotNone(booking.review_requested_at)
        reviewed_booking.refresh_from_db()
        self.assertIsNone(reviewed_booking.review_requested_at)
        self.assertEqual(len(mail.outbox), 1)

        self.assertEqual(request_reviews.run(), 0)
        self.assertEqual(len(mail.outbox), 1)

    def test_rate_limits_return_429_for_book_cancel_and_review(self) -> None:
        future_session = self.make_session(starts_at=timezone.now() + timedelta(days=1))
        past_session = self.make_session(starts_at=timezone.now() - timedelta(days=2))
        booking = Booking.objects.create(student=self.student, session=past_session)
        client = APIClient()
        client.force_authenticate(self.student)

        with patch("apps.abstracts.ratelimit.hit", return_value=6) as hit:
            book_response = client.post(
                reverse("tutoring_api:session-book", kwargs={"pk": future_session.pk})
            )
            booking_create_response = client.post(
                reverse("tutoring_api:booking-list"),
                {"session": future_session.pk},
            )
            cancel_response = client.post(
                reverse("tutoring_api:booking-cancel", kwargs={"pk": booking.pk})
            )
            review_response = client.post(
                reverse("tutoring_api:review-list"),
                {"booking": booking.pk, "rating": 5},
            )

        self.assertEqual(book_response.status_code, 429)
        self.assertEqual(booking_create_response.status_code, 429)
        self.assertEqual(cancel_response.status_code, 429)
        self.assertEqual(review_response.status_code, 429)
        self.assertEqual(hit.call_args_list[0].args[0], hit.call_args_list[1].args[0])

    def test_booking_and_cancellation_enqueue_tasks_after_commit(self) -> None:
        session = self.make_session(starts_at=timezone.now() + timedelta(days=1))
        with (
            patch("apps.tutoring.tasks.send_booking_confirmation.delay") as confirmation,
            self.captureOnCommitCallbacks(execute=True),
        ):
            booking = book_session(self.student, session.pk)
        confirmation.assert_called_once_with(booking.pk)

        with (
            patch("apps.tutoring.tasks.notify_students_session_cancelled.delay") as cancelled,
            self.captureOnCommitCallbacks(execute=True),
        ):
            cancel_session(session.pk)
        cancelled.assert_called_once_with(session.pk, [booking.pk])

    def test_notifications_use_the_user_language(self) -> None:
        self.student.preferred_language = User.Language.RU
        self.student.save(update_fields=("preferred_language",))
        session = self.make_session(starts_at=timezone.now() + timedelta(days=1))
        booking = Booking.objects.create(student=self.student, session=session)

        send_booking_confirmation.run(booking.pk)

        student_email = next(
            message for message in mail.outbox if message.to == [self.student.email]
        )
        self.assertIn("Ваша запись", student_email.body)
