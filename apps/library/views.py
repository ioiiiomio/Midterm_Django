from typing import Any

from django.db import transaction
from django.db.models import Count, Exists, F, OuterRef, Prefetch, Q, QuerySet
from django.http import FileResponse, Http404
from django.utils.translation import gettext_lazy as _
from drf_spectacular.utils import OpenApiParameter, extend_schema
from redis.exceptions import RedisError
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import SAFE_METHODS, BasePermission, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from apps.abstracts.permissions import IsAdminRole
from apps.abstracts.ratelimit import rate_limit
from apps.abstracts.viewsets import SoftDeleteModelViewSet
from apps.tutoring.models import Subject

from .cache import count_download, get_popular_ids, get_subjects
from .filters import BookmarkFilterSet, ResourceFilterSet, SubjectFilterSet
from .models import Bookmark, Resource
from .permissions import CanUploadResource, IsBookmarkOwner, IsUploaderOrAdmin
from .serializers import (
    BookmarkSerializer,
    ResourceCreateSerializer,
    ResourceDetailSerializer,
    ResourceListSerializer,
    ResourceUpdateSerializer,
    SubjectDetailSerializer,
    SubjectListSerializer,
    SubjectWriteSerializer,
)
from .tasks import process_uploaded_file


def active_bookmarks_count() -> Count:
    """How many users saved a resource. Soft-deleted bookmarks don't count."""
    return Count(
        "bookmarks",
        filter=Q(bookmarks__deleted_at__isnull=True),
        distinct=True,
    )


