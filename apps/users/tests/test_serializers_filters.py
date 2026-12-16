"""Separate read / write serializers and the FilterSets (E2-01)."""

from datetime import timedelta

from django.urls import reverse
from django.utils import timezone, translation
from rest_framework import status
from rest_framework.test import APITestCase

from apps.users.filters import NotificationFilterSet, UserFilterSet
from apps.users.models import Notification, StudentProfile, User
from apps.users.tests.helpers import PASSWORD, make_admin, make_user


USERS_URL = reverse("users_api:user-list")
PROFILES_URL = reverse("users_api:student-profile-list")
NOTIFICATIONS_URL = reverse("users_api:notification-list")


def user_url(user: User) -> str:
    return reverse("users_api:user-detail", args=[user.pk])


class UserSerializerSplitTests(APITestCase):
    def setUp(self) -> None:
        self.admin = make_admin()
        self.student = make_user()
        self.client.force_authenticate(self.admin)

    def payload(self, **overrides: object) -> dict:
        data = {
            "email": "new@kbtu.kz",
            "first_name": "Dana",
            "last_name": "Omarova",
            "role": "tutor",
            "password": PASSWORD,
        }
        data.update(overrides)
        return data

    def test_list_row_is_short_and_detail_has_the_nested_fields(self) -> None:
        row = self.client.get(USERS_URL).data["results"][0]
        detail = self.client.get(user_url(self.student)).data

        extra = {"updated_at", "student_profile", "clubs_count", "registrations_count",
                 "unread_notifications"}
        self.assertEqual(set(detail) - set(row), extra)

    def test_create_and_update_answer_like_the_detail_endpoint(self) -> None:
        created = self.client.post(USERS_URL, self.payload(), format="json")
        url = reverse("users_api:user-detail", args=[created.data["id"]])
        updated = self.client.patch(url, {"first_name": "Dina"}, format="json")

        self.assertEqual(created.status_code, status.HTTP_201_CREATED)
        self.assertEqual(updated.status_code, status.HTTP_200_OK)
        self.assertEqual(updated.data, self.client.get(url).data)
        self.assertEqual(set(created.data), set(updated.data))
        self.assertNotIn("password", created.data)

    def test_read_only_fields_in_the_body_are_ignored(self) -> None:
        response = self.client.post(
            USERS_URL, self.payload(id=999, clubs_count=50, is_superuser=True), format="json"
        )

        user = User.objects.get(email="new@kbtu.kz")
        self.assertNotEqual(user.pk, 999)
        self.assertFalse(user.is_superuser)
        self.assertEqual(response.data["clubs_count"], 0)

    def test_update_without_a_password_keeps_the_old_one(self) -> None:
        self.client.patch(user_url(self.student), {"first_name": "Aru"}, format="json")

        self.student.refresh_from_db()
        self.assertTrue(self.student.check_password(PASSWORD))

    def test_update_can_set_a_new_password_but_not_a_weak_one(self) -> None:
        weak = self.client.patch(user_url(self.student), {"password": "12345"}, format="json")
        strong = self.client.patch(
            user_url(self.student), {"password": "Another-Pass-2026"}, format="json"
        )

        self.assertEqual(weak.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("password", weak.data["errors"])
        self.assertEqual(strong.status_code, status.HTTP_200_OK)
        self.student.refresh_from_db()
        self.assertTrue(self.student.check_password("Another-Pass-2026"))

    def test_email_is_unique_whatever_the_case(self) -> None:
        created = self.client.post(
            USERS_URL, self.payload(email="STUDENT@kbtu.kz"), format="json"
        )
        own = self.client.patch(
            user_url(self.student), {"email": "Student@KBTU.kz"}, format="json"
        )

        self.assertIn("email", created.data["errors"])
        self.assertEqual(own.status_code, status.HTTP_200_OK)
        self.assertEqual(own.data["email"], "student@kbtu.kz")

    def test_patch_me_answers_with_the_detail_shape(self) -> None:
        self.client.force_authenticate(self.student)
        url = reverse("users_api:user-me")

        response = self.client.patch(url, {"first_name": "Aru"}, format="json")

        self.assertEqual(response.data, self.client.get(url).data)
        self.assertEqual(response.data["first_name"], "Aru")


class StudentProfileSerializerSplitTests(APITestCase):
    def setUp(self) -> None:
        self.student = make_user()
        self.profile = StudentProfile.objects.create(
            user=self.student, student_id="24B030001", faculty="SITE", year_of_study=3
        )
        self.client.force_authenticate(self.student)
        self.url = reverse("users_api:student-profile-detail", args=[self.profile.pk])

    def test_user_is_nested_in_list_and_detail(self) -> None:
        expected = {
            "id": self.student.pk, "full_name": "Mio Ioiiio", "email": "student@kbtu.kz"
        }

        self.assertEqual(self.client.get(PROFILES_URL).data["results"][0]["user"], expected)
        self.assertEqual(self.client.get(self.url).data["user"], expected)

    def test_update_answers_with_the_detail_shape(self) -> None:
        response = self.client.patch(self.url, {"year_of_study": 4}, format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data, self.client.get(self.url).data)
        self.assertEqual(response.data["year_of_study"], 4)

    def test_update_keeps_own_student_id_but_not_someone_elses(self) -> None:
        StudentProfile.objects.create(
            user=make_user("other@kbtu.kz"), student_id="24B030002", faculty="BS", year_of_study=1
        )

        own = self.client.patch(self.url, {"student_id": "24B030001"}, format="json")
        taken = self.client.patch(self.url, {"student_id": "24B030002"}, format="json")

        self.assertEqual(own.status_code, status.HTTP_200_OK)
        self.assertIn("student_id", taken.data["errors"])


class UserFilterTests(APITestCase):
    def setUp(self) -> None:
        self.client.force_authenticate(make_admin())
        make_user("ru@kbtu.kz", preferred_language=User.Language.RU)
        make_user("tutor@kbtu.kz", role=User.Role.TUTOR, is_email_verified=False)
        make_user("off@kbtu.kz", is_active=False)
        old = make_user("old@kbtu.kz")
        User.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=30))

    def emails(self, **params: str) -> list[str]:
        response = self.client.get(USERS_URL, params)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        return [row["email"].split("@")[0] for row in response.data["results"]]

    def test_each_filter(self) -> None:
        week_ago = (timezone.localdate() - timedelta(days=7)).isoformat()

        self.assertEqual(self.emails(role="tutor"), ["tutor"])
        self.assertEqual(self.emails(preferred_language="ru"), ["ru"])
        self.assertEqual(self.emails(is_email_verified="false"), ["tutor"])
        self.assertEqual(self.emails(is_active="false"), ["off"])
        self.assertEqual(self.emails(joined_from=week_ago), ["admin", "ru", "tutor", "off"])
        self.assertEqual(self.emails(joined_to=week_ago), ["old"])

    def test_filter_search_and_ordering_together(self) -> None:
        emails = self.emails(role="student", search="kbtu", ordering="-email")

        self.assertEqual(emails, ["ru", "old", "off"])

    def test_a_bad_value_is_a_400(self) -> None:
        for params in ({"role": "boss"}, {"joined_from": "yesterday"}):
            response = self.client.get(USERS_URL, params)

            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, params)
            self.assertIn(next(iter(params)), response.data["errors"])


