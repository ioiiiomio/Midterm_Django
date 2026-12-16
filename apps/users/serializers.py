from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework_simplejwt.serializers import (
    TokenObtainPairSerializer,
    TokenRefreshSerializer,
)

from apps.abstracts.permissions import is_admin
from apps.users.models import Notification, StudentProfile, User, validate_student_id
from apps.users.tokens import CampusRefreshToken


LANGUAGE_ALIASES = {"kz": User.Language.KK}


def check_password_rules(password: str, user: User | None, field: str) -> None:

    try:
        validate_password(password, user=user)
    except DjangoValidationError as error:
        raise serializers.ValidationError({field: list(error.messages)}) from error


def check_new_password(attrs: dict[str, object], user: User | None) -> None:

    if attrs["new_password"] != attrs.pop("new_password_confirm"):
        raise serializers.ValidationError(
            {"new_password_confirm": _("The two passwords do not match.")}
        )
    check_password_rules(attrs["new_password"], user, "new_password")


class PasswordField(serializers.CharField):
    def __init__(self, **kwargs: object) -> None:
        kwargs.setdefault("write_only", True)
        kwargs.setdefault("trim_whitespace", False)
        kwargs.setdefault("style", {"input_type": "password"})
        super().__init__(**kwargs)


# users: read
class UserSerializer(serializers.ModelSerializer):
    """The account itself, without counts. Answer of register and login."""

    full_name = serializers.CharField(read_only=True)
    role_display = serializers.CharField(source="get_role_display", read_only=True)

    class Meta:
        model = User
        fields = (
            "id",
            "email",
            "first_name",
            "last_name",
            "full_name",
            "role",
            "role_display",
            "preferred_language",
            "is_email_verified",
            "created_at",
        )
        read_only_fields = fields


class UserShortSerializer(serializers.ModelSerializer):
    """A user nested inside another object."""

    class Meta:
        model = User
        fields = ("id", "full_name", "email")
        read_only_fields = fields


class NestedStudentProfileSerializer(serializers.ModelSerializer):
    """Student profile inside its user, so no `user` field here."""

    class Meta:
        model = StudentProfile
        fields = ("id", "student_id", "faculty", "year_of_study")
        read_only_fields = fields


class UserListSerializer(UserSerializer):
    """Row of the admin user list."""

    class Meta(UserSerializer.Meta):
        fields = (*UserSerializer.Meta.fields, "is_active")
        read_only_fields = fields


class UserDetailSerializer(UserListSerializer):
    """One user: GET /<id>/ and /me/, and the answer to every write on a user.

    The profile is prefetched and the counts are annotated in
    UserViewSet.get_queryset(), so nothing here runs a query of its own.
    """

    # null for tutors, admins and students who haven't filled it in yet
    student_profile = NestedStudentProfileSerializer(read_only=True, allow_null=True)
    clubs_count = serializers.IntegerField(read_only=True)
    registrations_count = serializers.IntegerField(read_only=True)
    unread_notifications = serializers.IntegerField(read_only=True)

    class Meta(UserListSerializer.Meta):
        fields = (
            *UserListSerializer.Meta.fields,
            "updated_at",
            "student_profile",
            "clubs_count",
            "registrations_count",
            "unread_notifications",
        )
        read_only_fields = fields


# users: write
class MeUpdateSerializer(serializers.ModelSerializer):
    """Body of PATCH /me/. Email and role are not here, so they can't be changed."""

    class Meta:
        model = User
        fields = ("first_name", "last_name", "preferred_language")


class AdminUserCreateSerializer(serializers.ModelSerializer):
    """Body of POST /users/ (admins only)."""

    password = PasswordField()

    class Meta:
        model = User
        fields = (
            "email",
            "first_name",
            "last_name",
            "role",
            "preferred_language",
            "is_email_verified",
            "is_active",
            "password",
        )

    def validate_email(self, value: str) -> str:
        email = value.lower()
        others = User.objects.filter(email__iexact=email)
        if self.instance is not None:
            others = others.exclude(pk=self.instance.pk)
        if others.exists():
            raise serializers.ValidationError(_("A user with this email already exists."))
        return email

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        if "password" in attrs:
            check_password_rules(attrs["password"], self.instance, "password")
        return attrs

    def create(self, validated_data: dict[str, object]) -> User:
        password = validated_data.pop("password")
        return User.objects.create_user(password=password, **validated_data)


