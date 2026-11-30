from django.contrib.auth.models import AnonymousUser
from django.db.models import Model
from django.utils.translation import gettext_lazy as _
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView


ADMIN_ROLE = "admin"


def is_admin(user: AnonymousUser | Model | None) -> bool:
    """True for superusers and users with the admin role."""
    if user is None or not user.is_authenticated:
        return False
    return bool(user.is_superuser or getattr(user, "role", None) == ADMIN_ROLE)


class IsAdminRole(BasePermission):
    """Only admins (role admin or superuser). Use for admin-only writes in every app."""

    message = _("Only administrators can do this.")

    def has_permission(self, request: Request, view: APIView) -> bool:
        return is_admin(request.user)

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        return is_admin(request.user)
