"""Task 5.4: Redis cache and rate limits of the tutoring API (needs a running Redis)."""

from datetime import timedelta
from unittest import mock

from django.core.cache import cache
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from redis.exceptions import ConnectionError as RedisConnectionError
from rest_framework.test import APITestCase

from apps.abstracts.testing import RedisTestMixin, clear_rate_limits
from apps.tutoring.cache import (
    RATING_TTL,
    TUTORS_TTL,
    invalidate_all,
    invalidate_rating,
    invalidate_tutors,
)
from apps.tutoring.models import Booking, Review, Subject, TutoringSession, TutorProfile
from apps.users.models import User


# 10 s before the end of a one-minute rate-limit window, so Retry-After is exactly 10.
FROZEN_NOW = 1_000_010.0


class TutoringCacheFixtures:
    """Small data set shared by the Redis tests (kept apart from test_api.py's fixtures)."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.student = cls.user("student")
        cls.other_student = cls.user("other-student")
        cls.tutor_user = cls.user("tutor", User.Role.TUTOR)
        cls.other_tutor_user = cls.user("other-tutor", User.Role.TUTOR)
        cls.subject = Subject.objects.create(name="Math")
        cls.other_subject = Subject.objects.create(name="Physics")
        cls.tutor = cls.profile(cls.tutor_user, cls.subject)
        cls.other_tutor = cls.profile(cls.other_tutor_user, cls.other_subject)
        cls.session = cls.session_for(cls.tutor)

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

    @staticmethod
    def profile(user: User, subject: Subject) -> TutorProfile:
        profile = TutorProfile.objects.create(user=user, headline="Mentor", hourly_rate=25)
        profile.subjects.add(subject)
        return profile

    @classmethod
    def session_for(cls, tutor: TutorProfile, days: int = 2) -> TutoringSession:
        start = timezone.now() + timedelta(days=days)
        return TutoringSession.objects.create(
            tutor=tutor,
            subject=tutor.subjects.first(),
            title="Algebra",
            starts_at=start,
            ends_at=start + timedelta(hours=1),
            capacity=1,
        )

    @staticmethod
    def url(name: str, pk: int | None = None) -> str:
        return reverse(f"tutoring_api:{name}", kwargs={"pk": pk} if pk else None)

    def login(self, user: User) -> None:
        self.client.force_authenticate(user=user)

    def directory_keys(self) -> list[str]:
        return sorted(cache.keys("tutoring:tutors:*"))


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class TutorDirectoryCacheTests(TutoringCacheFixtures, RedisTestMixin, APITestCase):
    def setUp(self) -> None:
        super().setUp()
        invalidate_all()
        self.login(self.student)

    def directory(self, **params: object) -> dict:
        response = self.client.get(self.url("tutor-list"), params)
        self.assertEqual(response.status_code, 200, response.data)
        return response.json()

    def test_second_identical_request_makes_no_db_query(self) -> None:
        first = self.directory(subject=self.subject.pk)
        with self.assertNumQueries(0):
            second = self.directory(subject=self.subject.pk)
        self.assertEqual(first, second)
        self.assertEqual(first["count"], 1)

    def test_every_filter_set_has_its_own_entry(self) -> None:
        self.assertEqual(self.directory(subject=self.subject.pk)["count"], 1)
        self.assertEqual(self.directory(subject=self.other_subject.pk)["count"], 1)
        self.assertEqual(self.directory()["count"], 2)
        self.assertEqual(self.directory(q="nobody")["count"], 0)
        self.assertEqual(len(self.directory_keys()), 4)

    def test_parameter_order_and_unknown_parameters_share_one_entry(self) -> None:
        self.directory(q="Mentor", subject=self.subject.pk)
        with self.assertNumQueries(0):
            self.client.get(
                self.url("tutor-list") + f"?subject={self.subject.pk}&q=Mentor&utm=1&x=2"
            )
        self.assertEqual(len(self.directory_keys()), 1)

    def test_key_follows_the_convention_and_expires(self) -> None:
        self.directory()
        (key,) = self.directory_keys()
        self.assertTrue(key.startswith("tutoring:tutors:"))
        self.assertTrue(0 < cache.ttl(key) <= TUTORS_TTL)
        self.assertEqual(TUTORS_TTL, 5 * 60)

    def test_profile_change_clears_the_directory_at_once(self) -> None:
        self.assertEqual(self.directory()["count"], 2)
        self.login(self.tutor_user)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.patch(
                self.url("tutor-me"), {"headline": "Renamed", "is_available": False}
            )
        self.assertEqual(response.status_code, 200, response.data)
        self.login(self.student)
        listed = self.directory()
        self.assertEqual(listed["count"], 1)
        self.assertEqual(listed["results"][0]["id"], self.other_tutor.pk)

    def test_subject_change_clears_the_directory(self) -> None:
        self.assertEqual(self.directory(subject=self.other_subject.pk)["count"], 1)
        self.login(self.tutor_user)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.patch(
                self.url("tutor-me"), {"subjects": [self.subject.pk, self.other_subject.pk]}
            )
        self.assertEqual(response.status_code, 200, response.data)
        self.login(self.student)
        self.assertEqual(self.directory(subject=self.other_subject.pk)["count"], 2)

    def test_tutor_name_change_and_deactivation_clear_the_directory(self) -> None:
        self.directory()
        with self.captureOnCommitCallbacks(execute=True):
            self.tutor_user.first_name = "Renamed"
            self.tutor_user.save()
        names = {row["tutor_name"] for row in self.directory()["results"]}
        self.assertIn("Renamed Test", names)
        with self.captureOnCommitCallbacks(execute=True):
            self.tutor_user.soft_delete()
        self.assertEqual(self.directory()["count"], 1)

    def test_login_timestamp_does_not_empty_the_cache(self) -> None:
        self.directory()
        with self.captureOnCommitCallbacks(execute=True):
            self.tutor_user.save(update_fields=["last_login"])
        self.assertEqual(len(self.directory_keys()), 1)

    def test_deleting_a_subject_clears_the_directory(self) -> None:
        self.assertEqual(self.directory(subject=self.other_subject.pk)["count"], 1)
        with self.captureOnCommitCallbacks(execute=True):
            self.other_subject.soft_delete()
        self.assertEqual(self.directory(subject=self.other_subject.pk)["count"], 0)

    def test_cache_does_not_bypass_permissions(self) -> None:
        self.directory()
        self.client.force_authenticate(user=None)
        self.assertEqual(self.client.get(self.url("tutor-list")).status_code, 401)


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class TutorRatingCacheTests(TutoringCacheFixtures, RedisTestMixin, APITestCase):
    def setUp(self) -> None:
        super().setUp()
        invalidate_all()
        self.past_booking = Booking.objects.create(
            student=self.student, session=self.session_for(self.tutor, days=-2)
        )
        self.stats_url = self.url("tutor-stats", self.tutor.pk)
        self.login(self.student)

    def stats(self) -> dict:
        response = self.client.get(self.stats_url)
        self.assertEqual(response.status_code, 200, response.data)
        return response.json()

    def post_review(self, rating: int = 4) -> int:
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                self.url("review-list"), {"booking": self.past_booking.pk, "rating": rating}
            )
        self.assertEqual(response.status_code, 201, response.data)
        return response.json()["id"]

    def average_queries(self) -> int:
        with CaptureQueriesContext(connection) as queries:
            self.stats()
        return sum("AVG(" in query["sql"] for query in queries.captured_queries)

    def test_rating_is_computed_once_and_then_read_from_redis(self) -> None:
        self.assertEqual(self.average_queries(), 1)
        self.assertEqual(self.average_queries(), 0)
        self.assertTrue(0 < cache.ttl(f"tutoring:rating:{self.tutor.pk}") <= RATING_TTL)
        self.assertEqual(RATING_TTL, 5 * 60)

    def test_live_sessions_count_is_not_frozen_in_the_cache(self) -> None:
        self.assertEqual(self.stats()["sessions_taught"], 1)
        self.session_for(self.tutor, days=-5)
        self.assertEqual(self.stats()["sessions_taught"], 2)

    def test_new_review_updates_the_rating_at_once(self) -> None:
        self.assertEqual(self.stats()["review_count"], 0)
        self.post_review(4)
        data = self.stats()
        self.assertEqual((data["average_rating"], data["review_count"]), (4.0, 1))

    def test_edited_and_deleted_reviews_update_the_rating_at_once(self) -> None:
        review_id = self.post_review(4)
        self.assertEqual(self.stats()["average_rating"], 4.0)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.patch(self.url("review-detail", review_id), {"rating": 2})
        self.assertEqual(self.stats()["average_rating"], 2.0)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.delete(self.url("review-detail", review_id))
        self.assertEqual(response.status_code, 204)
        data = self.stats()
        self.assertEqual((data["average_rating"], data["review_count"]), (None, 0))

    def test_other_tutors_rating_stays_cached(self) -> None:
        self.stats()
        other = self.url("tutor-stats", self.other_tutor.pk)
        self.client.get(other)
        self.post_review(5)
        self.assertEqual(
            cache.keys("tutoring:rating:*"), [f"tutoring:rating:{self.other_tutor.pk}"]
        )

    def test_soft_deleting_or_restoring_a_booking_updates_the_rating(self) -> None:
        Review.objects.create(booking=self.past_booking, rating=5)
        self.assertEqual(self.stats()["review_count"], 1)
        with self.captureOnCommitCallbacks(execute=True):
            self.past_booking.soft_delete()
        self.assertEqual(self.stats()["review_count"], 0)
        with self.captureOnCommitCallbacks(execute=True):
            self.past_booking.deleted_at = None
            self.past_booking.save()
        self.assertEqual(self.stats()["review_count"], 1)

    def test_deleting_the_session_updates_the_rating(self) -> None:
        Review.objects.create(booking=self.past_booking, rating=5)
        self.assertEqual(self.stats()["review_count"], 1)
        self.login(self.tutor_user)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.delete(self.url("session-detail", self.past_booking.session_id))
        self.assertEqual(response.status_code, 204, response.data)
        self.login(self.student)
        self.assertEqual(self.stats()["review_count"], 0)

    def test_deleting_the_subject_updates_the_rating(self) -> None:
        Review.objects.create(booking=self.past_booking, rating=5)
        self.assertEqual(self.stats()["review_count"], 1)
        with self.captureOnCommitCallbacks(execute=True):
            self.subject.soft_delete()
        self.assertEqual(self.stats()["review_count"], 0)

    def test_deactivated_student_reviews_leave_the_rating(self) -> None:
        Review.objects.create(booking=self.past_booking, rating=5)
        self.assertEqual(self.stats()["review_count"], 1)
        with self.captureOnCommitCallbacks(execute=True):
            self.student.soft_delete()
        self.login(self.other_student)
        self.assertEqual(self.stats()["review_count"], 0)


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class TutoringRateLimitTests(TutoringCacheFixtures, RedisTestMixin, APITestCase):
    """Rate-limit table for tutoring: book / cancel booking 5/m, review create 3/m, per user."""

    def setUp(self) -> None:
        super().setUp()
        invalidate_all()
        patcher = mock.patch("apps.abstracts.ratelimit._now", return_value=FROZEN_NOW)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.login(self.student)

    def hammer(self, name: str, pk: int | None, times: int, **data: object) -> list[int]:
        responses = [self.client.post(self.url(name, pk), data) for _ in range(times)]
        self.last = responses[-1]
        return [response.status_code for response in responses]

    def assert_limited_after(self, limit: int, name: str, pk: int | None, **data: object) -> None:
        statuses = self.hammer(name, pk, limit + 1, **data)
        self.assertNotIn(429, statuses[:limit], statuses)
        self.assertEqual(statuses[limit], 429, statuses)
        self.assertEqual(self.last["Retry-After"], "10")

    def test_book_is_limited_to_5_per_minute(self) -> None:
        self.assert_limited_after(5, "session-book", self.session.pk)

    def test_booking_create_shares_the_limit_of_book(self) -> None:
        self.assert_limited_after(5, "booking-list", None, session=self.session.pk)

    def test_booking_cancel_is_limited_to_5_per_minute(self) -> None:
        booking = Booking.objects.create(student=self.student, session=self.session)
        self.assert_limited_after(5, "booking-cancel", booking.pk)

    def test_review_create_is_limited_to_3_per_minute(self) -> None:
        booking = Booking.objects.create(
            student=self.student, session=self.session_for(self.tutor, days=-2)
        )
        self.assert_limited_after(3, "review-list", None, booking=booking.pk, rating=5)

    def test_limits_are_counted_per_user_and_per_action(self) -> None:
        self.hammer("session-book", self.session.pk, 6)
        # Same user, another endpoint: its own counter.
        booking = Booking.objects.create(
            student=self.student, session=self.session_for(self.tutor, 9)
        )
        self.assertNotEqual(self.hammer("booking-cancel", booking.pk, 1), [429])
        # Another user, same endpoint: its own counter.
        self.login(self.other_student)
        self.assertNotEqual(self.hammer("session-book", self.session.pk, 1), [429])

    def test_the_window_resets(self) -> None:
        self.assert_limited_after(5, "session-book", self.session.pk)
        with mock.patch("apps.abstracts.ratelimit._now", return_value=FROZEN_NOW + 60):
            self.assertNotEqual(self.hammer("session-book", self.session.pk, 1), [429])

    def test_anonymous_gets_401_not_a_rate_limit_error(self) -> None:
        self.client.force_authenticate(user=None)
        self.assertEqual(self.hammer("session-book", self.session.pk, 1), [401])
        clear_rate_limits()


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class RedisOutageTests(TutoringCacheFixtures, APITestCase):
    """Redis is a cache: the API keeps working from the database when it is down."""

    def setUp(self) -> None:
        super().setUp()
        self.login(self.student)

    def test_directory_works_without_redis(self) -> None:
        with mock.patch("apps.tutoring.cache.get_or_set", side_effect=RedisConnectionError):
            response = self.client.get(self.url("tutor-list"))
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.json()["count"], 2)

    def test_stats_work_without_redis(self) -> None:
        with mock.patch("apps.tutoring.cache.get_or_set", side_effect=RedisConnectionError):
            response = self.client.get(self.url("tutor-stats", self.tutor.pk))
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.json()["review_count"], 0)

    def test_invalidation_does_not_raise_without_redis(self) -> None:
        for target in ("invalidate_prefix", "invalidate"):
            with mock.patch(f"apps.tutoring.cache.{target}", side_effect=RedisConnectionError):
                invalidate_tutors()
                invalidate_rating()
                invalidate_rating(self.tutor.pk)
