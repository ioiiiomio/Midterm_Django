from typing import Any

from django.contrib.auth.password_validation import validate_password
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from apps.users.models import User


class UserSerializer(serializers.ModelSerializer):
    """Public data of a user, returned by login, register and /me."""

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


class RegisterSerializer(serializers.ModelSerializer):
    """Sign up. Same rules as the midterm RegisterForm: only student or tutor."""

    SELF_REGISTER_ROLES = (
        (User.Role.STUDENT, User.Role.STUDENT.label),
        (User.Role.TUTOR, User.Role.TUTOR.label),
    )

    role = serializers.ChoiceField(choices=SELF_REGISTER_ROLES, default=User.Role.STUDENT)
    password = serializers.CharField(write_only=True, style={"input_type": "password"})
    password_confirm = serializers.CharField(write_only=True, style={"input_type": "password"})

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

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if attrs["password"] != attrs.pop("password_confirm"):
            raise serializers.ValidationError(
                {"password_confirm": _("The two passwords do not match.")}
            )
        candidate = User(**{key: value for key, value in attrs.items() if key != "password"})
        validate_password(attrs["password"], user=candidate)
        return attrs

    def create(self, validated_data: dict[str, Any]) -> User:
        password = validated_data.pop("password")
        return User.objects.create_user(password=password, **validated_data)


class LoginSerializer(TokenObtainPairSerializer):
    """Email + password -> access and refresh tokens, plus the user's data."""

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        data = super().validate(attrs)
        data["user"] = UserSerializer(self.user).data
        return data


class TokenPairResponseSerializer(serializers.Serializer):
    """Only for the Swagger docs of login."""

    access = serializers.CharField()
    refresh = serializers.CharField()
    user = UserSerializer()
