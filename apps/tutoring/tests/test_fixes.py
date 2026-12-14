"""Fixes T1-T6 from the final code review (card E0-11)."""



from apps.abstracts.testing import QueryBudgetMixin
from apps.tutoring.models import Booking, Review, TutoringSession
from apps.tutoring.tests.test_api import TutoringFixtures


MEETING_URL = "https://meet.example.com/algebra"


class MeetingUrlTests(TutoringFixtures):  # T1
    def setUp(self) -> None:
        super().setUp()
        TutoringSession.objects.filter(pk=self.session.pk).update(meeting_url=MEETING_URL)

    def meeting_url_for(self, user: object) -> str | None:
        self.login(user)
        return self.client.get(self.url("session-detail", self.session.pk)).data["meeting_url"]

    def test_student_without_booking_does_not_get_the_link(self) -> None:
        self.assertIsNone(self.meeting_url_for(self.student))

    def test_booked_student_tutor_and_admin_get_the_link(self) -> None:
        Booking.objects.create(student=self.student, session=self.session)

        self.assertEqual(self.meeting_url_for(self.student), MEETING_URL)
        self.assertEqual(self.meeting_url_for(self.tutor_user), MEETING_URL)
        self.assertEqual(self.meeting_url_for(self.admin), MEETING_URL)

    def test_cancelled_booking_loses_the_link(self) -> None:
        Booking.objects.create(
            student=self.student, session=self.session, status=Booking.Status.CANCELLED
        )

        self.assertIsNone(self.meeting_url_for(self.student))

    def test_list_hides_the_link_too(self) -> None:
        self.login(self.other_student)
        rows = self.client.get(self.url("session-list")).data["results"]

        self.assertTrue(all(row["meeting_url"] is None for row in rows))


class InternalFlagsTests(TutoringFixtures):  # T2
    def test_task_flags_are_not_in_the_output(self) -> None:
        Booking.objects.create(student=self.student, session=self.session)
        self.login()

        session = self.client.get(self.url("session-detail", self.session.pk)).data
        booking = self.client.get(self.url("booking-list")).data["results"][0]

        self.assertNotIn("reminder_sent_at", session)
        self.assertNotIn("review_requested_at", booking)


class SeatsTests(TutoringFixtures):  # T4
    def test_session_shows_booked_count_and_spots_left(self) -> None:
        self.login()
        before = self.client.get(self.url("session-detail", self.session.pk)).data
        self.assertEqual((before["booked_count"], before["spots_left"]), (0, 1))

        Booking.objects.create(student=self.student, session=self.session)
        after = self.client.get(self.url("session-detail", self.session.pk)).data

        self.assertEqual((after["booked_count"], after["spots_left"]), (1, 0))

    def test_filters_are_on(self) -> None:  # T3: filter_backends = () removed
        self.login()
        rows = self.client.get(self.url("session-list"), {"ordering": "-starts_at"}).data
        starts = [row["starts_at"] for row in rows["results"]]

        self.assertEqual(starts, sorted(starts, reverse=True))


class SessionListQueryTests(QueryBudgetMixin, TutoringFixtures):
    def make_session(self, number: int) -> TutoringSession:
        session = self.session_for(self.tutor, days=3 + number)
        Booking.objects.create(student=self.other_student, session=session)
        return session

    def test_session_list_query_count_is_flat(self) -> None:  # T4: no query per row
        self.login()
        self.assert_constant_queries(self.url("session-list"), self.make_session)


class DirectoryCacheTests(TutoringFixtures):  # T5
    def test_second_directory_call_makes_no_database_query(self) -> None:
        self.login()
        url = self.url("tutor-list")
        first = self.client.get(url)

        with self.assertNumQueries(0):  # the whole page comes from Redis
            second = self.client.get(url)

        self.assertEqual(second.data, first.data)


class TutoringAdminTests(QueryBudgetMixin, TutoringFixtures):  # T6
    def test_review_admin_list_query_count_is_flat(self) -> None:
        root = self.user("root")
        root.is_staff = root.is_superuser = True
        root.save()
        self.client.force_login(root)

        def make_review(number: int) -> Review:
            session = self.session_for(self.tutor, days=-(number + 2))
            booking = Booking.objects.create(student=self.student, session=session)
            return Review.objects.create(booking=booking, rating=5)

        self.assert_constant_queries("/admin/tutoring/review/", make_review)