class AdminUserUpdateSerializer(AdminUserCreateSerializer):
    """Body of PUT / PATCH /users/<id>/ (admins only). No password = keep the old one."""

    password = PasswordField(required=False)

    def update(self, instance: User, validated_data: dict[str, object]) -> User:
        password = validated_data.pop("password", None)
        user = super().update(instance, validated_data)
        if password:
            user.set_password(password)
            user.save(update_fields=["password", "updated_at"])
        return user


class LanguageField(serializers.ChoiceField):

    def __init__(self, **kwargs: object) -> None:
        super().__init__(choices=User.Language.choices, **kwargs)

    def to_internal_value(self, data: object) -> str:
        if isinstance(data, str):
            data = LANGUAGE_ALIASES.get(data.strip().lower(), data.strip().lower())
        return super().to_internal_value(data)


class SetLanguageSerializer(serializers.Serializer):
    language = LanguageField()


class ChangePasswordSerializer(serializers.Serializer):
    old_password = PasswordField()
    new_password = PasswordField()
    new_password_confirm = PasswordField()

    def validate_old_password(self, value: str) -> str:
        if not self.context["request"].user.check_password(value):
            raise serializers.ValidationError(_("The current password is wrong."))
        return value

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        check_new_password(attrs, self.context["request"].user)
        return attrs


class DeactivateSerializer(serializers.Serializer):
    password = PasswordField(help_text=_("Your password, to confirm."))

    def validate_password(self, value: str) -> str:
        if not self.context["request"].user.check_password(value):
            raise serializers.ValidationError(_("The password is wrong."))
        return value


# auth
class RegisterSerializer(serializers.ModelSerializer):

    SELF_REGISTER_ROLES = (
        (User.Role.STUDENT, User.Role.STUDENT.label),
        (User.Role.TUTOR, User.Role.TUTOR.label),
    )

    role = serializers.ChoiceField(choices=SELF_REGISTER_ROLES, default=User.Role.STUDENT)
    preferred_language = LanguageField(default=User.Language.EN)
    password = PasswordField()
    password_confirm = PasswordField()

    class Meta:
        model = User
        fields = (
            "email",
            "first_name",
            "last_name",
            "role",
            "preferred_language",
            "password",
            "password_confirm",
        )

    def validate_email(self, value: str) -> str:
        email = value.lower()
        if User.objects.filter(email__iexact=email).exists():
            raise serializers.ValidationError(_("A user with this email already exists."))
        return email

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        if attrs["password"] != attrs.pop("password_confirm"):
            raise serializers.ValidationError(
                {"password_confirm": _("The two passwords do not match.")}
            )
        candidate = User(**{key: value for key, value in attrs.items() if key != "password"})
        validate_password(attrs["password"], user=candidate)
        return attrs

    def create(self, validated_data: dict[str, object]) -> User:
        password = validated_data.pop("password")
        return User.objects.create_user(password=password, **validated_data)


class LoginSerializer(TokenObtainPairSerializer):

    # atomic: super() saves last_login; a refused login must not keep it, or
    # purge_unverified_users would never delete the account
    @transaction.atomic
    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        data = super().validate(attrs)
        if not (self.user.is_email_verified or self.user.is_superuser):
            raise PermissionDenied(
                detail=_("Confirm your email first: enter the code we sent you."),
                code="email_not_verified",
            )
        data["user"] = UserSerializer(self.user).data
        return data


class RefreshSerializer(TokenRefreshSerializer):

    token_class = CampusRefreshToken


class LogoutSerializer(serializers.Serializer):
    refresh = serializers.CharField()


class EmailSerializer(serializers.Serializer):
    email = serializers.EmailField()

    def validate_email(self, value: str) -> str:
        return value.lower()


class VerifyOtpSerializer(EmailSerializer):
    code = serializers.RegexField(
        r"^\d{6}$",
        error_messages={"invalid": _("The code is 6 digits.")},
    )


