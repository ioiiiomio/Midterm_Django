from django.contrib.auth import login
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import QuerySet
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.urls import reverse_lazy
from django.views.generic import CreateView, TemplateView, UpdateView
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.serializers import Serializer
from rest_framework.viewsets import GenericViewSet
from rest_framework_simplejwt.serializers import TokenRefreshSerializer

from apps.users.forms import ProfileForm, RegisterForm
from apps.users.models import User
from apps.users.serializers import (
    LoginSerializer,
    RegisterSerializer,
    TokenPairResponseSerializer,
    UserSerializer,
)


class RegisterView(CreateView):
    """Registration page. After sign up the user is logged in."""

    form_class = RegisterForm
    template_name = "users/register.html"
    success_url = reverse_lazy("home")

    def form_valid(self, form: RegisterForm) -> HttpResponse:
        """Save the new user and log them in."""
        response = super().form_valid(form)
        login(self.request, self.object)
        return response


class ProfileView(LoginRequiredMixin, TemplateView):
    """Shows the logged in user's profile."""

    template_name = "users/profile.html"


class ProfileEditView(LoginRequiredMixin, UpdateView):
    """Edit the logged in user's profile."""

    form_class = ProfileForm
    template_name = "users/profile_edit.html"
    success_url = reverse_lazy("users:profile")

    def get_object(self, queryset: QuerySet | None = None) -> User:
        """Always edit the current user, never someone else."""
        return self.request.user


def home(request: HttpRequest) -> HttpResponse:
    """Main page."""
    return render(request, "home.html")


# ---------------------------------------------------------------------------
# API (endterm). The template views above are kept until the team decides
# whether they stay; new code goes below as ViewSets only.
# ---------------------------------------------------------------------------


class AuthViewSet(GenericViewSet):
    """Register, log in and refresh tokens.

    authentication_classes is empty on purpose: a client that still sends an
    expired token must be able to log in again instead of getting 401.
    """

    permission_classes = (AllowAny,)
    authentication_classes = ()

    def get_authenticate_header(self, request: Request) -> str:
        """Wrong credentials -> 401 (not 403), even with no authentication classes."""
        return 'Bearer realm="api"'

    def get_serializer_class(self) -> type[Serializer]:
        if self.action == "register":
            return RegisterSerializer
        if self.action == "login":
            return LoginSerializer
        return TokenRefreshSerializer

    @extend_schema(responses={status.HTTP_201_CREATED: UserSerializer})
    @action(detail=False, methods=["post"])
    def register(self, request: Request) -> Response:
        """Create a student or tutor account."""
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)

    @extend_schema(responses={status.HTTP_200_OK: TokenPairResponseSerializer})
    @action(detail=False, methods=["post"])
    def login(self, request: Request) -> Response:
        """Email + password -> access token (15 min) and refresh token (7 days)."""
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(serializer.validated_data, status=status.HTTP_200_OK)

    @action(detail=False, methods=["post"])
    def refresh(self, request: Request) -> Response:
        """Refresh token -> new access token and a new (rotated) refresh token."""
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(serializer.validated_data, status=status.HTTP_200_OK)


class UserViewSet(GenericViewSet):
    """Users. Sprint 1 turns this into full CRUD (admin) plus account actions."""

    queryset = User.objects.active()
    serializer_class = UserSerializer
    lookup_value_regex = r"\d+"

    @action(detail=False, methods=["get"])
    def me(self, request: Request) -> Response:
        """The logged in user's data."""
        return Response(self.get_serializer(request.user).data)
