from django.db import transaction
from django.db.models import Count, IntegerField, OuterRef, Prefetch, QuerySet, Subquery
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404
from django.utils import timezone, translation
from django.utils.translation import gettext_lazy as _
from drf_spectacular.utils import (
    OpenApiExample,
    extend_schema,
    extend_schema_view,
)
from rest_framework import mixins, status
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, BasePermission, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.serializers import Serializer
from rest_framework.viewsets import GenericViewSet
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from rest_framework_simplejwt.tokens import AccessToken

from apps.abstracts.middleware import SOURCE_QUERY, normalize_language
from apps.abstracts.permissions import IsAdminRole, is_admin
from apps.abstracts.ratelimit import RateLimitExceeded, rate_limit
from apps.abstracts.viewsets import SoftDeleteModelViewSet
from apps.clubs.models import Membership
from apps.events.models import EventRegistration
from apps.users.authentication import CampusJWTAuthentication
from apps.users.cache import (
    OtpResult,
    blacklist_jti,
    check_otp,
    issue_password_reset_token,
    start_otp_cooldown,
    use_password_reset_token,
)
from apps.users.filters import NotificationFilterSet, StudentProfileFilterSet, UserFilterSet
from apps.users.models import Notification, StudentProfile, User
from apps.users.permissions import IsNotificationOwner, IsProfileOwnerOrAdmin, IsSelfOrAdmin
from apps.users.serializers import (
    AdminUserCreateSerializer,
    AdminUserUpdateSerializer,
    ChangePasswordSerializer,
    DeactivateSerializer,
    DetailSerializer,
    EmailSerializer,
    LoginSerializer,
    LogoutSerializer,
    MarkAllReadSerializer,
    MeUpdateSerializer,
    NotificationSerializer,
    PasswordResetConfirmSerializer,
    RefreshSerializer,
    RegisterSerializer,
    SetLanguageSerializer,
    StudentProfileCreateSerializer,
    StudentProfileDetailSerializer,
    StudentProfileListSerializer,
    StudentProfileUpdateSerializer,
    TokenPairResponseSerializer,
    TokenRefreshResponseSerializer,
    UnreadCountSerializer,
    UserDetailSerializer,
    UserListSerializer,
    UserSerializer,
    VerifyOtpSerializer,
)
from apps.users.tasks import send_otp_email, send_password_reset_email, send_welcome_notification
from apps.users.tokens import CampusRefreshToken


AUTH_EXAMPLE_EMAIL = "aru.sadykova@kbtu.kz"
AUTH_EXAMPLE_PASSWORD = "Campus-Hub-2026!"


def detail_response(message: str, status_code: int = status.HTTP_200_OK) -> Response:
    return Response({"detail": message}, status=status_code)


OTP_ERRORS = {
    OtpResult.WRONG: (_("Wrong code. Check the email and try again."), "otp_wrong"),
    OtpResult.EXPIRED: (
        _("The code has expired or was never sent. Request a new one."),
        "otp_expired",
    ),
    OtpResult.LOCKED: (_("Too many wrong codes. Request a new one."), "otp_locked"),
}


