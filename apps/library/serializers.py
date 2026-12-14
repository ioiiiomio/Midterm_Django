from pathlib import Path

from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from apps.tutoring.models import Subject

from .models import Bookmark, Resource
from .validators import validate_file_extension, validate_file_size


class SubjectSerializer(serializers.ModelSerializer):
    """Shared study subject (used by library and tutoring)."""
    class Meta:
        model = Subject
        fields = ("id", "name", "description", "created_at", "updated_at")
        read_only_fields = ("id", "created_at", "updated_at")


class ResourceSerializer(serializers.ModelSerializer):
    """Study resource. The file is write-only, so no public file link is ever returned."""
    file = serializers.FileField(
        write_only=True,
        validators=[validate_file_extension, validate_file_size],
    )
    file_name = serializers.SerializerMethodField()
    subject_name = serializers.CharField(source="subject.name", read_only=True)
    uploader_name = serializers.CharField(source="uploader.full_name", read_only=True)
    is_bookmarked = serializers.SerializerMethodField()

    class Meta:
        model = Resource
        fields = (
            "id",
            "title",
            "description",
            "file",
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
        read_only_fields = (
            "id",
            "file_name",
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

    def get_file_name(self, obj: Resource) -> str:
        return Path(obj.file.name).name if obj.file else ""

    def get_is_bookmarked(self, obj: Resource) -> bool:
        request = self.context.get("request")
        if not request or not request.user or not request.user.is_authenticated:
            return False
        if self.context.get("all_bookmarked"):
            return True
        # Uses annotated boolean if present, otherwise falls back to query
        if hasattr(obj, "is_bookmarked"):
            return bool(obj.is_bookmarked)
        return Bookmark.objects.active().filter(
            user=request.user, resource=obj
        ).exists()

    def validate_subject(self, subject: Subject) -> Subject:
        if subject.deleted_at is not None:
            raise serializers.ValidationError(_("Selected subject does not exist."))
        return subject


class BookmarkSerializer(serializers.ModelSerializer):
    """A bookmark of the current user, with the full resource inside."""
    resource_detail = ResourceSerializer(source="resource", read_only=True)

    class Meta:
        model = Bookmark
        fields = ("id", "user", "resource", "resource_detail", "created_at")
        read_only_fields = ("id", "user", "resource", "resource_detail", "created_at")
