"""Who may do what in the library."""

from django.contrib.auth.models import AnonymousUser
from django.utils.translation import gettext_lazy as _
from rest_framework.permissions import SAFE_METHODS, BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView

from apps.abstracts.permissions import is_admin
from apps.users.models import User

from .models import Bookmark, Resource


UPLOADER_ROLES = (User.Role.TUTOR, User.Role.ADMIN)


def is_logged_in(user: User | AnonymousUser | None) -> bool:
    """True when the request comes from a logged-in user."""
    return bool(user and user.is_authenticated)


def can_upload(user: User | AnonymousUser) -> bool:
    """Tutors and admins upload study materials; students browse and download."""
    return is_logged_in(user) and (
        getattr(user, "role", None) in UPLOADER_ROLES or is_admin(user)
    )


def can_manage(user: User | AnonymousUser, resource: Resource) -> bool:
    """Edit / delete: the uploader or an admin."""
    return is_logged_in(user) and (
        resource.uploader_id == user.pk or is_admin(user)
    )


class CanUploadResource(BasePermission):
    """Create needs the tutor or admin role; every other action needs login."""

    message = _("Only tutors and administrators can upload resources.")

    def has_permission(self, request: Request, view: APIView) -> bool:
        if not is_logged_in(request.user):
            return False
        if getattr(view, "action", None) == "create":
            return can_upload(request.user)
        return True

    def has_object_permission(
        self, request: Request, view: APIView, obj: Resource
    ) -> bool:
        # Uploading never targets an existing object, so here only login matters.
        # Who may edit or delete an object is decided by IsUploaderOrAdmin.
        return is_logged_in(request.user)


class IsUploaderOrAdmin(BasePermission):
    """Reading is open to logged-in users; editing only to the uploader or an admin."""

    message = _("Only the uploader or an administrator can modify this resource.")

    def has_permission(self, request: Request, view: APIView) -> bool:
        return is_logged_in(request.user)

    def has_object_permission(
        self, request: Request, view: APIView, obj: Resource
    ) -> bool:
        if not is_logged_in(request.user):
            return False
        if request.method in SAFE_METHODS:
            return True
        return can_manage(request.user, obj)


class IsBookmarkOwner(BasePermission):
    """Only the user who created the bookmark can see or delete it."""

    message = _("You do not have permission to access this bookmark.")

    def has_permission(self, request: Request, view: APIView) -> bool:
        return is_logged_in(request.user)

    def has_object_permission(
        self, request: Request, view: APIView, obj: Bookmark
    ) -> bool:
        return is_logged_in(request.user) and obj.user_id == request.user.pk