class AuthViewSet(GenericViewSet):

    permission_classes = (AllowAny,)
    authentication_classes = ()
    serializer_classes = {
        "register": RegisterSerializer,
        "login": LoginSerializer,
        "refresh": RefreshSerializer,
        "logout": LogoutSerializer,
        "verify_otp": VerifyOtpSerializer,
        "resend_otp": EmailSerializer,
        "password_reset_request": EmailSerializer,
        "password_reset_confirm": PasswordResetConfirmSerializer,
    }

    def get_authenticate_header(self, request: Request) -> str:

        return 'Bearer realm="api"'

    def get_serializer_class(self) -> type[Serializer]:
        return self.serializer_classes.get(self.action, EmailSerializer)

    def initial(self, request: Request, *args: object, **kwargs: object) -> None:
        """register answers in the language the new user picked in the form.

        The other auth endpoints keep the request language (?lang= or
        Accept-Language): switching to the account's language there would tell
        a stranger whether an email is registered.
        """
        super().initial(request, *args, **kwargs)
        if self.action != "register" or getattr(request, "language_source", None) == SOURCE_QUERY:
            return
        chosen = request.data.get("preferred_language") if hasattr(request.data, "get") else None
        language = normalize_language(chosen if isinstance(chosen, str) else None)
        if language:
            translation.activate(language)
            request.LANGUAGE_CODE = language

    def finalize_response(
        self, request: Request, response: Response, *args: object, **kwargs: object
    ) -> Response:
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Content-Language"] = translation.get_language()
        return response

    @extend_schema(
        responses={status.HTTP_201_CREATED: UserSerializer},
        examples=[
            OpenApiExample(
                "Student",
                request_only=True,
                value={
                    "email": AUTH_EXAMPLE_EMAIL,
                    "first_name": "Aru",
                    "last_name": "Sadykova",
                    "role": "student",
                    "preferred_language": "ru",
                    "password": AUTH_EXAMPLE_PASSWORD,
                    "password_confirm": AUTH_EXAMPLE_PASSWORD,
                },
            )
        ],
    )
    @action(detail=False, methods=["post"])
    @rate_limit("ip", "5/m")
    def register(self, request: Request) -> Response:

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        # resend_otp waits 60 s after this email
        start_otp_cooldown(user.email)
        transaction.on_commit(lambda: send_otp_email.delay(user.pk))
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)

    @extend_schema(
        responses={status.HTTP_200_OK: TokenPairResponseSerializer},
        examples=[
            OpenApiExample(
                "Login",
                request_only=True,
                value={"email": AUTH_EXAMPLE_EMAIL, "password": AUTH_EXAMPLE_PASSWORD},
            )
        ],
    )
    @action(detail=False, methods=["post"])
    @rate_limit("ip", "10/m")
    def login(self, request: Request) -> Response:

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(serializer.validated_data, status=status.HTTP_200_OK)

    @extend_schema(responses={status.HTTP_200_OK: TokenRefreshResponseSerializer})
    @action(detail=False, methods=["post"])
    def refresh(self, request: Request) -> Response:

        serializer = self.get_serializer(data=request.data)
        try:
            serializer.is_valid(raise_exception=True)
        except TokenError as error:
            raise InvalidToken(error.args[0]) from error
        return Response(serializer.validated_data, status=status.HTTP_200_OK)

    @extend_schema(responses={status.HTTP_204_NO_CONTENT: None})
    @action(detail=False, methods=["post"])
    def logout(self, request: Request) -> Response:
        """Revoke the refresh token from the body and, when the request carries one,
        the Bearer access token too. Both stay in the Redis blacklist until they expire."""
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            token = CampusRefreshToken(serializer.validated_data["refresh"])
        except TokenError as error:
            raise InvalidToken(error.args[0]) from error
        token.blacklist()
        self._revoke_bearer_access_token(request)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @staticmethod
    def _revoke_bearer_access_token(request: Request) -> None:
        # AuthViewSet has no authentication (an expired token must not block login),
        # so read the Bearer header here. A broken or expired token is already dead.
        auth = CampusJWTAuthentication()
        header = auth.get_header(request)
        raw_token = auth.get_raw_token(header) if header else None
        if raw_token is None:
            return
        try:
            access = AccessToken(raw_token)
        except TokenError:
            return
        blacklist_jti(access["jti"], access["exp"])

    @extend_schema(
        responses={status.HTTP_200_OK: DetailSerializer},
        examples=[
            OpenApiExample(
                "Code from the email",
                request_only=True,
                value={"email": AUTH_EXAMPLE_EMAIL, "code": "482913"},
            )
        ],
    )
    @action(detail=False, methods=["post"], url_path="verify-otp")
    @rate_limit("ip", "5/m")
    def verify_otp(self, request: Request) -> Response:

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"]

        user = User.objects.active().filter(email__iexact=email).first()
        if user is not None and user.is_email_verified:
            return detail_response(_("Your email is already confirmed. You can log in."))

        result = check_otp(email, serializer.validated_data["code"])
        if user is None or result is not OtpResult.OK:
            message, code = OTP_ERRORS[result if user is not None else OtpResult.EXPIRED]
            raise ValidationError({"code": [message]}, code=code)

        user.is_email_verified = True
        user.save(update_fields=["is_email_verified", "updated_at"])
        user_id = user.pk
        transaction.on_commit(lambda: send_welcome_notification.delay(user_id))
        return detail_response(_("Your email is confirmed. You can log in now."))

    @extend_schema(responses={status.HTTP_200_OK: DetailSerializer})
    @action(detail=False, methods=["post"], url_path="resend-otp")
    @rate_limit("ip", "3/m")
    def resend_otp(self, request: Request) -> Response:
        """Email a new code. Once per 60 s per email (429 with Retry-After otherwise).

        The answer is the same whether the account exists or not, so nobody can
        check which emails are registered.
        """
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"]

        wait = start_otp_cooldown(email)
        if wait:
            raise RateLimitExceeded(wait=wait)
        user = (
            User.objects.active()
            .filter(email__iexact=email, is_active=True, is_email_verified=False)
            .first()
        )
        if user is not None:
            transaction.on_commit(lambda: send_otp_email.delay(user.pk))
        return detail_response(
            _("If this email is registered and not confirmed yet, we sent a new code.")
        )

    @extend_schema(responses={status.HTTP_200_OK: DetailSerializer})
    @action(detail=False, methods=["post"], url_path="password-reset-request")
    @rate_limit("ip", "3/m")
    def password_reset_request(self, request: Request) -> Response:

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = (
            User.objects.active()
            .filter(email__iexact=serializer.validated_data["email"], is_active=True)
            .first()
        )
        if user is not None:
            token = issue_password_reset_token(user.pk)
            transaction.on_commit(lambda: send_password_reset_email.delay(user.pk, token))
        return detail_response(
            _("If this email is registered, we sent instructions to reset the password.")
        )

    @extend_schema(responses={status.HTTP_200_OK: DetailSerializer})
    @action(detail=False, methods=["post"], url_path="password-reset-confirm")
    @rate_limit("ip", "5/m")
    def password_reset_confirm(self, request: Request) -> Response:

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user_id = use_password_reset_token(serializer.validated_data["token"])
        user = (
            User.objects.active().filter(pk=user_id, is_active=True).first()
            if user_id is not None
            else None
        )
        if user is None:
            raise ValidationError(
                {"token": [_("The reset token is invalid or has expired. Request a new one.")]},
                code="reset_token_invalid",
            )
        user.set_password(serializer.validated_data["new_password"])
        user.save(update_fields=["password", "updated_at"])
        return detail_response(_("Your password has been changed. You can log in now."))


