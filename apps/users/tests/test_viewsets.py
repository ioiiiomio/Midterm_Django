from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from apps.abstracts.testing import ClearRateLimitsMixin
from apps.users.models import Notification, StudentProfile, User
from apps.users.tests.helpers import PASSWORD, bearer, make_admin, make_user


class UserViewSetAdminTests(APITestCase):
    list_url = reverse("users_api:user-list")

    def setUp(self) -> None:
        self.admin = make_admin()
        self.student = make_user()
        self.client.force_authenticate(self.admin)

    def detail_url(self, user: User) -> str:
        return reverse("users_api:user-detail", args=[user.pk])

    def test_list_hides_soft_deleted_users(self) -> None:
        make_user(email="gone@kbtu.kz").soft_delete()

        response = self.client.get(self.list_url)

        emails = [row["email"] for row in response.data["results"]]
        self.assertEqual(emails, ["admin@kbtu.kz", "student@kbtu.kz"])

    def test_list_filters(self) -> None:
        make_user(email="tutor@kbtu.kz", role=User.Role.TUTOR)

        response = self.client.get(self.list_url, {"role": "tutor"})

        self.assertEqual([row["email"] for row in response.data["results"]], ["tutor@kbtu.kz"])

    def test_create(self) -> None:
        response = self.client.post(
            self.list_url,
            {
                "email": "New.Tutor@kbtu.kz",
                "first_name": "Dana",
                "last_name": "Omarova",
                "role": "tutor",
                "is_email_verified": True,
                "password": PASSWORD,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        user = User.objects.get(email="new.tutor@kbtu.kz")
        self.assertEqual(user.role, User.Role.TUTOR)
        self.assertTrue(user.check_password(PASSWORD))
        self.assertNotIn("password", response.data)

    def test_create_requires_password(self) -> None:
        response = self.client.post(
            self.list_url,
            {"email": "x@kbtu.kz", "first_name": "A", "last_name": "B"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("password", response.data["errors"])

    def test_update_role(self) -> None:
        response = self.client.patch(
            self.detail_url(self.student), {"role": "tutor"}, format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.student.refresh_from_db()
        self.assertEqual(self.student.role, User.Role.TUTOR)

    def test_delete_is_soft_and_deactivates(self) -> None:
        response = self.client.delete(self.detail_url(self.student))

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.student.refresh_from_db()
        self.assertIsNotNone(self.student.deleted_at)
        self.assertFalse(self.student.is_active)
        self.assertEqual(self.client.get(self.detail_url(self.student)).status_code, 404)

    def test_admin_cannot_delete_themselves(self) -> None:
        response = self.client.delete(self.detail_url(self.admin))

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class UserViewSetRegularUserTests(ClearRateLimitsMixin, APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.user = make_user(preferred_language=User.Language.RU)
        self.other = make_user(email="other@kbtu.kz")
        self.client.force_authenticate(self.user)

    def test_list_is_admin_only(self) -> None:
        response = self.client.get(reverse("users_api:user-list"))

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_create_update_delete_are_admin_only(self) -> None:
        own = reverse("users_api:user-detail", args=[self.user.pk])

        self.assertEqual(self.client.post(reverse("users_api:user-list"), {}).status_code, 403)
        self.assertEqual(self.client.patch(own, {"role": "admin"}).status_code, 403)
        self.assertEqual(self.client.delete(own).status_code, 403)

    def test_retrieve_self_but_not_others(self) -> None:
        own = self.client.get(reverse("users_api:user-detail", args=[self.user.pk]))
        other = self.client.get(reverse("users_api:user-detail", args=[self.other.pk]))

        self.assertEqual(own.status_code, status.HTTP_200_OK)
        self.assertEqual(other.status_code, status.HTTP_404_NOT_FOUND)

    def test_me_patch_changes_name_but_not_email_or_role(self) -> None:
        response = self.client.patch(
            reverse("users_api:user-me"),
            {"first_name": "Aruzhan", "email": "hacker@kbtu.kz", "role": "admin"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, "Aruzhan")
        self.assertEqual(self.user.email, "student@kbtu.kz")
        self.assertEqual(self.user.role, User.Role.STUDENT)

    def test_set_language(self) -> None:
        response = self.client.post(
            reverse("users_api:user-set-language"), {"language": "kz"}, format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response["Content-Language"], "kk")
        self.user.refresh_from_db()
        self.assertEqual(self.user.preferred_language, User.Language.KK)

    def test_set_language_rejects_unknown_code(self) -> None:
        response = self.client.post(
            reverse("users_api:user-set-language"), {"language": "de"}, format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_change_password(self) -> None:
        url = reverse("users_api:user-change-password")
        new = "Another-Pass-2026"

        wrong = self.client.post(
            url,
            {"old_password": "nope", "new_password": new, "new_password_confirm": new},
            format="json",
        )
        right = self.client.post(
            url,
            {"old_password": PASSWORD, "new_password": new, "new_password_confirm": new},
            format="json",
        )

        self.assertEqual(wrong.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("old_password", wrong.data["errors"])
        self.assertEqual(right.status_code, status.HTTP_200_OK)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(new))

    def test_deactivate_needs_password_and_closes_the_account(self) -> None:
        url = reverse("users_api:user-deactivate")

        self.assertEqual(self.client.post(url, {"password": "nope"}).status_code, 400)
        response = self.client.post(url, {"password": PASSWORD}, format="json")

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)
        self.assertIsNotNone(self.user.deleted_at)

    def test_deactivated_user_token_stops_working(self) -> None:
        token = bearer(self.user)
        self.user.soft_delete()
        self.client.force_authenticate(None)
        self.client.credentials(HTTP_AUTHORIZATION=token)

        response = self.client.get(reverse("users_api:user-me"))

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)


class StudentProfileViewSetTests(APITestCase):
    list_url = reverse("users_api:student-profile-list")

    def setUp(self) -> None:
        self.student = make_user()
        self.other = make_user(email="other@kbtu.kz")
        self.admin = make_admin()
        self.other_profile = StudentProfile.objects.create(
            user=self.other, student_id="23B000002", faculty="BS", year_of_study=1
        )

    def payload(self, **overrides: object) -> dict:
        data = {"student_id": "23B000001", "faculty": "SITE", "year_of_study": 3}
        data.update(overrides)
        return data

    def test_student_creates_own_profile_even_if_body_names_someone_else(self) -> None:
        self.client.force_authenticate(self.student)

        response = self.client.post(
            self.list_url, self.payload(user=self.other.pk), format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(StudentProfile.objects.get(pk=response.data["id"]).user, self.student)

    def test_student_id_with_other_symbols_is_rejected(self) -> None:
        self.client.force_authenticate(self.student)

        response = self.client.post(
            self.list_url, self.payload(student_id="23-B 000001"), format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("student_id", response.data["errors"])

    def test_student_sees_only_own_profile(self) -> None:
        StudentProfile.objects.create(user=self.student, **self.payload())
        self.client.force_authenticate(self.student)

        response = self.client.get(self.list_url)
        other = self.client.get(
            reverse("users_api:student-profile-detail", args=[self.other_profile.pk])
        )

        self.assertEqual([row["student_id"] for row in response.data["results"]], ["23B000001"])
        self.assertEqual(other.status_code, status.HTTP_404_NOT_FOUND)

    def test_tutor_cannot_create_a_profile(self) -> None:
        self.client.force_authenticate(make_user(email="t@kbtu.kz", role=User.Role.TUTOR))

        self.assertEqual(self.client.post(self.list_url, self.payload()).status_code, 403)

    def test_admin_creates_for_a_student_and_sees_all(self) -> None:
        self.client.force_authenticate(self.admin)

        created = self.client.post(
            self.list_url, self.payload(user=self.student.pk), format="json"
        )
        listed = self.client.get(self.list_url)

        self.assertEqual(created.status_code, status.HTTP_201_CREATED)
        self.assertEqual(listed.data["count"], 2)

    def test_admin_must_choose_a_student(self) -> None:
        self.client.force_authenticate(self.admin)

        missing = self.client.post(self.list_url, self.payload(), format="json")
        tutor = make_user(email="t@kbtu.kz", role=User.Role.TUTOR)
        not_student = self.client.post(self.list_url, self.payload(user=tutor.pk), format="json")

        self.assertIn("user", missing.data["errors"])
        self.assertIn("user", not_student.data["errors"])

    def test_one_profile_per_student(self) -> None:
        self.client.force_authenticate(self.other)

        response = self.client.post(self.list_url, self.payload(), format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_student_id_is_unique(self) -> None:
        self.client.force_authenticate(self.student)

        response = self.client.post(
            self.list_url, self.payload(student_id="23B000002"), format="json"
        )

        self.assertIn("student_id", response.data["errors"])

    def test_year_of_study_range(self) -> None:
        self.client.force_authenticate(self.student)

        response = self.client.post(self.list_url, self.payload(year_of_study=5), format="json")

        self.assertIn("year_of_study", response.data["errors"])

    def test_delete_then_create_again_with_the_same_student_id(self) -> None:
        self.client.force_authenticate(self.other)
        detail = reverse("users_api:student-profile-detail", args=[self.other_profile.pk])

        self.assertEqual(self.client.delete(detail).status_code, 204)
        response = self.client.post(
            self.list_url, self.payload(student_id="23B000002"), format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["id"], self.other_profile.pk)

    def test_user_cannot_be_moved_on_update(self) -> None:
        self.client.force_authenticate(self.admin)
        detail = reverse("users_api:student-profile-detail", args=[self.other_profile.pk])

        self.client.patch(detail, {"user": self.student.pk, "faculty": "ISE"}, format="json")

        self.other_profile.refresh_from_db()
        self.assertEqual(self.other_profile.user, self.other)
        self.assertEqual(self.other_profile.faculty, "ISE")


class NotificationViewSetTests(APITestCase):
    list_url = reverse("users_api:notification-list")

    def setUp(self) -> None:
        self.user = make_user()
        self.unread = Notification.objects.create(user=self.user, title="Unread")
        self.read = Notification.objects.create(user=self.user, title="Read")
        self.read.mark_read()
        self.foreign = Notification.objects.create(
            user=make_user(email="other@kbtu.kz"), title="Not yours"
        )
        self.client.force_authenticate(self.user)

    def detail(self, notification: Notification, name: str = "detail") -> str:
        return reverse(f"users_api:notification-{name}", args=[notification.pk])

    def test_list_only_own(self) -> None:
        response = self.client.get(self.list_url)

        self.assertEqual(response.data["count"], 2)

    def test_unread_filter(self) -> None:
        response = self.client.get(self.list_url, {"unread": "true"})

        self.assertEqual([row["title"] for row in response.data["results"]], ["Unread"])

    def test_mark_read(self) -> None:
        response = self.client.post(self.detail(self.unread, "mark-read"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data["is_read"])

    def test_mark_all_read_and_unread_count(self) -> None:
        count_url = reverse("users_api:notification-unread-count")
        self.assertEqual(self.client.get(count_url).data, {"unread": 1})

        response = self.client.post(reverse("users_api:notification-mark-all-read"))

        self.assertEqual(response.data, {"marked": 1})
        self.assertEqual(self.client.get(count_url).data, {"unread": 0})
        self.foreign.refresh_from_db()
        self.assertIsNone(self.foreign.read_at)

    def test_destroy_is_soft(self) -> None:
        self.assertEqual(self.client.delete(self.detail(self.read)).status_code, 204)

        self.read.refresh_from_db()
        self.assertIsNotNone(self.read.deleted_at)
        self.assertEqual(self.client.get(self.list_url).data["count"], 1)

    def test_other_users_notification_is_not_found(self) -> None:
        for response in (
            self.client.get(self.detail(self.foreign)),
            self.client.post(self.detail(self.foreign, "mark-read")),
            self.client.delete(self.detail(self.foreign)),
        ):
            self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_admin_does_not_see_other_peoples_notifications(self) -> None:
        self.client.force_authenticate(make_admin())

        self.assertEqual(self.client.get(self.list_url).data["count"], 0)
        self.assertEqual(self.client.get(self.detail(self.foreign)).status_code, 404)

    def test_login_required(self) -> None:
        self.client.force_authenticate(None)

        self.assertEqual(self.client.get(self.list_url).status_code, 401)
