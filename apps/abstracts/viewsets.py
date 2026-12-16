from typing import Any

from django.db.models import Model, QuerySet
from rest_framework import mixins, status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.serializers import BaseSerializer
from rest_framework.viewsets import ModelViewSet

from apps.abstracts.models import AbstractBaseModel


READ_ACTIONS = ("list", "retrieve")
WRITE_ACTIONS = ("create", "update", "partial_update")


class ReadWriteSerializerMixin:
    """One serializer per action, so GET and POST never share a serializer.

        serializer_classes = {
            "list": EventListSerializer,
            "retrieve": EventDetailSerializer,
            "create": EventCreateSerializer,
            "update": EventUpdateSerializer,
            "partial_update": EventUpdateSerializer,
        }

    - an action missing from the dict falls back to `serializer_class`
    - create / update validate with the write serializer but answer with the
      "retrieve" serializer, built from get_queryset() so annotated fields
      (counts, flags) are in the answer too
    - without a "retrieve" entry, create / update answer like a plain ModelViewSet

    This class adds no routes. DRF routers add POST / PUT for any ViewSet that has
    create() / update(), so those live in the two mixins below.
    """

    serializer_classes: dict[str, type[BaseSerializer]] = {}

    def get_serializer_class(self) -> type[BaseSerializer]:
        serializer_class = self.serializer_classes.get(self.action)
        if serializer_class is not None:
            return serializer_class
        return super().get_serializer_class()

    def get_read_serializer_class(self) -> type[BaseSerializer] | None:
        return self.serializer_classes.get("retrieve")

    def get_read_instance(self, instance: Model) -> Model:
        """The saved row as the detail endpoint shows it (annotations included)."""
        return self.get_queryset().filter(pk=instance.pk).first() or instance

    def read_response(self, instance: Model, status_code: int = status.HTTP_200_OK) -> Response:
        read_serializer_class = self.get_read_serializer_class()
        serializer = read_serializer_class(
            self.get_read_instance(instance),
            context=self.get_serializer_context(),
        )
        return Response(serializer.data, status=status_code)


class ReadWriteCreateMixin(ReadWriteSerializerMixin, mixins.CreateModelMixin):
    """POST: validates with the "create" serializer, answers with the "retrieve" one."""

    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        if self.get_read_serializer_class() is None:
            return super().create(request, *args, **kwargs)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        self.perform_create(serializer)
        return self.read_response(serializer.instance, status.HTTP_201_CREATED)


class ReadWriteUpdateMixin(ReadWriteSerializerMixin, mixins.UpdateModelMixin):
    """PUT / PATCH: validates with the write serializer, answers with the "retrieve" one."""

    def update(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        if self.get_read_serializer_class() is None:
            return super().update(request, *args, **kwargs)
        partial = kwargs.pop("partial", False)
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        self.perform_update(serializer)
        return self.read_response(serializer.instance)


class SoftDeleteModelViewSet(ReadWriteCreateMixin, ReadWriteUpdateMixin, ModelViewSet):
    """ModelViewSet for AbstractBaseModel models.

    - list / retrieve / update never see soft-deleted rows
    - DELETE calls soft_delete() instead of removing the row
    - `serializer_classes` picks a serializer per action (ReadWriteSerializerMixin)

    If you override get_queryset(), start from super().get_queryset()
    so deleted rows stay hidden.
    """

    def get_queryset(self) -> QuerySet:
        return super().get_queryset().active()

    def perform_destroy(self, instance: AbstractBaseModel) -> None:
        instance.soft_delete()
