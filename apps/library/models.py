from django.conf import settings
from django.db.models import (
    CASCADE,
    PROTECT,
    CharField,
    CheckConstraint,
    FileField,
    ForeignKey,
    Index,
    PositiveIntegerField,
    Q,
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

    title = CharField(
        _("title"),
        max_length=200,
        help_text=_("Short name shown in the resource list."),
    )
    description = TextField(
        _("description"),
        blank=True,
        help_text=_("Optional: what the material covers."),
    )
    file = FileField(
        _("file"),
        upload_to="resources/",
        validators=[validate_file_extension, validate_file_size],
        help_text=_("PDF, DOC, DOCX, PPT, PPTX or TXT, up to 10 MB."),
    )
    resource_type = CharField(
        _("resource type"),
        max_length=20,
        choices=ResourceType.choices,
        help_text=_("Kind of material: textbook, lecture notes, presentation or study guide."),
    )
    # Shared with tutoring: one Subject table for the whole project.
    # PROTECT: a subject that still has resources can't be deleted by accident.
    subject = ForeignKey(
        "tutoring.Subject",
        on_delete=PROTECT,
        related_name="resources",
        verbose_name=_("subject"),
        help_text=_("Course the material belongs to."),
    )
    uploader = ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=CASCADE,
        related_name="resources",
        verbose_name=_("uploader"),
        help_text=_("User who uploaded the file."),
    )
    # Updated from Redis counters by a periodic task (Sprint 2), not on every download
    download_count = PositiveIntegerField(
        _("download count"),
        default=0,
        editable=False,
        help_text=_("Copied from Redis by a periodic task, so it can lag a few minutes."),
    )
    # Filled by the process_uploaded_file task after the real file type is checked
    file_size = PositiveIntegerField(
        _("file size"),
        null=True,
        blank=True,
        editable=False,
        help_text=_("Size in bytes. Empty until the uploaded file is checked."),
    )
    page_count = PositiveIntegerField(
        _("page count"),
        null=True,
        blank=True,
        editable=False,
        help_text=_("Number of pages, for PDF files only."),
    )

    class Meta:
        # "-id" breaks ties, so pages stay stable when two rows share created_at
        ordering = ("-created_at", "-id")
        verbose_name = _("Resource")
        verbose_name_plural = _("Resources")
        indexes = [
            # list filters: ?subject= and ?resource_type=
            Index(fields=("subject", "resource_type"), name="library_res_subject_type_idx"),
            # "my uploads"
            Index(fields=("uploader", "-created_at"), name="library_res_uploader_idx"),
            # most downloaded per subject (cache.py)
            Index(fields=("-download_count", "-created_at"), name="library_res_downloads_idx"),
            # .active() / .deleted() and the media cleanup task
            Index(fields=("deleted_at",), name="library_res_deleted_idx"),
        ]
        constraints = [
            CheckConstraint(condition=~Q(title=""), name="library_resource_title_not_blank"),
            CheckConstraint(
                # Meta can't see Resource.ResourceType, so the values are listed here
                condition=Q(
                    resource_type__in=["textbook", "lecture_notes", "presentation", "study_guide"]
                ),
                name="library_resource_valid_type",
            ),
            CheckConstraint(
                condition=Q(file_size__isnull=True) | Q(file_size__gte=1),
                name="library_resource_file_size_positive",
            ),
        ]

    def __str__(self) -> str:
        return self.title


class Bookmark(AbstractBaseModel):
    """A user saved a resource for later."""

    user = ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=CASCADE,
        related_name="library_bookmarks",
        verbose_name=_("user"),
        help_text=_("User who saved the resource."),
    )
    resource = ForeignKey(
        Resource,
        on_delete=CASCADE,
        related_name="bookmarks",
        verbose_name=_("resource"),
        help_text=_("Saved resource."),
    )

    class Meta:
        ordering = ("-created_at", "-id")
        verbose_name = _("Bookmark")
        verbose_name_plural = _("Bookmarks")
        indexes = [
            # "my bookmarks" list, newest first
            Index(fields=("user", "-created_at"), name="library_bm_user_idx"),
            # bookmarks_count per resource and the subject notification task
            Index(fields=("resource", "deleted_at"), name="library_bm_resource_idx"),
        ]
        constraints = [
            # One row per pair: unbookmark soft-deletes it, bookmark restores it
            UniqueConstraint(fields=("user", "resource"), name="library_unique_bookmark"),
        ]

    def __str__(self) -> str:
        return f"{self.user} - {self.resource}"
