from typing import Any
from unittest import mock

from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import translation
from redis.exceptions import ConnectionError as RedisConnectionError
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory, force_authenticate
from rest_framework.viewsets import GenericViewSet

from apps.abstracts.ratelimit import get_client_ip, parse_rate, rate_limit
from apps.abstracts.testing import RedisTestMixin
from apps.users.models import User


MINUTE_START = 1_800_000_000.0


class LimitedViewSet(GenericViewSet):
    permission_classes = (AllowAny,)

    @rate_limit("ip", "3/m")
    def list(self, request: Request) -> Response:
        return Response({"ok": True})

    @action(detail=False, methods=["get"])
    @rate_limit("user", "2/m")
    def mine(self, request: Request) -> Response:
        return Response({"ok": True})

    @action(detail=False, methods=["get"])
    @rate_limit("user_or_ip", "2/m")
    def shared(self, request: Request) -> Response:
        return Response({"ok": True})

    @action(detail=False, methods=["post"])
    @rate_limit("ip", "2/s")
    @rate_limit("ip", "3/m")
    def burst(self, request: Request) -> Response:
        return Response({"ok": True})


def make_user(email: str) -> User:
    return User.objects.create_user(
        email=email, password="Campus-Hub-2026!", first_name="A", last_name="B"
    )


class RateLimitTests(RedisTestMixin, TestCase):

    def setUp(self) -> None:
        super().setUp()
        self.factory = APIRequestFactory()
        self.clock = MINUTE_START + 10
        patcher = mock.patch("apps.abstracts.ratelimit._now", side_effect=lambda: self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)

    def call(
        self,
        name: str,
        method: str = "get",
        user: User | None = None,
        ip: str = "10.0.0.1",
        **extra: Any,
    ) -> Response:
        view = LimitedViewSet.as_view({method: name})
        request = getattr(self.factory, method)("/", REMOTE_ADDR=ip, **extra)
        if user is not None:
            force_authenticate(request, user=user)
        return view(request)

    def test_ip_scope_blocks_the_call_after_the_limit(self) -> None:
        for _ in range(3):
            self.assertEqual(self.call("list").status_code, status.HTTP_200_OK)

        response = self.call("list")

        self.assertEqual(response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertEqual(response["Retry-After"], "50")
        self.assertEqual(response.data["detail"].code, "rate_limited")

    def test_ip_scope_counts_each_ip_separately(self) -> None:
        for _ in range(3):
            self.call("list", ip="10.0.0.1")

        self.assertEqual(self.call("list", ip="10.0.0.2").status_code, status.HTTP_200_OK)

    def test_window_reset(self) -> None:
        for _ in range(3):
            self.call("list")
        self.assertEqual(self.call("list").status_code, status.HTTP_429_TOO_MANY_REQUESTS)

        self.clock = MINUTE_START + 60  # next minute

        self.assertEqual(self.call("list").status_code, status.HTTP_200_OK)

    def test_user_scope_rejects_anonymous_with_401(self) -> None:
        response = self.call("mine")

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_user_scope_counts_the_user_on_any_ip(self) -> None:
        user = make_user("a@kbtu.kz")
        self.call("mine", user=user, ip="10.0.0.1")
        self.call("mine", user=user, ip="10.0.0.2")

        response = self.call("mine", user=user, ip="10.0.0.3")

        self.assertEqual(response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

    def test_user_or_ip_counts_two_users_behind_one_ip_separately(self) -> None:
        first, second = make_user("a@kbtu.kz"), make_user("b@kbtu.kz")
        for _ in range(2):
            self.call("shared", user=first)

        self.assertEqual(self.call("shared", user=first).status_code, 429)
        self.assertEqual(self.call("shared", user=second).status_code, status.HTTP_200_OK)

    def test_user_or_ip_uses_ip_for_anonymous(self) -> None:
        for _ in range(2):
            self.call("shared")

        self.assertEqual(self.call("shared").status_code, 429)
        self.assertEqual(self.call("shared", ip="10.0.0.9").status_code, status.HTTP_200_OK)

    def test_stacked_limits_burst_cap(self) -> None:
        self.call("burst", method="post")
        self.call("burst", method="post")

        response = self.call("burst", method="post")  # 3rd in the same second

        self.assertEqual(response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertEqual(response["Retry-After"], "1")

    def test_stacked_limits_sustained_cap(self) -> None:
        for second in range(3):  # one call per second: the burst cap never fires
            self.clock = MINUTE_START + second
            self.assertEqual(self.call("burst", method="post").status_code, 200)

        self.clock = MINUTE_START + 3
        response = self.call("burst", method="post")  # 4th in the minute

        self.assertEqual(response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertEqual(response["Retry-After"], "57")

    def test_message_is_translated(self) -> None:
        for _ in range(3):
            self.call("list")

        with translation.override("ru"):
            response = self.call("list")

        self.assertIn("Слишком много запросов", str(response.data["detail"]))

    def test_redis_down_lets_requests_through(self) -> None:
        with (
            mock.patch("apps.abstracts.ratelimit.hit", side_effect=RedisConnectionError),
            self.assertLogs("apps.abstracts.ratelimit", "WARNING"),
        ):
            for _ in range(5):
                self.assertEqual(self.call("list").status_code, status.HTTP_200_OK)


class ParseRateTests(SimpleTestCase):
    def test_valid(self) -> None:
        self.assertEqual(parse_rate("5/m"), (5, 60))
        self.assertEqual(parse_rate("20/s"), (20, 1))
        self.assertEqual(parse_rate("100/h"), (100, 3600))

    def test_invalid(self) -> None:
        for rate in ("5", "5/d", "x/m", "0/m", "5/m/s"):
            with self.subTest(rate=rate), self.assertRaises(ValueError):
                parse_rate(rate)

    def test_bad_scope(self) -> None:
        with self.assertRaises(ValueError):
            rate_limit("everyone", "5/m")


class ClientIpTests(SimpleTestCase):
    def setUp(self) -> None:
        self.factory = APIRequestFactory()

    def ip(self, remote_addr: str, forwarded: str = "") -> str:
        extra = {"HTTP_X_FORWARDED_FOR": forwarded} if forwarded else {}
        return get_client_ip(self.factory.get("/", REMOTE_ADDR=remote_addr, **extra))

    @override_settings(TRUSTED_PROXIES=[])
    def test_forwarded_header_ignored_without_trusted_proxy(self) -> None:
        self.assertEqual(self.ip("203.0.113.7", "1.2.3.4"), "203.0.113.7")

    @override_settings(TRUSTED_PROXIES=["10.0.0.0/8"])
    def test_forwarded_header_ignored_from_untrusted_sender(self) -> None:
        self.assertEqual(self.ip("203.0.113.7", "1.2.3.4"), "203.0.113.7")

    @override_settings(TRUSTED_PROXIES=["10.0.0.0/8"])
    def test_forwarded_header_from_our_proxy(self) -> None:
        self.assertEqual(self.ip("10.0.0.5", "1.2.3.4"), "1.2.3.4")

    @override_settings(TRUSTED_PROXIES=["10.0.0.0/8"])
    def test_spoofed_left_part_is_ignored(self) -> None:
        # The client sent "X-Forwarded-For: 6.6.6.6", our proxy appended the real IP.
        self.assertEqual(self.ip("10.0.0.5", "6.6.6.6, 1.2.3.4"), "1.2.3.4")
