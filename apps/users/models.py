from typing import Any

from django.contrib.auth.models import (
    AbstractBaseUser,
    BaseUserManager,
    PermissionsMixin,
)
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db.models import (
    CASCADE,
    BooleanField,
    CharField,
    CheckConstraint,
    DateTimeField,
    EmailField,
    ForeignKey,
    Index,
    OneToOneField,
    PositiveSmallIntegerField,
    Q,
    TextChoices,
    TextField,
    UniqueConstraint,
)
from django.db.models.functions import Upper
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.abstracts.models import AbstractBaseModel, ActiveQuerySet


class UserQuerySet(ActiveQuerySet):
    """Deleting a user also blocks the login, the same way as User.soft_delete()."""

    def soft_delete(self) -> int:
        now = timezone.now()
        return self.update(is_active=False, deleted_at=now, updated_at=now)

    def restore(self) -> int:
        return self.update(is_active=True, deleted_at=None, updated_at=timezone.now())


class UserManager(BaseUserManager.from_queryset(UserQuerySet)):
    """Custom manager for User, uses email instead of username.

    Also has .active() / .deleted() / .soft_delete() / .restore() from UserQuerySet.
    """

    EMAIL_REQUIRED_MESSAGE = _("Email field is required.")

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
        verbose_name=_("email"),
        unique=True,
        help_text=_("Used to log in. Saved in lowercase."),
    )
    first_name = CharField(
        verbose_name=_("first name"),
        max_length=FIRST_NAME_MAX_LEN,
        help_text=_("Given name, shown to other users."),
    )
    last_name = CharField(
        verbose_name=_("last name"),
        max_length=LAST_NAME_MAX_LEN,
        help_text=_("Family name, shown to other users."),
    )
    role = CharField(
        verbose_name=_("role"),
        max_length=ROLE_MAX_LEN,
        choices=Role.choices,
        default=Role.STUDENT,
        help_text=_("Decides what the user can do in every app."),
    )
    is_active = BooleanField(
        verbose_name=_("active"),
        default=True,
        help_text=_("Turn off to block the login without deleting the account."),
    )
    is_staff = BooleanField(
        verbose_name=_("staff status"),
        default=False,
        help_text=_("Lets the user open this admin panel."),
    )
    preferred_language = CharField(
        verbose_name=_("preferred language"),
        max_length=LANGUAGE_MAX_LEN,
        choices=Language.choices,
        default=Language.EN,
        help_text=_("API answers and emails are sent in this language."),
    )
    is_email_verified = BooleanField(
        verbose_name=_("email verified"),
        default=False,
        help_text=_("Turned on when the user enters the code from the email. Needed to log in."),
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

        # id, not created_at: unique, so pages never repeat or skip a user
        ordering = ("id",)
        verbose_name = _("User")
        verbose_name_plural = _("Users")
        indexes = [
            # user list filters: ?role= and ?is_active=
            Index(fields=("role", "is_active"), name="users_user_role_active_idx"),
            # purge_unverified_users (nightly): only unconfirmed accounts are in this index
            Index(
                fields=("created_at",),
                condition=Q(is_email_verified=False),
                name="users_user_unverified_idx",
            ),
        ]
        constraints = [
            # Student@kbtu.kz and student@kbtu.kz are one account. Upper(), not Lower():
            # Postgres runs email__iexact as UPPER(email), so login uses this index too
            UniqueConstraint(
                Upper("email"),
                name="users_user_unique_email_ci",
                violation_error_message=_("A user with this email already exists."),
            ),
            CheckConstraint(
                # Meta can't see User.Role / User.Language, so the values are listed here
                condition=Q(role__in=["student", "tutor", "admin"]),
                name="users_user_valid_role",
            ),
            CheckConstraint(
                condition=Q(preferred_language__in=["en", "ru", "kk"]),
                name="users_user_valid_language",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        # the admin form doesn't go through create_user(), which lowercases the email
        self.email = self.email.lower()

    def __str__(self) -> str:
        return self.email

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}"


validate_student_id = RegexValidator(
    regex=r"^[0-9A-Za-z]+\Z",
    message=_("Use only Latin letters and digits, for example 24B030001."),
    code="invalid_student_id",
)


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
        verbose_name=_("user"),
        help_text=_("Account with the student role. One profile per student."),
    )
    student_id = CharField(
        verbose_name=_("student ID"),
        max_length=STUDENT_ID_MAX_LEN,
        unique=True,
        validators=(validate_student_id,),
        help_text=_("University ID, for example 24B030001."),
    )
    faculty = CharField(
        verbose_name=_("faculty"),
        max_length=FACULTY_MAX_LEN,
        help_text=_("School or faculty, for example School of IT and Engineering."),
    )
    year_of_study = PositiveSmallIntegerField(
        verbose_name=_("year of study"),
        validators=(MinValueValidator(MIN_YEAR), MaxValueValidator(MAX_YEAR)),
        help_text=_("From 1 to 4."),
    )

    class Meta:
        """Meta data of the table."""

        ordering = ("student_id",)
        verbose_name = _("Student profile")
        verbose_name_plural = _("Student profiles")
        indexes = [
            # list filters: ?faculty= and ?faculty=&year_of_study=
            Index(fields=("faculty", "year_of_study"), name="users_profile_faculty_year_idx"),
        ]
        constraints = [
            CheckConstraint(condition=~Q(student_id=""), name="users_profile_id_not_blank"),
            CheckConstraint(
                # same limits as MIN_YEAR / MAX_YEAR, which Meta can't see
                condition=Q(year_of_study__gte=1, year_of_study__lte=4),
                name="users_profile_valid_year",
            ),
        ]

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
        verbose_name=_("user"),
        help_text=_("Who receives the notification."),
    )
    kind = CharField(
        verbose_name=_("kind"),
        max_length=KIND_MAX_LEN,
        choices=Kind.choices,
        default=Kind.SYSTEM,
        help_text=_("App the notification comes from."),
    )
    title = CharField(
        verbose_name=_("title"),
        max_length=TITLE_MAX_LEN,
        help_text=_("Same text as the email subject."),
    )
    body = TextField(
        verbose_name=_("body"),
        blank=True,
        help_text=_("Full text, same as in the email."),
    )
    read_at = DateTimeField(
        verbose_name=_("read at"),
        null=True,
        blank=True,
        help_text=_("Empty while the notification is unread."),
    )

    class Meta:
        """Meta data of the table."""

        # "-id" breaks ties: notifications sent in one batch can share created_at
        ordering = ("-created_at", "-id")
        verbose_name = _("Notification")
        verbose_name_plural = _("Notifications")
        indexes = [
            # "my notifications", newest first
            Index(fields=("user", "-created_at"), name="users_notif_user_created_idx"),
            # ?unread=true, unread-count and mark-all-read
            Index(fields=("user", "read_at"), name="users_notif_user_read_idx"),
        ]
        constraints = [
            CheckConstraint(condition=~Q(title=""), name="users_notif_title_not_blank"),
            CheckConstraint(
                # Meta can't see Notification.Kind, so the values are listed here
                condition=Q(kind__in=["system", "events", "clubs", "library", "tutoring"]),
                name="users_notif_valid_kind",
            ),
        ]

    @property
    def is_read(self) -> bool:
        return self.read_at is not None

    def mark_read(self) -> None:
        if self.read_at is None:
            self.read_at = timezone.now()
            self.save(update_fields=["read_at", "updated_at"])

    def __str__(self) -> str:
        return f"{self.user} - {self.title}"
