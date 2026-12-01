# Users permissions within app

from django.db.models import Model
from django.utils.translation import gettext_lazy as _
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView

from apps.abstracts.permissions import is_admin
from apps.users.models import Notification, StudentProfile, User


def is_logged_in(request: Request) -> bool:
    return bool(request.user and request.user.is_authenticated)


class IsSelfOrAdmin(BasePermission):

    message = _("You can only access your own account.")

    def has_permission(self, request: Request, view: APIView) -> bool:
        return is_logged_in(request)

    def has_object_permission(self, request: Request, view: APIView, obj: User) -> bool:
        return obj.pk == request.user.pk or is_admin(request.user)


class IsProfileOwnerOrAdmin(BasePermission):

    message = _("You can only access your own student profile.")

    def has_permission(self, request: Request, view: APIView) -> bool:
        if not is_logged_in(request):
            return False
        if getattr(view, "action", None) == "create":
            return request.user.role == User.Role.STUDENT or is_admin(request.user)
        return True

    def has_object_permission(
        self, request: Request, view: APIView, obj: StudentProfile
    ) -> bool:
        return obj.user_id == request.user.pk or is_admin(request.user)


class IsNotificationOwner(BasePermission):

    message = _("You can only access your own notifications.")

    def has_permission(self, request: Request, view: APIView) -> bool:
        return is_logged_in(request)

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        return isinstance(obj, Notification) and obj.user_id == request.user.pk