class StudentProfileFilterTests(APITestCase):
    def test_faculty_and_year(self) -> None:
        for number, (faculty, year) in enumerate((("SITE", 1), ("SITE", 3), ("BS", 3))):
            StudentProfile.objects.create(
                user=make_user(f"s{number}@kbtu.kz"),
                student_id=f"24B00{number}",
                faculty=faculty,
                year_of_study=year,
            )
        self.client.force_authenticate(make_admin())

        response = self.client.get(PROFILES_URL, {"faculty": "SITE", "year_of_study": 3})

        self.assertEqual([row["student_id"] for row in response.data["results"]], ["24B001"])


class NotificationFilterTests(APITestCase):
    def setUp(self) -> None:
        user = make_user()
        Notification.objects.create(user=user, title="Club", kind=Notification.Kind.CLUBS)
        Notification.objects.create(user=user, title="Event", kind=Notification.Kind.EVENTS)
        Notification.objects.get(title="Event").mark_read()
        self.client.force_authenticate(user)

    def titles(self, **params: str) -> list[str]:
        response = self.client.get(NOTIFICATIONS_URL, params)
        return [row["title"] for row in response.data["results"]]

    def test_kind_and_unread(self) -> None:
        self.assertEqual(self.titles(kind="clubs"), ["Club"])
        self.assertEqual(self.titles(unread="true"), ["Club"])
        self.assertEqual(self.titles(unread="false"), ["Event"])
        self.assertEqual(self.titles(unread="true", kind="events"), [])
        self.assertEqual(self.titles(), ["Event", "Club"])


class FilterLabelTranslationTests(APITestCase):
    def test_labels_are_translated(self) -> None:
        filters = (
            UserFilterSet.base_filters["joined_from"],
            UserFilterSet.base_filters["joined_to"],
            NotificationFilterSet.base_filters["unread"],
        )
        for item in filters:
            labels = set()
            for language in ("en", "ru", "kk"):
                with translation.override(language):
                    labels.add(str(item.label))
            self.assertEqual(len(labels), 3, labels)
