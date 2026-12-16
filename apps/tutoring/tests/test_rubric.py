from datetime import timedelta

from django.db import IntegrityError, transaction
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone, translation

from apps.abstracts.testing import QueryBudgetMixin
from apps.tutoring.models import Booking, Review, Subject, TutoringSession, TutorProfile
from apps.tutoring.tests.test_api import TutoringFixtures
from apps.users.models import User


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class TutoringRubricTests(TutoringFixtures):
    def test_tutor_filters_and_nested_profile_representation(self) -> None:
        Review.objects.create(booking=self.booking(past=True), rating=5, comment="Excellent")
        self.tutor.is_available = False
        self.tutor.save()
        self.login()

        response = self.client.get(
            reverse("tutoring_api:tutor-list"),
            {
                "subject": self.subject.pk,
                "q": "mentor",
                "is_available": "false",
                "min_rating": "5",
            },
        )

        self.assertEqual(response.data["count"], 1)
        tutor = response.data["results"][0]
        self.assertEqual(tutor["id"], self.tutor.pk)
        self.assertEqual(tutor["subjects"], [{"id": self.subject.pk, "name": self.subject.name}])
        self.assertEqual(tutor["average_rating"], 5.0)
        self.assertEqual(tutor["reviews_count"], 1)
        self.tutor.is_available = True
        self.tutor.save()
        detail = self.client.get(
            reverse("tutoring_api:tutor-detail", kwargs={"pk": self.tutor.pk})
        ).data
        self.assertEqual(detail["sessions_taught"], 1)

    def test_default_tutor_filter_hides_unavailable_profiles(self) -> None:
        self.tutor.is_available = False
        self.tutor.save()
        self.login()

        visible_ids = {
            row["id"]
            for row in self.client.get(reverse("tutoring_api:tutor-list")).data["results"]
        }
        hidden_ids = {
            row["id"]
            for row in self.client.get(
                reverse("tutoring_api:tutor-list"),
                {"is_available": "false"},
            ).data["results"]
        }

        self.assertNotIn(self.tutor.pk, visible_ids)
        self.assertIn(self.tutor.pk, hidden_ids)

    def test_session_filters_and_nested_session_representation(self) -> None:
        full_session = self.session_for(self.tutor, days=3)
        Booking.objects.create(student=self.student, session=full_session)
        self.login()
        url = reverse("tutoring_api:session-list")

        open_sessions = self.client.get(
            url,
            {"has_spots": "true", "subject": self.subject.pk},
        ).data["results"]
        full_sessions = self.client.get(url, {"has_spots": "false"}).data["results"]
        detail = self.client.get(
            reverse("tutoring_api:session-detail", kwargs={"pk": self.session.pk})
        ).data

        self.assertIn(self.session.pk, {row["id"] for row in open_sessions})
        self.assertIn(full_session.pk, {row["id"] for row in full_sessions})
        self.assertEqual(open_sessions[0]["tutor"]["id"], self.tutor.pk)
        self.assertEqual(open_sessions[0]["subject"]["id"], self.subject.pk)
        self.assertEqual(detail["tutor"], self.tutor.pk)
        self.assertEqual(detail["subject"], self.subject.pk)

    def test_booking_list_nests_session_and_tutor(self) -> None:
        booking = self.booking()
        self.login()

        response = self.client.get(reverse("tutoring_api:booking-list"))
        row = next(item for item in response.data["results"] if item["id"] == booking.pk)

        self.assertEqual(row["student"], self.student.pk)
        self.assertEqual(row["session"]["id"], self.session.pk)
        self.assertEqual(row["session"]["tutor"]["id"], self.tutor.pk)
        self.assertEqual(row["session"]["subject"]["id"], self.subject.pk)

    def test_booking_and_review_filtersets(self) -> None:
        self.booking()
        Booking.objects.create(
            student=self.student,
            session=self.other_session,
            status=Booking.Status.CANCELLED,
        )
        five_star = self.review()
        five_star.rating = 5
        five_star.save()
        three_star = self.review(age=1)
        three_star.rating = 3
        three_star.save()
        self.login()

        cancelled_bookings = self.client.get(
            reverse("tutoring_api:booking-list"),
            {"status": Booking.Status.CANCELLED},
        )
        high_rated_reviews = self.client.get(
            reverse("tutoring_api:review-list"),
            {"tutor": self.tutor.pk, "rating": 5},
        )

        self.assertEqual(cancelled_bookings.data["count"], 1)
        self.assertEqual(high_rated_reviews.data["count"], 1)
        self.assertEqual(high_rated_reviews.data["results"][0]["id"], five_star.pk)

    def test_review_create_and_update_have_separate_input_contracts(self) -> None:
        booking = self.booking(past=True)
        self.login()

        created = self.client.post(
            reverse("tutoring_api:review-list"),
            {"booking": booking.pk, "rating": 5, "comment": "Great"},
        )
        self.assertEqual(created.status_code, 201, created.data)
        self.assertNotIn("booking", created.data)
        self.assertIn("booking_id", created.data)

        updated = self.client.patch(
            reverse("tutoring_api:review-detail", kwargs={"pk": created.data["id"]}),
            {"rating": 4},
        )
        self.assertEqual(updated.status_code, 200, updated.data)
        self.assertEqual(updated.data["rating"], 4)