class PasswordResetConfirmSerializer(serializers.Serializer):
    token = serializers.CharField()
    new_password = PasswordField()
    new_password_confirm = PasswordField()

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        check_new_password(attrs, user=None)
        return attrs


class TokenPairResponseSerializer(serializers.Serializer):

    access = serializers.CharField()
    refresh = serializers.CharField()
    user = UserSerializer()


class TokenRefreshResponseSerializer(serializers.Serializer):

    access = serializers.CharField()
    refresh = serializers.CharField()


class DetailSerializer(serializers.Serializer):

    detail = serializers.CharField()


# student profiles: read
class StudentProfileListSerializer(serializers.ModelSerializer):
    """Row of the profile list. `user` comes with the same query (select_related)."""

    user = UserShortSerializer(read_only=True)

    class Meta:
        model = StudentProfile
        fields = ("id", "user", "student_id", "faculty", "year_of_study")
        read_only_fields = fields


class StudentProfileDetailSerializer(StudentProfileListSerializer):
    """One profile, also the answer to create and update."""

    class Meta(StudentProfileListSerializer.Meta):
        fields = (*StudentProfileListSerializer.Meta.fields, "created_at", "updated_at")
        read_only_fields = fields


# student profiles: write
def check_student_id_is_free(student_id: str, own_profile: StudentProfile | None) -> None:
    """Deleted profiles count too: the column is unique in the database."""
    taken = StudentProfile.objects.filter(student_id=student_id)
    if own_profile is not None:
        taken = taken.exclude(pk=own_profile.pk)
    if taken.exists():
        raise serializers.ValidationError(
            {"student_id": _("A profile with this student ID already exists.")}
        )


class StudentProfileUpdateSerializer(serializers.ModelSerializer):
    """Body of PUT / PATCH. No `user`: a profile can't be moved to someone else."""

    # declared here, so the model's validator has to be passed by hand
    student_id = serializers.CharField(
        max_length=StudentProfile.STUDENT_ID_MAX_LEN, validators=(validate_student_id,)
    )

    class Meta:
        model = StudentProfile
        fields = ("student_id", "faculty", "year_of_study")

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        if "student_id" in attrs:
            check_student_id_is_free(attrs["student_id"], self.instance)
        return attrs


class StudentProfileCreateSerializer(StudentProfileUpdateSerializer):
    """Body of POST. Creating again after a delete brings the old row back."""

    user = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.active().filter(role=User.Role.STUDENT),
        required=False,
        help_text=_("Admins only. A student always gets their own profile."),
    )

    class Meta(StudentProfileUpdateSerializer.Meta):
        fields = ("user", *StudentProfileUpdateSerializer.Meta.fields)

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        author = self.context["request"].user
        if not is_admin(author):
            attrs["user"] = author
        user = attrs.get("user")
        if user is None:
            raise serializers.ValidationError({"user": _("This field is required.")})
        if user.role != User.Role.STUDENT:
            raise serializers.ValidationError(
                {"user": _("Only users with the student role can have a student profile.")}
            )
        if StudentProfile.objects.active().filter(user=user).exists():
            raise serializers.ValidationError({"user": _("This student already has a profile.")})

        self._old_profile = StudentProfile.objects.deleted().filter(user=user).first()
        check_student_id_is_free(attrs["student_id"], self._old_profile)
        return attrs

    def create(self, validated_data: dict[str, object]) -> StudentProfile:

        old = self._old_profile
        if old is None:
            return super().create(validated_data)
        for field, value in validated_data.items():
            setattr(old, field, value)
        old.deleted_at = None
        old.save()
        return old


# notifications
class NotificationSerializer(serializers.ModelSerializer):
    """Read only: notifications are created by notify(), never through the API."""

    kind_display = serializers.CharField(source="get_kind_display", read_only=True)
    is_read = serializers.BooleanField(read_only=True)

    class Meta:
        model = Notification
        fields = (
            "id",
            "kind",
            "kind_display",
            "title",
            "body",
            "is_read",
            "read_at",
            "created_at",
        )
        read_only_fields = fields


class UnreadCountSerializer(serializers.Serializer):
    unread = serializers.IntegerField()


class MarkAllReadSerializer(serializers.Serializer):
    marked = serializers.IntegerField()
