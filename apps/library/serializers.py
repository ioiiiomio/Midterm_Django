from pathlib import Path

from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from apps.tutoring.models import Subject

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


class ResourceReadSerializer(serializers.ModelSerializer):
    """Shared fields of the list and detail serializers. Not used on its own.

    The file itself is never returned, only its name: downloads go through
    the rate-limited /download/ action.
    """

    file_name = serializers.SerializerMethodField()
    subject_name = serializers.CharField(source="subject.name", read_only=True)
    uploader_name = serializers.CharField(source="uploader.full_name", read_only=True)
    is_bookmarked = serializers.SerializerMethodField()

    def get_file_name(self, obj: Resource) -> str:
        return Path(obj.file.name).name if obj.file else ""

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
    """Resource in a list: short fields only."""

    class Meta:
        model = Resource
        fields = (
            "id",
            "title",
            "resource_type",
            "subject",
            "subject_name",
            "uploader_name",
            "file_name",
            "download_count",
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
            "subject_name",
            "uploader",
            "uploader_name",
            "download_count",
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