def count_per_user(rows: QuerySet, user_field: str) -> Coalesce:
    """Number of `rows` that belong to the user, as a subquery for annotate().

    Three plain Count()s would join memberships x registrations x notifications in
    one query: 10 clubs, 20 events and 200 notifications = 40,000 joined rows for
    one user. A subquery per count reads only its own table.
    """
    counted = (
        rows.filter(**{user_field: OuterRef("pk")})
        .order_by()
        .values(user_field)
        .annotate(total=Count("pk"))
        .values("total")
    )
    return Coalesce(Subquery(counted, output_field=IntegerField()), 0)


@extend_schema_view(
    list=extend_schema(summary="All users (admin)"),
    create=extend_schema(summary="Create a user (admin)"),
    retrieve=extend_schema(summary="One user (yourself, or anyone for an admin)"),
    update=extend_schema(summary="Edit a user (admin)"),
    partial_update=extend_schema(summary="Edit a user (admin)"),
    destroy=extend_schema(summary="Delete = soft delete + deactivate (admin)"),
)
class UserViewSet(SoftDeleteModelViewSet):
    """Accounts: admins manage everyone, a regular user sees only their own."""

    queryset = User.objects.order_by("id")
    lookup_value_regex = r"\d+"
    serializer_classes = {
        "list": UserListSerializer,
        "retrieve": UserDetailSerializer,
        "create": AdminUserCreateSerializer,
        "update": AdminUserUpdateSerializer,
        "partial_update": AdminUserUpdateSerializer,
        "me": UserDetailSerializer,
        "update_me": MeUpdateSerializer,
        "set_language": SetLanguageSerializer,
        "change_password": ChangePasswordSerializer,
        "deactivate": DeactivateSerializer,
    }
    serializer_class = UserDetailSerializer
    filterset_class = UserFilterSet
    search_fields = ("email", "first_name", "last_name")
    ordering_fields = ("id", "email", "created_at")

    ADMIN_ACTIONS = ("list", "create", "update", "partial_update", "destroy")
    OWN_ACCOUNT_ACTIONS = ("me", "update_me", "set_language", "change_password", "deactivate")

    def get_permissions(self) -> list[BasePermission]:
        if self.action in self.ADMIN_ACTIONS:
            return [IsAdminRole()]
        if self.action in self.OWN_ACCOUNT_ACTIONS:
            return [IsAuthenticated()]
        return [IsSelfOrAdmin()]

    def get_queryset(self) -> QuerySet[User]:
        queryset = super().get_queryset()
        if not is_admin(self.request.user):
            # Other people's accounts don't exist for a regular user: 404, not 403.
            queryset = queryset.filter(pk=self.request.user.pk)
        if self.action == "list":
            return queryset
        # What UserDetailSerializer shows: the profile (a deleted one stays hidden)
        # and the counts.
        return queryset.prefetch_related(
            Prefetch("student_profile", queryset=StudentProfile.objects.active())
        ).annotate(
            clubs_count=count_per_user(
                Membership.objects.active().filter(
                    status=Membership.Status.APPROVED, club__deleted_at__isnull=True
                ),
                "user",
            ),
            registrations_count=count_per_user(
                EventRegistration.objects.active().filter(event__deleted_at__isnull=True),
                "student",
            ),
            unread_notifications=count_per_user(
                Notification.objects.active().filter(read_at__isnull=True), "user"
            ),
        )

    def get_read_instance(self, instance: User) -> User:
        """request.user has no counts, so the answer is always read through
        get_queryset()."""
        return get_object_or_404(self.get_queryset(), pk=instance.pk)

    def perform_destroy(self, instance: User) -> None:
        if instance.pk == self.request.user.pk:
            raise ValidationError(
                _("You can't delete your own account here. Use deactivate."),
                code="cannot_delete_self",
            )
        instance.soft_delete()

    @extend_schema(summary="Your own account", responses=UserDetailSerializer)
    @action(detail=False, methods=["get"])
    def me(self, request: Request) -> Response:
        return self.read_response(request.user)

    @extend_schema(
        summary="Edit your name or language",
        request=MeUpdateSerializer,
        responses=UserDetailSerializer,
    )
    @me.mapping.patch
    def update_me(self, request: Request) -> Response:
        serializer = self.get_serializer(request.user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return self.read_response(request.user)

    @extend_schema(
        responses=UserDetailSerializer,
        examples=[OpenApiExample("Kazakh", request_only=True, value={"language": "kk"})],
    )
    @action(detail=False, methods=["post"], url_path="set-language")
    def set_language(self, request: Request) -> Response:

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        language = serializer.validated_data["language"]

        user = request.user
        user.preferred_language = language
        # post_save (apps/users/signals.py) deletes the cached language in Redis
        user.save(update_fields=["preferred_language", "updated_at"])

        # answer in the new language right away (labels like role_display)
        with translation.override(language):
            response = self.read_response(user)
        response["Content-Language"] = language
        return response

    @extend_schema(responses=DetailSerializer)
    @action(detail=False, methods=["post"], url_path="change-password")
    @rate_limit("user", "5/m")
    def change_password(self, request: Request) -> Response:
        """Current password + new password twice."""
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        request.user.set_password(serializer.validated_data["new_password"])
        request.user.save(update_fields=["password", "updated_at"])
        return detail_response(_("Your password has been changed."))

    @extend_schema(responses={status.HTTP_204_NO_CONTENT: None})
    @action(detail=False, methods=["post"])
    @rate_limit("user", "5/m")
    def deactivate(self, request: Request) -> Response:

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        request.user.soft_delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class StudentProfileViewSet(SoftDeleteModelViewSet):
    """Student profiles: a student works with their own, admins with all of them."""

    queryset = StudentProfile.objects.select_related("user").order_by("id")
    serializer_classes = {
        "list": StudentProfileListSerializer,
        "retrieve": StudentProfileDetailSerializer,
        "create": StudentProfileCreateSerializer,
        "update": StudentProfileUpdateSerializer,
        "partial_update": StudentProfileUpdateSerializer,
    }
    serializer_class = StudentProfileDetailSerializer
    permission_classes = (IsProfileOwnerOrAdmin,)
    filterset_class = StudentProfileFilterSet
    search_fields = ("student_id", "user__email", "user__first_name", "user__last_name")
    ordering_fields = ("id", "student_id", "faculty", "year_of_study", "created_at")

    def get_queryset(self) -> QuerySet[StudentProfile]:
        if getattr(self, "swagger_fake_view", False):
            return StudentProfile.objects.none()
        queryset = super().get_queryset()
        if not is_admin(self.request.user):
            queryset = queryset.filter(user=self.request.user)
        return queryset


class NotificationViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.DestroyModelMixin,
    GenericViewSet,
):
    """Your own notifications. Nobody else sees them, admins included."""

    serializer_class = NotificationSerializer
    permission_classes = (IsNotificationOwner,)
    filterset_class = NotificationFilterSet
    search_fields = ("title", "body")
    ordering_fields = ("id", "kind", "read_at", "created_at")

    def get_queryset(self) -> QuerySet[Notification]:
        if getattr(self, "swagger_fake_view", False):
            return Notification.objects.none()
        return Notification.objects.active().filter(user=self.request.user)

    def perform_destroy(self, instance: Notification) -> None:
        instance.soft_delete()

    @extend_schema(request=None, responses=NotificationSerializer)
    @action(detail=True, methods=["post"], url_path="mark-read")
    def mark_read(self, request: Request, pk: str | None = None) -> Response:
        notification = self.get_object()
        notification.mark_read()
        return Response(self.get_serializer(notification).data)

    @extend_schema(request=None, responses=MarkAllReadSerializer)
    @action(detail=False, methods=["post"], url_path="mark-all-read")
    def mark_all_read(self, request: Request) -> Response:
        now = timezone.now()
        unread = self.get_queryset().filter(read_at__isnull=True)
        marked = unread.update(read_at=now, updated_at=now)
        return Response({"marked": marked})

    @extend_schema(responses=UnreadCountSerializer)
    @action(detail=False, methods=["get"], url_path="unread-count")
    def unread_count(self, request: Request) -> Response:
        return Response({"unread": self.get_queryset().filter(read_at__isnull=True).count()})