class ResourceViewSet(SoftDeleteModelViewSet):
    """CRUD and custom actions for library study resources."""

    # GET and POST/PUT/PATCH never share a serializer (ReadWriteSerializerMixin);
    # upload and edit answer with the detail shape
    serializer_classes = {
        "list": ResourceListSerializer,
        "retrieve": ResourceDetailSerializer,
        "create": ResourceCreateSerializer,
        "update": ResourceUpdateSerializer,
        "partial_update": ResourceUpdateSerializer,
    }
    # my-uploads and popular are lists too
    serializer_class = ResourceListSerializer
    filterset_class = ResourceFilterSet
    ordering_fields = ("created_at", "download_count", "bookmarks_count", "title")
    ordering = ("-created_at", "-id")
    permission_classes = (CanUploadResource, IsUploaderOrAdmin)
    parser_classes = (MultiPartParser, FormParser, JSONParser)

    def get_permissions(self) -> list[BasePermission]:
        if getattr(self, "action", None) in ("bookmark", "unbookmark"):
            return [IsAuthenticated()]
        return [permission() for permission in self.permission_classes]

    def get_queryset(self) -> QuerySet[Resource]:
        # nested subject + uploader: one JOIN; bookmarks_count: one COUNT in the
        # same query; is_bookmarked: one EXISTS subquery. No query per row.
        qs = (
            Resource.objects.active()
            .select_related("subject", "uploader")
            .annotate(bookmarks_count=active_bookmarks_count())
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
        # filtering (?q=, ?subject=, ?type=, ...) is done by ResourceFilterSet
        return qs

    @rate_limit("user", "10/m")
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Upload a resource. 10 uploads per minute per user (files are up to 10 MB)."""
        return super().create(request, *args, **kwargs)

    def perform_create(self, serializer: ResourceCreateSerializer) -> None:
        resource = serializer.save(uploader=self.request.user)
        # check the real file type in the background, after the row is saved
        transaction.on_commit(lambda: process_uploaded_file.delay(resource.pk))

    def perform_update(self, serializer: ResourceUpdateSerializer) -> None:
        if "file" not in serializer.validated_data:
            serializer.save()
            return
        # a new file must be checked again, like a new upload
        resource = serializer.save(file_size=None, page_count=None)
        transaction.on_commit(lambda: process_uploaded_file.delay(resource.pk))

    @action(detail=True, methods=["get"], url_path="download")
    @rate_limit("user", "20/m")
    def download(self, request: Request, pk: str | None = None) -> FileResponse:
        """Stream the file. 20 per minute per user: about 200 MB per minute at most."""
        resource = self.get_object()
        try:
            file_handle = resource.file.open("rb")
        except FileNotFoundError:
            raise Http404(_("File not found."))

        try:
            # Counted in Redis; the nightly task moves the totals into the database
            count_download(resource.pk)
        except RedisError:
            # Redis is down: don't lose the download, write it to the database directly
            Resource.objects.filter(pk=resource.pk).update(
                download_count=F("download_count") + 1
            )
        return FileResponse(file_handle, as_attachment=True)

    @action(detail=True, methods=["post"], url_path="bookmark")
    @rate_limit("user", "20/m")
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

        # the resource was loaded before the bookmark existed: read it again so
        # bookmarks_count and is_bookmarked in the answer are up to date
        bookmark.resource = self.get_queryset().get(pk=resource.pk)
        serializer = BookmarkSerializer(bookmark, context={"request": request})
        return Response(
            serializer.data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    @action(detail=True, methods=["post"], url_path="unbookmark")
    @rate_limit("user", "20/m")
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
        """The current user's uploads; takes the same filters as the list."""
        queryset = self.filter_queryset(self.get_queryset().filter(uploader=request.user))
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
    @action(detail=False, methods=["get"], url_path="popular", filterset_class=None)
    def popular(self, request: Request) -> Response:
        """Top 10 resources. The ids come from Redis, the resources from the database."""
        subject_id = request.query_params.get("subject", "").strip()
        ids = get_popular_ids(int(subject_id) if subject_id.isdigit() else None)
        resources = {resource.pk: resource for resource in self.get_queryset().filter(pk__in=ids)}
        # Keep the popularity order; resources deleted since the list was built are skipped
        ordered = [resources[pk] for pk in ids if pk in resources]
        serializer = self.get_serializer(ordered, many=True)
        return Response(serializer.data)


class BookmarkViewSet(
    mixins.ListModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """List and remove the current user's bookmarked resources."""

    serializer_class = BookmarkSerializer
    filterset_class = BookmarkFilterSet
    ordering_fields = ("created_at",)
    permission_classes = (IsAuthenticated, IsBookmarkOwner)

    def get_queryset(self) -> QuerySet[Bookmark]:
        # drf-spectacular builds the schema with an anonymous user
        if getattr(self, "swagger_fake_view", False):
            return Bookmark.objects.none()
        # the nested resource needs bookmarks_count too: select_related can't
        # annotate a related row, so the resources come in one extra query
        resources = (
            Resource.objects.select_related("subject", "uploader")
            .annotate(bookmarks_count=active_bookmarks_count())
        )
        return (
            Bookmark.objects.active()
            .filter(
                user=self.request.user,
                resource__in=Resource.objects.active(),
            )
            .prefetch_related(Prefetch("resource", queryset=resources))
            .order_by("-created_at", "-id")
        )

    def get_serializer_context(self) -> dict[str, object]:
        # every row here is the user's own bookmark: is_bookmarked is True without
        # asking the database once per row
        return {**super().get_serializer_context(), "all_bookmarked": True}

    def perform_destroy(self, instance: Bookmark) -> None:
        instance.soft_delete()


class SubjectViewSet(SoftDeleteModelViewSet):
    """Shared subjects: readable by all users, writable by admins only."""

    serializer_classes = {
        "list": SubjectListSerializer,
        "retrieve": SubjectDetailSerializer,
        "create": SubjectWriteSerializer,
        "update": SubjectWriteSerializer,
        "partial_update": SubjectWriteSerializer,
    }
    serializer_class = SubjectListSerializer
    filterset_class = SubjectFilterSet
    ordering_fields = ("name", "created_at")

    def get_queryset(self) -> QuerySet[Subject]:
        return Subject.objects.active().order_by("name")

    def get_permissions(self) -> list[BasePermission]:
        if self.request.method in SAFE_METHODS:
            return [IsAuthenticated()]
        return [IsAuthenticated(), IsAdminRole()]

    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Subject list from Redis (1 h). Cleared by a signal whenever a subject changes.

        A filtered list (?q=, ?ordering=, ...) skips the cache and asks the database.
        """
        filter_params = {*SubjectFilterSet.base_filters, "ordering"}
        if filter_params & set(request.query_params):
            return super().list(request, *args, **kwargs)

        subjects = get_subjects(
            lambda: list(self.get_serializer(self.get_queryset(), many=True).data)
        )
        page = self.paginate_queryset(subjects)
        if page is not None:
            return self.get_paginated_response(page)
        return Response(subjects)
