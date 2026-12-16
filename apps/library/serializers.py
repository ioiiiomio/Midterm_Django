from pathlib import Path

from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from apps.tutoring.models import Subject
from apps.users.models import User

from .models import Bookmark, Resource


# --- Subjects ---------------------------------------------------------------


class SubjectListSerializer(serializers.ModelSerializer):
    """Subject in a list: just enough to pick it in a dropdown."""

    class Meta:
        model = Subject
        fields = ("id", "name")
        read_only_fields = fields


class SubjectDetailSerializer(serializers.ModelSerializer):
    """One subject with all its fields (also the answer to create / update)."""

    class Meta:
        model = Subject
        fields = ("id", "name", "description", "created_at", "updated_at")
        read_only_fields = fields


class SubjectWriteSerializer(serializers.ModelSerializer):
    """Body of POST / PUT / PATCH on subjects (admins only)."""

    class Meta:
        model = Subject
        fields = ("name", "description")

# --- Resources: read --------------------------------------------------------


class UploaderSerializer(serializers.ModelSerializer):
    """Who uploaded a resource. No email: the list must not leak contacts."""

    class Meta:
        model = User
        fields = ("id", "full_name", "role")
        read_only_fields = fields


class ResourceReadSerializer(serializers.ModelSerializer):
    """Shared fields of the list and detail serializers. Not used on its own.

    subject and uploader are nested objects (one JOIN, select_related in the
    ViewSet); bookmarks_count and is_bookmarked come from annotations, so a page
    of 20 rows costs the same number of queries as a page of 1. The file itself
    is never returned, only its name: downloads go through /download/.
    """

    subject = SubjectListSerializer(read_only=True)
    uploader = UploaderSerializer(read_only=True)
    file_name = serializers.SerializerMethodField()
    bookmarks_count = serializers.SerializerMethodField()
    is_bookmarked = serializers.SerializerMethodField()

    def get_file_name(self, obj: Resource) -> str:
        return Path(obj.file.name).name if obj.file else ""

    def get_bookmarks_count(self, obj: Resource) -> int:
        # annotated by the ViewSet with Count(); query only as a fallback
        annotated = getattr(obj, "bookmarks_count", None)
        if annotated is not None:
            return annotated
        return Bookmark.objects.active().filter(resource=obj).count()

    def get_is_bookmarked(self, obj: Resource) -> bool:
        request = self.context.get("request")
        if not request or not request.user or not request.user.is_authenticated:
            return False
        if self.context.get("all_bookmarked"):
            return True
        # the ViewSet annotates is_bookmarked with Exists(); query only as a fallback
        if hasattr(obj, "is_bookmarked"):
            return bool(obj.is_bookmarked)
        return Bookmark.objects.active().filter(user=request.user, resource=obj).exists()


class ResourceListSerializer(ResourceReadSerializer):
    """Resource in a list: short fields, subject and uploader nested."""

    class Meta:
        model = Resource
        fields = (
            "id",
            "title",
            "resource_type",
            "subject",
            "uploader",
            "file_name",
            "download_count",
            "bookmarks_count",
            "is_bookmarked",
            "created_at",
        )
        read_only_fields = fields


class ResourceDetailSerializer(ResourceReadSerializer):
    """One resource with every field (also the answer to upload and edit)."""

    class Meta:
        model = Resource
        fields = (
            "id",
            "title",
            "description",
            "file_name",
            "resource_type",
            "subject",
            "uploader",
            "download_count",
            "bookmarks_count",
            "file_size",
            "page_count",
            "is_bookmarked",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

# --- Resources: write -------------------------------------------------------


class ResourceCreateSerializer(serializers.ModelSerializer):
    """Upload body (multipart). The file is checked by the validators in
    validators.py, set on the model field. The uploader is the logged-in user,
    set by the ViewSet, never taken from the body."""

    class Meta:
        model = Resource
        fields = ("title", "description", "file", "resource_type", "subject")

    def validate_subject(self, subject: Subject) -> Subject:
        if subject.deleted_at is not None:
            raise serializers.ValidationError(_("Selected subject does not exist."))
        return subject


class ResourceUpdateSerializer(ResourceCreateSerializer):
    """Edit body. Same fields as the upload, but the file is optional:
    send it only to replace the file."""

    class Meta(ResourceCreateSerializer.Meta):
        extra_kwargs = {"file": {"required": False}}


# --- Bookmarks --------------------------------------------------------------


class BookmarkSerializer(serializers.ModelSerializer):
    """A bookmark of the current user, with the resource (list shape) inside."""

    resource_detail = ResourceListSerializer(source="resource", read_only=True)

    class Meta:
        model = Bookmark
        fields = ("id", "user", "resource", "resource_detail", "created_at")
        read_only_fields = fields
