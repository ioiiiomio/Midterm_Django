from datetime import timedelta
from io import StringIO

from django.core.management import call_command
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone, translation
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import RefreshToken

from apps.abstracts.testing import ClearRateLimitsMixin, clear_rate_limits
from apps.tutoring.cache import invalidate_all
from apps.tutoring.models import Booking, Review, Subject, TutoringSession, TutorProfile
from apps.users.models import User


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class TutoringAPITests(ClearRateLimitsMixin, APITestCase):
    def setUp(self) -> None:
        # Rate-limit counters and cached pages live in Redis, which test transactions do not
        # roll back (and TestCase never runs on_commit hooks), so every test starts clean.
        super().setUp()
        invalidate_all()

    @classmethod
    def setUpTestData(cls) -> None:
        cls.student = cls.user("student")
        cls.other_student = cls.user("other-student")
        cls.tutor_user = cls.user("tutor", User.Role.TUTOR)
        cls.other_tutor_user = cls.user("other-tutor", User.Role.TUTOR)
        cls.admin = cls.user("admin", User.Role.ADMIN)
        cls.subject = Subject.objects.create(name="Math")
        cls.other_subject = Subject.objects.create(name="Physics")
        cls.tutor = cls.profile(cls.tutor_user)
        cls.other_tutor = cls.profile(cls.other_tutor_user)
        cls.session = cls.session_for(cls.tutor)
        cls.other_session = cls.session_for(cls.other_tutor)

    @staticmethod
    def user(name: str, role: str = User.Role.STUDENT) -> User:
        return User.objects.create_user(
            email=f"{name}@example.com",
            password="CampusHub2026!",
            first_name=name,
            last_name="Test",
            role=role,
            is_email_verified=True,
        )

    @classmethod
    def profile(cls, user: User) -> TutorProfile:
        profile = TutorProfile.objects.create(user=user, headline="Math mentor", hourly_rate=25)
        profile.subjects.add(cls.subject)
        return profile

    @classmethod
    def session_for(cls, tutor: TutorProfile, days: int = 2) -> TutoringSession:
        start = timezone.now() + timedelta(days=days)
        return TutoringSession.objects.create(
            tutor=tutor,
            subject=cls.subject,
            title="Algebra",
            starts_at=start,
            ends_at=start + timedelta(hours=1),
            capacity=1,
        )

    def login(self, user: User | None = None) -> None:
        self.client.force_authenticate(user=user or self.student)

    @staticmethod
    def url(name: str, pk: int | None = None) -> str:
        return reverse(f"tutoring_api:{name}", kwargs={"pk": pk} if pk else None)

    def booking(self, *, past: bool = False, student: User | None = None) -> Booking:
        session = self.session_for(self.tutor, days=-2) if past else self.session
        return Booking.objects.create(student=student or self.student, session=session)

    def review(self, *, age: int = 0) -> Review:
        review = Review.objects.create(booking=self.booking(past=True), rating=4, comment="Good")
        if age:
            Review.objects.filter(pk=review.pk).update(
                created_at=timezone.now() - timedelta(days=age)
            )
            review.refresh_from_db()
        return review

    def test_every_resource_requires_authentication(self) -> None:
        for resource in ("tutor", "session", "booking", "review"):
            with self.subTest(resource=resource):
                self.assertEqual(self.client.get(self.url(f"{resource}-list")).status_code, 401)

    def test_jwt_authentication_works(self) -> None:
        token = RefreshToken.for_user(self.student).access_token
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        self.assertEqual(self.client.get(self.url("tutor-list")).status_code, 200)

    def test_directory_filters_subject_and_q(self) -> None:
        self.login()
        url = self.url("tutor-list")
        response = self.client.get(url, {"subject": self.subject.pk, "q": "mentor"})
        self.assertEqual(response.data["count"], 2)
        self.assertEqual(self.client.get(url, {"subject": self.other_subject.pk}).data["count"], 0)
        self.assertEqual(self.client.get(url, {"q": "missing"}).data["count"], 0)
        self.assertEqual(self.client.get(url, {"subject": "bad"}).data["count"], 0)

    def test_directory_hides_unavailable_deleted_and_inactive_tutors(self) -> None:
        self.login()
        self.tutor.is_available = False
        self.tutor.save()
        self.other_tutor.soft_delete()
        self.assertEqual(self.client.get(self.url("tutor-list")).data["count"], 0)
        self.other_tutor.deleted_at = None
        self.other_tutor.save()
        self.other_tutor_user.is_active = False
        self.other_tutor_user.save()
        self.assertEqual(self.client.get(self.url("tutor-list")).data["count"], 0)

    def test_profile_create_binds_owner_and_rejects_duplicate(self) -> None:
        new_tutor = self.user("new-tutor", User.Role.TUTOR)
        self.login(new_tutor)
        data = {
            "user": self.tutor_user.pk,
            "headline": "New",
            "subjects": [self.subject.pk],
            "hourly_rate": "10.00",
        }
        response = self.client.post(self.url("tutor-list"), data)
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["user"], new_tutor.pk)
        self.assertEqual(self.client.post(self.url("tutor-list"), data).status_code, 400)

    def test_only_tutor_can_create_profile(self) -> None:
        for user in (self.student, self.admin):
            self.login(user)
            self.assertEqual(self.client.post(self.url("tutor-list"), {}).status_code, 403)

    def test_profile_me_patch_owns_profile_and_hides_deleted_subjects(self) -> None:
        self.login(self.tutor_user)
        self.subject.soft_delete()
        response = self.client.patch(self.url("tutor-me"), {"headline": "Updated"})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["subjects"], [])
        self.assertEqual(self.client.get(self.url("tutor-me")).data["headline"], "Updated")
        self.login()
        self.assertEqual(self.client.get(self.url("tutor-me")).status_code, 403)

    def test_other_tutor_cannot_edit_or_delete_profile(self) -> None:
        self.login(self.other_tutor_user)
        url = self.url("tutor-detail", self.tutor.pk)
        self.assertEqual(self.client.patch(url, {"headline": "Stolen"}).status_code, 403)
        self.assertEqual(self.client.delete(url).status_code, 403)

    def test_profile_delete_is_soft_and_cancels_future_bookings(self) -> None:
        booking = self.booking()
        self.login(self.tutor_user)
        response = self.client.delete(self.url("tutor-detail", self.tutor.pk))
        self.assertEqual(response.status_code, 204)
        self.tutor.refresh_from_db()
        booking.refresh_from_db()
        self.assertIsNotNone(self.tutor.deleted_at)
        self.assertEqual(booking.status, Booking.Status.CANCELLED)

    def test_profile_extra_actions_stats_reviews_and_available_sessions(self) -> None:
        review = self.review()
        self.login()
        stats = self.client.get(self.url("tutor-stats", self.tutor.pk))
        self.assertEqual(
            stats.data, {"average_rating": 4.0, "review_count": 1, "sessions_taught": 1}
        )
        reviews = self.client.get(self.url("tutor-reviews", self.tutor.pk))
        self.assertEqual(reviews.data["results"][0]["id"], review.pk)
        available = self.client.get(self.url("tutor-available-sessions", self.tutor.pk))
        self.assertEqual([row["id"] for row in available.data["results"]], [self.session.pk])
        self.booking()
        self.assertEqual(
            self.client.get(
                self.url("tutor-available-sessions", self.tutor.pk),
            ).data["count"],
            0,
        )

    def session_payload(self, **changes: object) -> dict:
        start = timezone.now() + timedelta(days=5)
        return {
            "subject": self.subject.pk,
            "title": "New session",
            "starts_at": start.isoformat(),
            "ends_at": (start + timedelta(hours=1)).isoformat(),
            **changes,
        }

    def test_create_session_binds_tutor_and_ignores_internal_flags(self) -> None:
        self.login(self.tutor_user)
        response = self.client.post(
            self.url("session-list"),
            self.session_payload(
                tutor=self.other_tutor.pk,
                is_cancelled=True,
                reminder_sent_at=timezone.now().isoformat(),
            ),
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["tutor"], self.tutor.pk)
        self.assertFalse(response.data["is_cancelled"])
        self.assertIsNone(response.data["reminder_sent_at"])

    def test_student_cannot_create_session(self) -> None:
        self.login()
        self.assertEqual(self.client.post(self.url("session-list"), {}).status_code, 403)

    def test_session_model_rules_return_400(self) -> None:
        self.login(self.tutor_user)
        for data in (
            self.session_payload(subject=self.other_subject.pk),
            self.session_payload(capacity=0),
            self.session_payload(starts_at=(timezone.now() - timedelta(days=1)).isoformat()),
            self.session_payload(ends_at=(timezone.now() - timedelta(days=1)).isoformat()),
            self.session_payload(
                starts_at=self.session.starts_at.isoformat(),
                ends_at=self.session.ends_at.isoformat(),
            ),
        ):
            with self.subTest(data=data):
                self.assertEqual(self.client.post(self.url("session-list"), data).status_code, 400)

    def test_other_tutor_cannot_manage_session_or_read_students(self) -> None:
        self.login(self.other_tutor_user)
        self.assertEqual(
            self.client.patch(
                self.url("session-detail", self.session.pk), {"title": "Stolen"}
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.delete(self.url("session-detail", self.session.pk)).status_code, 403
        )
        self.assertEqual(
            self.client.post(self.url("session-cancel", self.session.pk)).status_code, 403
        )
        self.assertEqual(
            self.client.get(self.url("session-students", self.session.pk)).status_code, 403
        )

    def test_owner_can_update_session_and_get_schedule_and_students(self) -> None:
        booking = self.booking()
        self.login(self.tutor_user)
        response = self.client.patch(self.url("session-detail", self.session.pk), {"title": "New"})
        self.assertEqual(response.status_code, 200, response.data)
        schedule = self.client.get(self.url("session-my-schedule"))
        self.assertEqual([row["id"] for row in schedule.data["results"]], [self.session.pk])
        students = self.client.get(self.url("session-students", self.session.pk))
        self.assertEqual(students.data["results"][0]["student"], booking.student_id)
        self.login()
        self.assertEqual(self.client.get(self.url("session-my-schedule")).status_code, 403)
        self.assertEqual(
            self.client.get(self.url("session-students", self.session.pk)).status_code, 403
        )

    def test_session_cancel_cancels_bookings(self) -> None:
        booking = self.booking()
        self.login(self.tutor_user)
        self.assertEqual(
            self.client.post(self.url("session-cancel", self.session.pk)).status_code, 200
        )
        booking.refresh_from_db()
        self.session.refresh_from_db()
        self.assertTrue(self.session.is_cancelled)
        self.assertEqual(booking.status, Booking.Status.CANCELLED)

    def test_session_delete_is_soft_and_cancels_bookings(self) -> None:
        booking = self.booking()
        self.login(self.tutor_user)
        self.assertEqual(
            self.client.delete(self.url("session-detail", self.session.pk)).status_code, 204
        )
        self.session.refresh_from_db()
        booking.refresh_from_db()
        self.assertIsNotNone(self.session.deleted_at)
        self.assertEqual(booking.status, Booking.Status.CANCELLED)
        self.assertEqual(
            self.client.get(self.url("session-detail", self.session.pk)).status_code, 404
        )

    def test_past_session_cannot_be_cancelled(self) -> None:
        past = self.session_for(self.tutor, days=-2)
        self.login(self.tutor_user)
        self.assertEqual(self.client.post(self.url("session-cancel", past.pk)).status_code, 400)

    def test_booking_both_entrypoints_share_duplicate_and_capacity_rules(self) -> None:
        self.login()
        response = self.client.post(
            self.url("session-book", self.session.pk), {"student": self.other_student.pk}
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["student"], self.student.pk)
        self.assertEqual(
            self.client.post(self.url("booking-list"), {"session": self.session.pk}).status_code,
            400,
        )
        self.login(self.other_student)
        response = self.client.post(self.url("booking-list"), {"session": self.session.pk})
        self.assertEqual(response.status_code, 400)
        self.assertIn("This tutoring session is full.", str(response.data))
        self.assertEqual(Booking.objects.count(), 1)

    def test_booking_create_ignores_status_student_and_task_flags(self) -> None:
        self.login()
        response = self.client.post(
            self.url("booking-list"),
            {
                "session": self.session.pk,
                "student": self.other_student.pk,
                "status": "cancelled",
                "review_requested_at": timezone.now().isoformat(),
            },
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["student"], self.student.pk)
        self.assertEqual(response.data["status"], "confirmed")
        self.assertIsNone(response.data["review_requested_at"])

    def test_tutor_and_admin_cannot_book(self) -> None:
        for user in (self.tutor_user, self.other_tutor_user, self.admin):
            self.login(user)
            # The role restriction applies to create/book; reads still use owner filtering.
            listing = self.client.get(self.url("booking-list"))
            self.assertEqual(listing.status_code, 200)
            self.assertEqual(listing.data["count"], 0)
            self.assertEqual(
                self.client.post(self.url("session-book", self.session.pk)).status_code, 403
            )
            self.assertEqual(
                self.client.post(
                    self.url("booking-list"), {"session": self.session.pk}
                ).status_code,
                403,
            )

    def test_student_cannot_book_overlapping_sessions(self) -> None:
        self.booking()
        self.login()
        response = self.client.post(self.url("session-book", self.other_session.pk))
        self.assertEqual(response.status_code, 400)
        self.assertIn("overlaps", str(response.data))

    def test_booking_cancel_and_rebook_restore_same_row(self) -> None:
        booking = self.booking()
        self.login()
        self.assertEqual(self.client.post(self.url("booking-cancel", booking.pk)).status_code, 200)
        response = self.client.post(self.url("booking-list"), {"session": self.session.pk})
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["id"], booking.pk)
        self.assertEqual(response.data["status"], "confirmed")

    def test_booking_cancel_after_start_denied(self) -> None:
        booking = self.booking(past=True)
        self.login()
        self.assertEqual(self.client.post(self.url("booking-cancel", booking.pk)).status_code, 400)

    def test_booking_visibility_and_unsupported_writes(self) -> None:
        booking = self.booking(student=self.other_student)
        self.login()
        self.assertEqual(self.client.get(self.url("booking-list")).data["count"], 0)
        self.assertEqual(self.client.get(self.url("booking-my-bookings")).data["count"], 0)
        self.assertEqual(self.client.get(self.url("booking-detail", booking.pk)).status_code, 404)
        self.assertEqual(self.client.post(self.url("booking-cancel", booking.pk)).status_code, 404)
        self.login(self.other_student)
        self.assertEqual(self.client.get(self.url("booking-detail", booking.pk)).status_code, 200)
        self.assertEqual(
            self.client.patch(
                self.url("booking-detail", booking.pk), {"status": "cancelled"}
            ).status_code,
            405,
        )
        self.assertEqual(
            self.client.delete(self.url("booking-detail", booking.pk)).status_code, 405
        )

    def test_unavailable_cancelled_past_and_deleted_session_cannot_be_booked(self) -> None:
        self.login()
        for session in (self.session_for(self.tutor, -2), self.other_session):
            session.is_cancelled = True
            session.save()
            self.assertEqual(
                self.client.post(self.url("session-book", session.pk)).status_code, 400
            )
        self.tutor.is_available = False
        self.tutor.save()
        self.assertEqual(
            self.client.post(self.url("session-book", self.session.pk)).status_code, 400
        )
        self.session.soft_delete()
        self.assertEqual(
            self.client.post(self.url("session-book", self.session.pk)).status_code, 404
        )

    def test_soft_deleted_booking_does_not_take_seat_and_can_be_restored(self) -> None:
        booking = self.booking()
        booking.soft_delete()
        self.login(self.other_student)
        response = self.client.post(self.url("session-book", self.session.pk))
        self.assertEqual(response.status_code, 201, response.data)
        Booking.objects.get(pk=response.data["id"]).soft_delete()
        self.login()
        response = self.client.post(self.url("session-book", self.session.pk))
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["id"], booking.pk)

    def test_review_create_update_delete(self) -> None:
        booking = self.booking(past=True)
        self.login()
        response = self.client.post(
            self.url("review-list"), {"booking": booking.pk, "rating": 5, "comment": "Great"}
        )
        self.assertEqual(response.status_code, 201, response.data)
        review_id = response.data["id"]
        url = self.url("review-detail", review_id)
        self.assertEqual(self.client.patch(url, {"rating": 4}).status_code, 200)
        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertIsNotNone(Review.objects.get(pk=review_id).deleted_at)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_review_rejects_future_cancelled_foreign_and_duplicate_bookings(self) -> None:
        future = self.booking()
        cancelled = self.booking(past=True)
        cancelled.status = Booking.Status.CANCELLED
        cancelled.save()
        foreign = self.booking(past=True, student=self.other_student)
        review = self.review()
        self.login()
        for booking in (future, cancelled, foreign, review.booking):
            with self.subTest(booking=booking.pk):
                clear_rate_limits()  # the 3/m review limit is covered in test_redis.py
                response = self.client.post(
                    self.url("review-list"), {"booking": booking.pk, "rating": 5}
                )
                self.assertEqual(response.status_code, 400, response.data)

    def test_review_rating_range(self) -> None:
        booking = self.booking(past=True)
        self.login()
        for rating in (0, 6):
            self.assertEqual(
                self.client.post(
                    self.url("review-list"), {"booking": booking.pk, "rating": rating}
                ).status_code,
                400,
            )

    def test_review_author_only_and_booking_cannot_be_reassigned(self) -> None:
        review = self.review()
        self.login(self.other_student)
        url = self.url("review-detail", review.pk)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.patch(url, {"rating": 1}).status_code, 403)
        self.assertEqual(self.client.delete(url).status_code, 403)
        self.login()
        other_booking = self.booking(past=True)
        self.assertEqual(self.client.patch(url, {"booking": other_booking.pk}).status_code, 400)

    def test_review_edit_window_and_delete_after_7_days(self) -> None:
        review = self.review(age=8)
        self.login()
        url = self.url("review-detail", review.pk)
        self.assertEqual(self.client.patch(url, {"rating": 5}).status_code, 403)
        self.assertEqual(
            self.client.put(url, {"booking": review.booking_id, "rating": 5}).status_code, 403
        )
        self.assertEqual(self.client.delete(url).status_code, 204)

    def test_review_edit_allowed_before_7_days(self) -> None:
        review = self.review(age=6)
        self.login()
        response = self.client.patch(self.url("review-detail", review.pk), {"rating": 5})
        self.assertEqual(response.status_code, 200, response.data)

    def test_soft_deleted_parent_hides_nested_api_rows_and_stats(self) -> None:
        review = self.review()
        self.login()
        review.booking.soft_delete()
        self.assertEqual(self.client.get(self.url("review-list")).data["count"], 0)
        self.assertEqual(self.client.get(self.url("tutor-reviews", self.tutor.pk)).data["count"], 0)
        self.assertEqual(
            self.client.get(self.url("tutor-stats", self.tutor.pk)).data["review_count"], 0
        )
        self.tutor.soft_delete()
        self.assertEqual(
            self.client.get(self.url("session-detail", self.session.pk)).status_code, 404
        )

    def test_seed_and_sprint0_fields(self) -> None:
        self.assertIsNone(self.session.reminder_sent_at)
        self.assertIsNone(self.booking().review_requested_at)
        call_command("seed_tutoring", stdout=StringIO())
        call_command("seed_tutoring", stdout=StringIO())
        self.assertEqual(TutorProfile.objects.filter(user__email__startswith="demo.").count(), 3)

    def test_permission_messages_translated(self) -> None:
        self.login(self.other_tutor_user)
        for language in ("en", "ru", "kk"):
            with translation.override(language):
                response = self.client.patch(
                    self.url("session-detail", self.session.pk), {"title": "Stolen"}
                )
                self.assertEqual(response.status_code, 403)
                if language != "en":
                    self.assertNotIn("Only the tutor", str(response.data))
