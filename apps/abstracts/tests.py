from django.contrib.auth.models import AnonymousUser
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase
from django.utils import translation
from redis.exceptions import ConnectionError as RedisConnectionError
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.serializers import ModelSerializer
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.abstracts.cache import (
    get_or_set,
    invalidate_prefix,
    make_key,
    make_localized_key,
    params_part,
)
from apps.abstracts.permissions import IsAdminRole, is_admin
from apps.abstracts.viewsets import SoftDeleteModelViewSet
from apps.users.models import Notification, User


def make_user(email: str, **kwargs: object) -> User:
    return User.objects.create_user(
        email=email, password="Campus-Hub-2026!", first_name="A", last_name="B", **kwargs
    )


def redis_available() -> bool:
    try:
        cache.get("ping")
    except RedisConnectionError:
        return False
    return True


class NotificationTestSerializer(ModelSerializer):
    class Meta:
        model = Notification
        fields = ("id", "title")


class NotificationTestViewSet(SoftDeleteModelViewSet):
    """A throwaway ViewSet on a real AbstractBaseModel model."""

    queryset = Notification.objects.all()
    serializer_class = NotificationTestSerializer
    permission_classes = (AllowAny,)
    pagination_class = None


class ActiveQuerySetTests(TestCase):
    def setUp(self) -> None:
        user = make_user("a@kbtu.kz")
        self.kept = Notification.objects.create(user=user, title="kept")
        self.gone = Notification.objects.create(user=user, title="gone")
        self.gone.soft_delete()

    def test_active_and_deleted(self) -> None:
        self.assertQuerySetEqual(Notification.objects.active(), [self.kept])
        self.assertQuerySetEqual(Notification.objects.deleted(), [self.gone])

    def test_default_queryset_still_sees_deleted_rows(self) -> None:
        self.assertEqual(Notification.objects.count(), 2)

    def test_queryset_soft_delete(self) -> None:
        updated = Notification.objects.active().soft_delete()

        self.assertEqual(updated, 1)
        self.assertFalse(Notification.objects.active().exists())


class SoftDeleteModelViewSetTests(TestCase):
    def setUp(self) -> None:
        self.factory = APIRequestFactory()
        user = make_user("a@kbtu.kz")
        self.kept = Notification.objects.create(user=user, title="kept")
        self.gone = Notification.objects.create(user=user, title="gone")
        self.gone.soft_delete()

    def test_list_hides_soft_deleted(self) -> None:
        view = NotificationTestViewSet.as_view({"get": "list"})

        response = view(self.factory.get("/"))

        self.assertEqual([row["title"] for row in response.data], ["kept"])

    def test_retrieve_soft_deleted_is_404(self) -> None:
        view = NotificationTestViewSet.as_view({"get": "retrieve"})

        response = view(self.factory.get("/"), pk=self.gone.pk)

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_destroy_soft_deletes(self) -> None:
        view = NotificationTestViewSet.as_view({"delete": "destroy"})

        response = view(self.factory.delete("/"), pk=self.kept.pk)

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.kept.refresh_from_db()
        self.assertIsNotNone(self.kept.deleted_at)


class IsAdminRoleTests(TestCase):
    def setUp(self) -> None:
        self.factory = APIRequestFactory()

    def check(self, user: User | AnonymousUser) -> bool:
        request = self.factory.get("/")
        force_authenticate(request, user=user)
        request.user = user
        return IsAdminRole().has_permission(request, None)

    def test_admin_role(self) -> None:
        self.assertTrue(self.check(make_user("admin@kbtu.kz", role=User.Role.ADMIN)))

    def test_superuser(self) -> None:
        superuser = User.objects.create_superuser(
            email="root@kbtu.kz", password="Campus-Hub-2026!", first_name="A", last_name="B"
        )
        self.assertTrue(self.check(superuser))

    def test_student_and_anonymous(self) -> None:
        self.assertFalse(self.check(make_user("s@kbtu.kz")))
        self.assertFalse(is_admin(AnonymousUser()))


class CacheKeyTests(SimpleTestCase):
    def test_make_key(self) -> None:
        self.assertEqual(make_key("events", "spots", 12), "events:spots:12")

    def test_localized_key_contains_language(self) -> None:
        with translation.override("kk"):
            self.assertEqual(make_localized_key("events", "list"), "events:list:lang=kk")

    def test_params_part_ignores_order(self) -> None:
        self.assertEqual(
            params_part({"page": 2, "category": "academic"}),
            params_part({"category": "academic", "page": 2}),
        )


class RedisCacheTests(SimpleTestCase):
    """Needs Redis: `docker compose up -d redis`. Skipped when Redis is not running."""

    def setUp(self) -> None:
        if not redis_available():
            self.skipTest("Redis is not running")
        invalidate_prefix("tests:")

    def tearDown(self) -> None:
        invalidate_prefix("tests:")

    def test_get_or_set_calls_producer_once(self) -> None:
        calls = []

        def producer() -> str:
            calls.append(1)
            return "value"

        self.assertEqual(get_or_set("tests:value", producer, 60), "value")
        self.assertEqual(get_or_set("tests:value", producer, 60), "value")
        self.assertEqual(len(calls), 1)

    def test_invalidate_prefix_deletes_only_that_prefix(self) -> None:
        cache.set("tests:list:a", 1, 60)
        cache.set("tests:list:b", 2, 60)
        cache.set("tests:other", 3, 60)

        invalidate_prefix("tests:list")

        self.assertIsNone(cache.get("tests:list:a"))
        self.assertIsNone(cache.get("tests:list:b"))
        self.assertEqual(cache.get("tests:other"), 3)
