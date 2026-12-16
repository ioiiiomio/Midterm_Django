from django.contrib.auth.models import AnonymousUser
from django.test import TestCase
from django.urls import URLPattern, URLResolver, get_resolver
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.abstracts.viewsets import SoftDeleteModelViewSet
from apps.tutoring.models import Subject
from apps.users.tests.helpers import make_admin


class SubjectListSerializer(serializers.ModelSerializer):
    class Meta:
        model = Subject
        fields = ("id", "name")


class SubjectDetailSerializer(serializers.ModelSerializer):
    class Meta:
        model = Subject
        fields = ("id", "name", "description", "created_at")


class SubjectWriteSerializer(serializers.ModelSerializer):
    class Meta:
        model = Subject
        fields = ("name", "description")


class SubjectViewSet(SoftDeleteModelViewSet):
    queryset = Subject.objects.all()
    serializer_classes = {
        "list": SubjectListSerializer,
        "retrieve": SubjectDetailSerializer,
        "create": SubjectWriteSerializer,
        "update": SubjectWriteSerializer,
        "partial_update": SubjectWriteSerializer,
    }


class ReadWriteSerializerMixinTests(TestCase):
    def setUp(self) -> None:
        self.factory = APIRequestFactory()
        self.admin = make_admin()

    def call(
        self, method: str, actions: dict[str, str], data: dict | None = None, **kwargs: int
    ) -> Response:
        request = getattr(self.factory, method)("/", data, format="json")
        force_authenticate(request, user=self.admin)
        return SubjectViewSet.as_view(actions)(request, **kwargs)

    def test_list_uses_the_list_serializer(self) -> None:
        Subject.objects.create(name="Calculus", description="Limits")

        response = self.call("get", {"get": "list"})

        self.assertEqual(set(response.data["results"][0]), {"id", "name"})

    def test_create_validates_with_write_and_answers_with_detail(self) -> None:
        response = self.call("post", {"post": "create"}, {"name": "Physics", "description": "x"})

        self.assertEqual(response.status_code, 201)
        self.assertEqual(set(response.data), {"id", "name", "description", "created_at"})

    def test_update_answers_with_detail(self) -> None:
        subject = Subject.objects.create(name="Algebra")

        response = self.call(
            "patch", {"patch": "partial_update"}, {"description": "Groups"}, pk=subject.pk
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["description"], "Groups")
        self.assertIn("created_at", response.data)


# ViewSets that still use one serializer for GET and POST/PUT/PATCH.
# The test fails both when a new ViewSet shares a serializer and when one in this
# list has been split but not removed from it.
PENDING_SPLIT: set[str] = set()

READ_FOR_WRITE = {"create": "list", "update": "retrieve", "partial_update": "retrieve"}


def api_viewset_callbacks(patterns: list | None = None) -> list:
    callbacks = []
    for pattern in patterns if patterns is not None else get_resolver().url_patterns:
        if isinstance(pattern, URLResolver):
            callbacks.extend(api_viewset_callbacks(pattern.url_patterns))
        elif isinstance(pattern, URLPattern) and getattr(pattern.callback, "actions", None):
            callbacks.append(pattern.callback)
    return callbacks


def serializer_for(viewset: type, action: str) -> type | None:
    request = Request(APIRequestFactory().get("/"))
    request.user = AnonymousUser()
    view = viewset(action=action, request=request, format_kwarg=None, kwargs={}, args=())
    try:
        return view.get_serializer_class()
    except AssertionError:
        return None


class SeparateSerializersTests(TestCase):
    def test_get_and_write_actions_use_different_serializers(self) -> None:
        shared = set()
        for callback in api_viewset_callbacks():
            actions = set(callback.actions.values())
            for write_action, read_action in READ_FOR_WRITE.items():
                if write_action not in actions or read_action not in actions:
                    continue
                write = serializer_for(callback.cls, write_action)
                read = serializer_for(callback.cls, read_action)
                if write is not None and write is read:
                    shared.add(callback.cls.__name__)

        self.assertEqual(
            shared - PENDING_SPLIT,
            set(),
            "These ViewSets use one serializer for GET and POST/PUT/PATCH. "
            "Give them serializer_classes (ReadWriteSerializerMixin).",
        )
        self.assertEqual(
            PENDING_SPLIT - shared,
            set(),
            "These ViewSets are split now: remove them from PENDING_SPLIT.",
        )

    def test_write_routes_exist_only_where_the_viewset_can_save(self) -> None:
        """POST / PUT on a ViewSet without perform_create / perform_update is a 500."""
        for callback in api_viewset_callbacks():
            for route_action, hook in (("create", "perform_create"), ("update", "perform_update")):
                if route_action in callback.actions.values():
                    self.assertTrue(hasattr(callback.cls, hook), f"{callback.cls.__name__}.{hook}")
