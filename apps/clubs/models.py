from datetime import datetime, timedelta

from django.conf import settings
from django.core.validators import MinLengthValidator
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.abstracts.models import AbstractBaseModel


class Club(AbstractBaseModel):
    MAX_LENGTH_NAME = 50
    MAX_LENGTH_DESC = 1000

    class Category(models.TextChoices):
        SPORTS = "sports", _("Sports")
        ARTS = "arts", _("Arts")
        ACADEMIC = "academic", _("Academic")
        SCIENCE = "science", _("Science")
        SOCIAL = "social", _("Social Activities")

    name = models.CharField(
        _("name"),
        max_length=MAX_LENGTH_NAME,
        validators=[MinLengthValidator(3)],
        help_text=_("Unique display name of the student club (3–50 characters)."),
    )
    description = models.TextField(
        _("description"),
        max_length=MAX_LENGTH_DESC,
        help_text=_("Overview of the club's mission, activities, and schedule."),
    )
    category = models.CharField(
        _("category"),
        max_length=MAX_LENGTH_NAME,
        choices=Category.choices,
        default=Category.SOCIAL,
        help_text=_("Primary thematic category of the club."),
    )
    president = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="managed_clubs",
        verbose_name=_("president"),
        help_text=_("Student currently leading and managing the club."),
    )
    logo = models.ImageField(
        _("logo"),
        upload_to="club_logos/",
        blank=True,
        null=True,
        help_text=_("Optional club emblem image."),
    )

    class Meta:
        ordering = ("name",)
        verbose_name = _("Club")
        verbose_name_plural = _("Clubs")
        indexes = [
            models.Index(fields=("category",), name="clubs_club_category_idx"),
            models.Index(fields=("president",), name="clubs_club_president_idx"),
        ]
        constraints = [
            # Unique among active clubs only: a deleted club frees its name
            models.UniqueConstraint(
                fields=("name",),
                condition=models.Q(deleted_at__isnull=True),
                name="clubs_unique_active_name",
                violation_error_message=_("A club with this name already exists."),
            ),
        ]

    def __str__(self) -> str:
        return self.name


class Membership(AbstractBaseModel):
    MAX_LENGTH_NAME = 50
    # A rejected user waits a week before asking again, so a president isn't spammed
    REAPPLY_COOLDOWN = timedelta(days=7)

    class Status(models.TextChoices):
        PENDING = "pending", _("Pending")
        APPROVED = "approved", _("Approved")
        REJECTED = "rejected", _("Rejected")
        EXPIRED = "expired", _("Expired")  # set by the periodic task (Sprint 2)
        LEFT = "left", _("Left")

    class Role(models.TextChoices):
        PRESIDENT = "president", _("President")
        OFFICER = "officer", _("Officer")
        MEMBER = "member", _("Member")

    club = models.ForeignKey(
        Club,
        on_delete=models.CASCADE,
        related_name="memberships",
        verbose_name=_("club"),
        help_text=_("Club this membership belongs to."),
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="memberships",
        verbose_name=_("user"),
        help_text=_("Student who requested or holds this membership."),
    )
    status = models.CharField(
        _("status"),
        max_length=MAX_LENGTH_NAME,
        choices=Status.choices,
        default=Status.PENDING,
        help_text=_("Current approval state of the membership."),
    )
    role = models.CharField(
        _("role"),
        max_length=MAX_LENGTH_NAME,
        choices=Role.choices,
        default=Role.MEMBER,
        help_text=_("Role assigned to the member within the club."),
    )
    joined_at = models.DateTimeField(
        _("joined at"),
        auto_now_add=True,
        help_text=_("Timestamp when the membership was created or approved."),
    )

    class Meta:
        # stable pages for members / pending_requests / memberships: newest first
        ordering = ("-joined_at", "id")
        verbose_name = _("Membership")
        verbose_name_plural = _("Memberships")
        indexes = [
            models.Index(fields=("club", "status"), name="clubs_memb_club_status_idx"),
            models.Index(fields=("user", "status"), name="clubs_memb_user_status_idx"),
            models.Index(fields=("role",), name="clubs_memb_role_idx"),
        ]
        constraints = [
            models.UniqueConstraint(fields=("club", "user"), name="clubs_unique_membership"),
        ]

    def __str__(self) -> str:
        return f"{self.user.email} - {self.club.name} ({self.status})"

    @property
    def reapply_available_at(self) -> datetime | None:
        """When a rejected user may ask again; None if the status doesn't allow re-applying."""
        if self.deleted_at is not None:
            # kicked by the president: same week of waiting as a rejection
            return self.deleted_at + self.REAPPLY_COOLDOWN
        if self.status == self.Status.REJECTED:
            return self.updated_at + self.REAPPLY_COOLDOWN
        if self.status in (self.Status.LEFT, self.Status.EXPIRED):
            return self.updated_at
        return None

    def can_reapply(self) -> bool:
        available_at = self.reapply_available_at
        return available_at is not None and available_at <= timezone.now()

    def reapply(self) -> None:
        """Reuse the old row as a fresh pending request (the club-user pair is unique)."""
        self.deleted_at = None
        self.status = self.Status.PENDING
        self.role = self.Role.MEMBER
        self.joined_at = timezone.now()
        self.save(update_fields=["deleted_at", "status", "role", "joined_at", "updated_at"])


class ClubAnnouncement(AbstractBaseModel):
    """A post from the club's president or officers to its members."""

    TITLE_MAX_LEN = 200

    club = models.ForeignKey(
        Club,
        on_delete=models.CASCADE,
        related_name="announcements",
        verbose_name=_("club"),
        help_text=_("Club where this announcement is published."),
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="club_announcements",
        verbose_name=_("author"),
        help_text=_("Club officer or president who posted the announcement."),
    )
    title = models.CharField(
        _("title"),
        max_length=TITLE_MAX_LEN,
        help_text=_("Headline of the announcement."),
    )
    body = models.TextField(
        _("body"),
        help_text=_("Full announcement content shown to club members."),
    )
    is_pinned = models.BooleanField(
        _("pinned"),
        default=False,
        help_text=_("Pinned announcements stay at the top and appear on the club detail page."),
    )

    class Meta:
        ordering = ("-is_pinned", "-created_at")
        verbose_name = _("Club announcement")
        verbose_name_plural = _("Club announcements")
        indexes = [
            models.Index(
                fields=("club", "is_pinned", "-created_at"),
                name="clubs_ann_club_pin_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.club.name}: {self.title}"
