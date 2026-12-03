from django.conf import settings
from django.db.models import (
    CASCADE,
    PROTECT,
    CharField,
    FileField,
    ForeignKey,
    PositiveIntegerField,
    TextChoices,
    TextField,
    UniqueConstraint,
)
from django.utils.translation import gettext_lazy as _

from apps.abstracts.models import AbstractBaseModel

from .validators import validate_file_extension, validate_file_size


class Resource(AbstractBaseModel):
    """One uploaded study material."""

    class ResourceType(TextChoices):
        TEXTBOOK = "textbook", _("Textbook")
        LECTURE_NOTES = "lecture_notes", _("Lecture notes")
        PRESENTATION = "presentation", _("Presentation")
        STUDY_GUIDE = "study_guide", _("Study guide")

    title = CharField(_("title"), max_length=200)
    description = TextField(_("description"), blank=True)
    file = FileField(
        _("file"),
        upload_to="resources/",
        validators=[validate_file_extension, validate_file_size],
    )
    resource_type = CharField(_("resource type"), max_length=20, choices=ResourceType.choices)
    # Shared with tutoring: one Subject table for the whole project.
    # PROTECT: a subject that still has resources can't be deleted by accident.
    subject = ForeignKey(
        "tutoring.Subject",
        on_delete=PROTECT,
        related_name="resources",
        verbose_name=_("subject"),
    )
    uploader = ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=CASCADE,
        related_name="resources",
        verbose_name=_("uploader"),
    )
    # Updated from Redis counters by a periodic task (Sprint 2), not on every download
    download_count = PositiveIntegerField(_("download count"), default=0, editable=False)
    # Filled by the process_uploaded_file task after the real file type is checked
    file_size = PositiveIntegerField(_("file size"), null=True, blank=True, editable=False)
    page_count = PositiveIntegerField(_("page count"), null=True, blank=True, editable=False)

    class Meta:
        ordering = ("-created_at",)
        verbose_name = _("Resource")
        verbose_name_plural = _("Resources")

    def __str__(self) -> str:
        return self.title


class Bookmark(AbstractBaseModel):
    """A user saved a resource for later."""

    user = ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=CASCADE,
        related_name="library_bookmarks",
        verbose_name=_("user"),
    )
    resource = ForeignKey(
        Resource,
        on_delete=CASCADE,
        related_name="bookmarks",
        verbose_name=_("resource"),
    )

    class Meta:
        ordering = ("-created_at",)
        constraints = [
            UniqueConstraint(fields=("user", "resource"), name="library_unique_bookmark"),
        ]
        verbose_name = _("Bookmark")
        verbose_name_plural = _("Bookmarks")

    def __str__(self) -> str:
        return f"{self.user} - {self.resource}"
