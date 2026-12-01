from typing import Any

from django.contrib.auth.models import (
    AbstractBaseUser,
    BaseUserManager,
    PermissionsMixin,
)
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db.models import (
    CASCADE,
    BooleanField,
    CharField,
    DateTimeField,
    EmailField,
    ForeignKey,
    Index,
    OneToOneField,
    PositiveSmallIntegerField,
    TextChoices,
    TextField,
)
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.abstracts.models import AbstractBaseModel, ActiveQuerySet


class UserManager(BaseUserManager.from_queryset(ActiveQuerySet)):
    """Custom manager for User, uses email instead of username.

    Also has .active() / .deleted() from ActiveQuerySet.
    """

    EMAIL_REQUIRED_MESSAGE = "Email field is required."

    def __obtain_user_instance(
        self,
        email: str,
        password: str | None,
        **kwargs: Any,
    ) -> "User":
        """Validate email and build (not save) a user instance."""
        if not email:
            raise ValidationError(
                message=self.EMAIL_REQUIRED_MESSAGE,
                code="email_empty",
            )

        new_user: User = self.model(
            email=self.normalize_email(email).lower(),
            **kwargs,
        )
        new_user.set_password(password)
        return new_user

    def create_user(
        self,
        email: str,
        password: str | None = None,
        **kwargs: Any,
    ) -> "User":
        """Create a regular user."""
        new_user: User = self.__obtain_user_instance(
            email=email,
            password=password,
            **kwargs,
        )
        new_user.save(using=self._db)
        return new_user

    def create_superuser(
        self,
        email: str,
        password: str,
        **kwargs: Any,
    ) -> "User":
        """Create superuser. Used by manage.py createsuperuser."""
        new_user: User = self.__obtain_user_instance(
            email=email,
            password=password,
            role=User.Role.ADMIN,
            is_staff=True,
            is_superuser=True,
            is_email_verified=True,
            **kwargs,
        )
        new_user.save(using=self._db)
        return new_user

    # case-sensitivity issue
    def get_by_natural_key(self, username: str) -> "User":
        return self.get(**{f"{self.model.USERNAME_FIELD}__iexact": username})


class User(AbstractBaseUser, PermissionsMixin, AbstractBaseModel):
    """Users database table. Login is done by email."""

    FIRST_NAME_MAX_LEN = 50
    LAST_NAME_MAX_LEN = 50
    ROLE_MAX_LEN = 10
    LANGUAGE_MAX_LEN = 5

    class Role(TextChoices):
        STUDENT = "student", _("Student")
        TUTOR = "tutor", _("Tutor")
        ADMIN = "admin", _("Admin")

    class Language(TextChoices):
        """Same codes as settings.LANGUAGES. Kazakh is "kk" (Django's code), not "kz"."""

        EN = "en", _("English")
        RU = "ru", _("Russian")
        KK = "kk", _("Kazakh")

    email = EmailField(
        unique=True,
    )
    first_name = CharField(
        max_length=FIRST_NAME_MAX_LEN,
    )
    last_name = CharField(
        max_length=LAST_NAME_MAX_LEN,
    )
    role = CharField(
        max_length=ROLE_MAX_LEN,
        choices=Role.choices,
        default=Role.STUDENT,
    )
    # True if the user can log in
    is_active = BooleanField(
        default=True,
    )
    # True if the user can open the admin panel
    is_staff = BooleanField(
        default=False,
    )
    # API responses and emails are sent in this language
    preferred_language = CharField(
        max_length=LANGUAGE_MAX_LEN,
        choices=Language.choices,
        default=Language.EN,
    )
    # Set to True after the user confirms the OTP sent to the email
    is_email_verified = BooleanField(
        default=False,
    )

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["first_name", "last_name"]
    objects = UserManager()

    def soft_delete(self) -> None:
        self.is_active = False
        self.deleted_at = timezone.now()
        self.save(update_fields=["is_active", "deleted_at", "updated_at"])

    class Meta:
        """Meta data of the table."""

        verbose_name = _("User")
        verbose_name_plural = _("Users")

    def __str__(self) -> str:
        return self.email

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}"


class StudentProfile(AbstractBaseModel):
    """Academic info of a student. Only users with the student role have one."""

    STUDENT_ID_MAX_LEN = 20
    FACULTY_MAX_LEN = 100
    MIN_YEAR = 1
    MAX_YEAR = 4

    user = OneToOneField(
        to=User,
        on_delete=CASCADE,
        related_name="student_profile",
    )
    student_id = CharField(
        verbose_name=_("student ID"),
        max_length=STUDENT_ID_MAX_LEN,
        unique=True,
    )
    faculty = CharField(
        verbose_name=_("faculty"),
        max_length=FACULTY_MAX_LEN,
    )
    year_of_study = PositiveSmallIntegerField(
        verbose_name=_("year of study"),
        validators=(MinValueValidator(MIN_YEAR), MaxValueValidator(MAX_YEAR)),
    )

    class Meta:
        """Meta data of the table."""

        verbose_name = _("Student profile")
        verbose_name_plural = _("Student profiles")

    def clean(self) -> None:
        super().clean()
        if self.user_id and self.user.role != User.Role.STUDENT:
            raise ValidationError(
                {"user": _("Only users with the student role can have a student profile.")}
            )

    def __str__(self) -> str:
        return f"{self.student_id} - {self.user.full_name}"


class Notification(AbstractBaseModel):
    """In-app notification. Created together with the email by the notify() helper."""

    TITLE_MAX_LEN = 200
    KIND_MAX_LEN = 20

    class Kind(TextChoices):
        """Which app the notification comes from."""

        SYSTEM = "system", _("System")
        EVENTS = "events", _("Events")
        CLUBS = "clubs", _("Clubs")
        LIBRARY = "library", _("Library")
        TUTORING = "tutoring", _("Tutoring")

    user = ForeignKey(
        to=User,
        on_delete=CASCADE,
        related_name="notifications",
    )
    kind = CharField(
        verbose_name=_("kind"),
        max_length=KIND_MAX_LEN,
        choices=Kind.choices,
        default=Kind.SYSTEM,
    )
    title = CharField(
        verbose_name=_("title"),
        max_length=TITLE_MAX_LEN,
    )
    body = TextField(
        verbose_name=_("body"),
        blank=True,
    )
    # None means unread
    read_at = DateTimeField(
        verbose_name=_("read at"),
        null=True,
        blank=True,
    )

    class Meta:
        """Meta data of the table."""

        ordering = ("-created_at",)
        indexes = [Index(fields=("user", "read_at"))]
        verbose_name = _("Notification")
        verbose_name_plural = _("Notifications")

    @property
    def is_read(self) -> bool:
        return self.read_at is not None

    def mark_read(self) -> None:
        if self.read_at is None:
            self.read_at = timezone.now()
            self.save(update_fields=["read_at", "updated_at"])

    def __str__(self) -> str:
        return f"{self.user} - {self.title}"


class NotificationDelivery(AbstractBaseModel):
    """Durable email outbox; unique keys make producer retries idempotent."""

    notification = OneToOneField(Notification, on_delete=CASCADE, related_name="delivery")
    dedup_key = CharField(max_length=255, unique=True, null=True, editable=False)
    recipient = EmailField()
    sent_at = DateTimeField(null=True, editable=False)
