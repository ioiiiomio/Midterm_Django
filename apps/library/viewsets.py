from typing import Any

from django.db.models import Exists, F, OuterRef, QuerySet
from django.http import FileResponse, Http404
from django.utils.translation import gettext_lazy as _
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import SAFE_METHODS, BasePermission, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from apps.abstracts.permissions import IsAdminRole
from apps.abstracts.viewsets import SoftDeleteModelViewSet
from apps.tutoring.models import Subject

from .models import Bookmark, Resource
from .permissions import CanUploadResource, IsBookmarkOwner, IsUploaderOrAdmin
from .serializers import BookmarkSerializer, ResourceSerializer, SubjectSerializer


class ResourceViewSet(SoftDeleteModelViewSet):
    """CRUD and custom actions for library study resources."""

    serializer_class = ResourceSerializer
    permission_classes = (CanUploadResource, IsUploaderOrAdmin)
    parser_classes = (MultiPartParser, FormParser, JSONParser)

    def get_permissions(self) -> list[BasePermission]:
        if getattr(self, "action", None) in ("bookmark", "unbookmark"):
            return [IsAuthenticated()]
        return [permission() for permission in self.permission_classes]

    def get_queryset(self) -> QuerySet[Resource]:
        qs = (
            Resource.objects.active()
            .select_related("subject", "uploader")
            .order_by("-created_at")
        )
        user = getattr(self.request, "user", None)
        if user and user.is_authenticated:
            qs = qs.annotate(
                is_bookmarked=Exists(
                    Bookmark.objects.active().filter(
                        user=user, resource_id=OuterRef("pk")
                    )
                )
            )

        query = self.request.query_params.get("q", "").strip()
        subject_id = self.request.query_params.get("subject", "").strip()
        resource_type = self.request.query_params.get("type", "").strip()

        if query:
            qs = qs.filter(title__icontains=query)
        if subject_id.isdigit():
            qs = qs.filter(subject_id=int(subject_id))
        if resource_type:
            qs = qs.filter(resource_type=resource_type)

        return qs

    def perform_create(self, serializer: ResourceSerializer) -> None:
        serializer.save(uploader=self.request.user)

    @extend_schema(
        parameters=[
            OpenApiParameter(name="q", type=str, description="Search by title"),
            OpenApiParameter(name="subject", type=int, description="Filter by subject ID"),
            OpenApiParameter(name="type", type=str, description="Filter by resource_type"),
        ]
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    @action(detail=True, methods=["get"], url_path="download")
    def download(self, request: Request, pk: str | None = None) -> FileResponse:
        resource = self.get_object()
        try:
            file_handle = resource.file.open("rb")
        except FileNotFoundError:
            raise Http404(_("File not found."))

        Resource.objects.filter(pk=resource.pk).update(
            download_count=F("download_count") + 1
        )
        return FileResponse(file_handle, as_attachment=True)

    @action(detail=True, methods=["post"], url_path="bookmark")
    def bookmark(self, request: Request, pk: str | None = None) -> Response:
        resource = self.get_object()
        bookmark, created = Bookmark.objects.get_or_create(
            user=request.user,
            resource=resource,
        )
        if not created and bookmark.deleted_at is not None:
            bookmark.deleted_at = None
            bookmark.save(update_fields=["deleted_at", "updated_at"])
            created = True

        serializer = BookmarkSerializer(bookmark, context={"request": request})
        return Response(
            serializer.data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    @action(detail=True, methods=["post"], url_path="unbookmark")
    def unbookmark(self, request: Request, pk: str | None = None) -> Response:
        resource = self.get_object()
        bookmark = (
            Bookmark.objects.active()
            .filter(user=request.user, resource=resource)
            .first()
        )
        if bookmark is None:
            return Response(
                {"detail": _("Bookmark not found.")},
                status=status.HTTP_404_NOT_FOUND,
            )
        bookmark.soft_delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=False, methods=["get"], url_path="my-uploads")
    def my_uploads(self, request: Request) -> Response:
        queryset = self.get_queryset().filter(uploader=request.user)
        page = self.paginate_queryset(queryset)
        if page is not None:
            serializer = self.get_serializer(page, many=True)
            return self.get_paginated_response(serializer.data)
        serializer = self.get_serializer(queryset, many=True)
        return Response(serializer.data)

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="subject", type=int, description="Optional subject ID filter"
            ),
        ]
    )
    @action(detail=False, methods=["get"], url_path="popular")
    def popular(self, request: Request) -> Response:
        queryset = self.get_queryset().order_by("-download_count", "-created_at")[:10]
        serializer = self.get_serializer(queryset, many=True)
        return Response(serializer.data)


class BookmarkViewSet(
    mixins.ListModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """List and remove the current user's bookmarked resources."""

    serializer_class = BookmarkSerializer
    permission_classes = (IsAuthenticated, IsBookmarkOwner)

    def get_queryset(self) -> QuerySet[Bookmark]:
        return (
            Bookmark.objects.active()
            .filter(
                user=self.request.user,
                resource__in=Resource.objects.active(),
            )
            .select_related("resource", "resource__subject", "resource__uploader")
            .order_by("-created_at")
        )

    def perform_destroy(self, instance: Bookmark) -> None:
        instance.soft_delete()


class SubjectViewSet(SoftDeleteModelViewSet):
    """Shared subjects: readable by all users, writable by admins only."""

    serializer_class = SubjectSerializer

    def get_queryset(self) -> QuerySet[Subject]:
        return Subject.objects.active().order_by("name")

    def get_permissions(self) -> list[BasePermission]:
        if self.request.method in SAFE_METHODS:
            return [IsAuthenticated()]
        return [IsAuthenticated(), IsAdminRole()]
