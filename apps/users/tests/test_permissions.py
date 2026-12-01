"""Each permission class on its own: owner allowed, other user denied, admin allowed."""

from django.contrib.auth.models import AnonymousUser
from django.test import TestCase
from rest_framework.test import APIRequestFactory

from apps.users.models import Notification, StudentProfile, User
from apps.users.permissions import IsNotificationOwner, IsProfileOwnerOrAdmin, IsSelfOrAdmin
from apps.users.tests.helpers import make_admin, make_user


class FakeView:
    def __init__(self, action: str = "retrieve") -> None:
        self.action = action


class PermissionTestCase(TestCase):
    def setUp(self) -> None:
        self.factory = APIRequestFactory()
        self.owner = make_user()
        self.other = make_user(email="other@kbtu.kz")
        self.admin = make_admin()

    def request(self, user: User | AnonymousUser, method: str = "get") -> object:
        request = getattr(self.factory, method)("/")
        request.user = user
        return request


class IsSelfOrAdminTests(PermissionTestCase):
    permission = IsSelfOrAdmin()

    def allowed(self, user: User | AnonymousUser) -> bool:
        request = self.request(user, "patch")
        return self.permission.has_permission(
            request, FakeView()
        ) and self.permission.has_object_permission(request, FakeView(), self.owner)

    def test_owner_allowed(self) -> None:
        self.assertTrue(self.allowed(self.owner))

    def test_other_user_denied(self) -> None:
        self.assertFalse(self.allowed(self.other))

    def test_admin_allowed(self) -> None:
        self.assertTrue(self.allowed(self.admin))

    def test_anonymous_denied(self) -> None:
        self.assertFalse(self.permission.has_permission(self.request(AnonymousUser()), None))


class IsProfileOwnerOrAdminTests(PermissionTestCase):
    permission = IsProfileOwnerOrAdmin()

    def setUp(self) -> None:
        super().setUp()
        self.profile = StudentProfile.objects.create(
            user=self.owner, student_id="23B000001", faculty="SITE", year_of_study=2
        )

    def allowed(self, user: User | AnonymousUser) -> bool:
        request = self.request(user, "patch")
        view = FakeView("partial_update")
        return self.permission.has_permission(
            request, view
        ) and self.permission.has_object_permission(request, view, self.profile)

    def test_owner_allowed(self) -> None:
        self.assertTrue(self.allowed(self.owner))

    def test_other_user_denied(self) -> None:
        self.assertFalse(self.allowed(self.other))

    def test_admin_allowed(self) -> None:
        self.assertTrue(self.allowed(self.admin))

    def test_create_only_for_students_and_admins(self) -> None:
        tutor = make_user(email="t@kbtu.kz", role=User.Role.TUTOR)
        create = FakeView("create")

        self.assertTrue(self.permission.has_permission(self.request(self.owner), create))
        self.assertTrue(self.permission.has_permission(self.request(self.admin), create))
        self.assertFalse(self.permission.has_permission(self.request(tutor), create))
        self.assertFalse(self.permission.has_permission(self.request(AnonymousUser()), create))


class IsNotificationOwnerTests(PermissionTestCase):
    permission = IsNotificationOwner()

    def setUp(self) -> None:
        super().setUp()
        self.notification = Notification.objects.create(user=self.owner, title="Hi")

    def allowed(self, user: User | AnonymousUser) -> bool:
        request = self.request(user)
        return self.permission.has_permission(
            request, FakeView()
        ) and self.permission.has_object_permission(request, FakeView(), self.notification)

    def test_owner_allowed(self) -> None:
        self.assertTrue(self.allowed(self.owner))

    def test_other_user_denied(self) -> None:
        self.assertFalse(self.allowed(self.other))

    def test_admin_denied_too(self) -> None:
        """Notifications are private, unlike the other two classes."""
        self.assertFalse(self.allowed(self.admin))

    def test_anonymous_denied(self) -> None:
        self.assertFalse(self.permission.has_permission(self.request(AnonymousUser()), None))