class TutoringQueryBudgetTests(QueryBudgetMixin, TutoringFixtures):
    def make_tutor(self, number: int) -> object:
        user = self.user(f"query-tutor-{number}", User.Role.TUTOR)
        return self.profile(user)

    def make_session(self, number: int) -> object:
        return self.session_for(self.tutor, days=10 + number)

    def make_booking(self, number: int) -> Booking:
        session = self.session_for(self.tutor, days=40 + number)
        return Booking.objects.create(student=self.student, session=session)

    def make_review(self, number: int) -> Review:
        session = self.session_for(self.tutor, days=-40 - number)
        booking = Booking.objects.create(student=self.student, session=session)
        return Review.objects.create(booking=booking, rating=4)

    def make_session_student(self, number: int) -> Booking:
        student = self.user(f"query-session-student-{number}")
        return Booking.objects.create(student=student, session=self.session)

    def test_list_endpoints_have_flat_query_counts(self) -> None:
        endpoints = (
            (reverse("tutoring_api:tutor-list"), self.make_tutor),
            (reverse("tutoring_api:session-list"), self.make_session),
            (reverse("tutoring_api:session-my-schedule"), self.make_session),
            (reverse("tutoring_api:booking-list"), self.make_booking),
            (reverse("tutoring_api:booking-my-bookings"), self.make_booking),
            (reverse("tutoring_api:review-list"), self.make_review),
            (self.url("tutor-reviews", self.tutor.pk), self.make_review),
            (self.url("tutor-available-sessions", self.tutor.pk), self.make_session),
            (self.url("session-students", self.session.pk), self.make_session_student),
        )
        for url, make_row in endpoints:
            with self.subTest(url=url):
                if "my_schedule" in url or "students" in url:
                    self.login(self.tutor_user)
                else:
                    self.login()
                self.assert_constant_queries(url, make_row, extra_rows=19)

    def test_detail_endpoints_have_flat_query_counts_with_related_rows(self) -> None:
        self.login()
        target_booking = self.booking(past=True)
        target_review = Review.objects.create(booking=target_booking, rating=5)
        endpoints = (
            (
                reverse("tutoring_api:tutor-detail", kwargs={"pk": self.tutor.pk}),
                lambda number: self.make_review(number),
            ),
            (
                reverse("tutoring_api:session-detail", kwargs={"pk": self.session.pk}),
                lambda number: Booking.objects.create(
                    student=self.user(f"detail-student-{number}"),
                    session=self.session,
                ),
            ),
            (
                reverse("tutoring_api:booking-detail", kwargs={"pk": target_booking.pk}),
                self.make_booking,
            ),
            (
                reverse("tutoring_api:review-detail", kwargs={"pk": target_review.pk}),
                self.make_review,
            ),
        )
        for url, make_row in endpoints:
            with self.subTest(url=url):
                with_one = self.count_queries(url)
                for number in range(20):
                    make_row(number)
                with_many = self.count_queries(url)
                self.assertEqual(with_many, with_one, f"{url}: {with_one} != {with_many}")


class TutoringModelMetadataTests(TutoringFixtures):
    def test_domain_fields_have_help_text_and_database_indexes(self) -> None:
        models = (Subject, TutorProfile, TutoringSession, Booking, Review)
        inherited_fields = {"id", "created_at", "updated_at", "deleted_at"}
        for model in models:
            for field in (*model._meta.local_fields, *model._meta.local_many_to_many):
                if field.name not in inherited_fields:
                    with self.subTest(model=model.__name__, field=field.name):
                        self.assertTrue(str(field.help_text).strip())

        self.assertIn(
            "tut_prof_avail_del_idx",
            {index.name for index in TutorProfile._meta.indexes},
        )
        self.assertIn(
            "tut_sess_tutor_start_idx",
            {index.name for index in TutoringSession._meta.indexes},
        )
        self.assertIn(
            "tut_book_session_status_idx",
            {index.name for index in Booking._meta.indexes},
        )
        self.assertIn(
            "tut_review_rating_date_idx",
            {index.name for index in Review._meta.indexes},
        )

    def test_field_help_text_is_translated_to_russian_and_kazakh(self) -> None:
        help_text = Subject._meta.get_field("name").help_text
        expected = {
            "ru": "Уникальное отображаемое название предмета.",
            "kk": "Пәннің бірегей көрсетілетін атауы.",
        }
        for language, translated in expected.items():
            with self.subTest(language=language), translation.override(language):
                self.assertEqual(str(help_text), translated)

    def test_database_constraints_reject_invalid_tutoring_rows(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            Subject.objects.create(name="")

        with self.assertRaises(IntegrityError), transaction.atomic():
            TutorProfile.objects.create(
                user=self.other_tutor_user,
                headline="",
                hourly_rate=10,
            )

        with self.assertRaises(IntegrityError), transaction.atomic():
            TutoringSession.objects.create(
                tutor=self.tutor,
                subject=self.subject,
                title="",
                starts_at=timezone.now() + timedelta(days=10),
                ends_at=timezone.now() + timedelta(days=10, hours=1),
            )

        with self.assertRaises(IntegrityError), transaction.atomic():
            Booking.objects.create(student=self.student, session=self.session, status="invalid")

        completed_booking = self.booking(past=True)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Review.objects.create(booking=completed_booking, rating=6)
