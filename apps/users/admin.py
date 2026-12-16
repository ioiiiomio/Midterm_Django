from django.contrib import messages
from django.contrib.admin import action, register, site
from django.contrib.admin.options import InlineModelAdmin
from django.contrib.auth.admin import GroupAdmin as BaseGroupAdmin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.models import Group
from django.db.models import QuerySet
from django.http import HttpRequest
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from unfold.admin import StackedInline
from unfold.forms import AdminPasswordChangeForm, UserChangeForm, UserCreationForm

from apps.abstracts.admin import CampusModelAdmin, ReadOnlyInlineMixin, SoftDeleteAdminActions
from apps.users.models import Notification, StudentProfile, User


# Django registers Group with the plain admin
site.unregister(Group)


@register(Group)
class GroupAdmin(BaseGroupAdmin, CampusModelAdmin):
    """Django's group admin in the same look."""


class StudentProfileInline(ReadOnlyInlineMixin, StackedInline):
    """The student's profile on the user page, with a link to edit it.

    Read-only on purpose: an editable profile is validated together with the user,
    and StudentProfile.clean() would then block changing a student's role.
    """

    model = StudentProfile
    fields = ("student_id", "faculty", "year_of_study", "deleted_at")
    show_change_link = True


@register(User)
class UserAdmin(SoftDeleteAdminActions, BaseUserAdmin, CampusModelAdmin):
    """User model admin configuration class."""

    # Django's forms with unfold's inputs
    form = UserChangeForm
    add_form = UserCreationForm
    change_password_form = AdminPasswordChangeForm

    list_display = (
        "id",
        "email",
        "first_name",
        "last_name",
        "role",
        "preferred_language",
        "is_email_verified",
        "is_active",
        "is_staff",
        "created_at",
        "deleted_at",
    )
    list_display_links = (
        "id",
        "email",
    )
    list_filter = (
        "role",
        "preferred_language",
        "is_email_verified",
        "is_staff",
        "is_active",
        "created_at",
        "deleted_at",
    )
    search_fields = (
        "email",
        "first_name",
        "last_name",
        "student_profile__student_id",
    )
    ordering = ("id",)
    readonly_fields = (
        "last_login",
        "created_at",
        "updated_at",
        "deleted_at",
    )
    filter_horizontal = (
        "groups",
        "user_permissions",
    )
    fieldsets = (
        (
            _("General information"),
            {
                "fields": (
                    "email",
                    "password",
                    ("first_name", "last_name"),
                    "role",
                    "preferred_language",
                    "is_email_verified",
                )
            },
        ),
        (
            _("Permissions"),
            {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")},
        ),
        (
            _("Date and time information"),
            {"fields": ("last_login", "created_at", "updated_at", "deleted_at")},
        ),
    )
    add_fieldsets = (
        (
            None,
            {
                "fields": (
                    "email",
                    ("first_name", "last_name"),
                    "role",
                    "preferred_language",
                    # without it the new user can't log in and is purged after 72 h
                    "is_email_verified",
                    "password1",
                    "password2",
                )
            },
        ),
    )
    date_hierarchy = "created_at"
    list_per_page = 50
    actions = ("soft_delete_selected", "restore_selected", "verify_emails")

    def get_inlines(
        self, request: HttpRequest, obj: User | None
    ) -> tuple[type[InlineModelAdmin], ...]:
        # only students have a profile
        if obj is not None and obj.role == User.Role.STUDENT:
            return (StudentProfileInline,)
        return ()

    @action(description=_("Soft delete selected rows"), permissions=["delete"])
    def soft_delete_selected(self, request: HttpRequest, queryset: QuerySet[User]) -> None:
        # same rule as DELETE /users/<id>/: admins can't delete themselves
        if queryset.filter(pk=request.user.pk).exists():
            self.message_user(request, _("Your own account was skipped."), messages.WARNING)
        super().soft_delete_selected(request, queryset.exclude(pk=request.user.pk))

    @action(description=_("Mark selected emails as verified"), permissions=["change"])
    def verify_emails(self, request: HttpRequest, queryset: QuerySet[User]) -> None:
        count = (
            queryset.active()
            .filter(is_email_verified=False)
            .update(is_email_verified=True, updated_at=timezone.now())
        )
        self.message_user(request, _("Emails verified: %(count)d.") % {"count": count})


@register(StudentProfile)
class StudentProfileAdmin(SoftDeleteAdminActions, CampusModelAdmin):
    """Student profile admin configuration class."""

    list_display = (
        "id",
        "student_id",
        "user",
        "faculty",
        "year_of_study",
        "created_at",
        "deleted_at",
    )
    list_display_links = ("id", "student_id")
    list_filter = ("faculty", "year_of_study", "created_at", "deleted_at")
    search_fields = ("student_id", "user__email", "user__first_name", "user__last_name")
    # user is shown in every row: one JOIN instead of one query per row
    list_select_related = ("user",)
    autocomplete_fields = ("user",)
    readonly_fields = ("created_at", "updated_at", "deleted_at")
    fieldsets = (
        (None, {"fields": ("user", "student_id")}),
        (_("Studies"), {"fields": ("faculty", "year_of_study")}),
        (_("Date and time information"), {"fields": ("created_at", "updated_at", "deleted_at")}),
    )
    date_hierarchy = "created_at"
    list_per_page = 50
    actions = ("soft_delete_selected", "restore_selected")


@register(Notification)
class NotificationAdmin(SoftDeleteAdminActions, CampusModelAdmin):
    """Notification admin configuration class."""

    list_display = ("id", "user", "kind", "title", "read_at", "created_at", "deleted_at")
    list_display_links = ("id", "title")
    list_filter = ("kind", "read_at", "created_at", "deleted_at")
    search_fields = ("title", "body", "user__email")
    list_select_related = ("user",)
    autocomplete_fields = ("user",)
    readonly_fields = ("created_at", "updated_at", "deleted_at")
    fieldsets = (
        (None, {"fields": ("user", "kind", "title", "body")}),
        (_("Status"), {"fields": ("read_at",)}),
        (_("Date and time information"), {"fields": ("created_at", "updated_at", "deleted_at")}),
    )
    date_hierarchy = "created_at"
    list_per_page = 50
    actions = ("soft_delete_selected", "restore_selected", "mark_read", "mark_unread")

    @action(description=_("Mark selected notifications as read"), permissions=["change"])
    def mark_read(self, request: HttpRequest, queryset: QuerySet[Notification]) -> None:
        now = timezone.now()
        unread = queryset.active().filter(read_at__isnull=True)
        count = unread.update(read_at=now, updated_at=now)
        self.message_user(request, _("Marked as read: %(count)d.") % {"count": count})

    @action(description=_("Mark selected notifications as unread"), permissions=["change"])
    def mark_unread(self, request: HttpRequest, queryset: QuerySet[Notification]) -> None:
        read = queryset.active().filter(read_at__isnull=False)
        count = read.update(read_at=None, updated_at=timezone.now())
        self.message_user(request, _("Marked as unread: %(count)d.") % {"count": count})
