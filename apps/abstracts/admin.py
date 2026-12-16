from django.contrib import admin
from django.db.models import Model, QuerySet
from django.http import HttpRequest
from django.utils.translation import gettext_lazy as _
from unfold.admin import ModelAdmin


class CampusModelAdmin(ModelAdmin):
    """Base of every model admin: unfold's look with the same options in every app.

    Inlines come from `unfold.admin` too (TabularInline, StackedInline).
    """

    # "leave the page?" question when a form has unsaved changes
    warn_unsaved_form = True
    # filters are applied with one button, not one page load per click
    list_filter_submit = True


class ReadOnlyInlineMixin:
    """Related rows shown on the parent's page, but not edited there.

    Put it before TabularInline / StackedInline and list `fields` as usual.
    """

    extra = 0

    def get_readonly_fields(self, request: HttpRequest, obj: Model | None = None) -> tuple:
        return tuple(self.fields)

    def has_add_permission(self, request: HttpRequest, obj: Model | None = None) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: Model | None = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: Model | None = None) -> bool:
        return False


class SoftDeleteAdminActions:
    """Soft delete / restore actions for the admin list of an AbstractBaseModel.

    Both are one UPDATE, so post_save signals don't run. If yours do something
    important on delete, save row by row instead (see apps/events/admin.py).

    class BookmarkAdmin(SoftDeleteAdminActions, CampusModelAdmin):
        actions = ("soft_delete_selected", "restore_selected")
    """

    @admin.action(description=_("Soft delete selected rows"), permissions=["delete"])
    def soft_delete_selected(self, request: HttpRequest, queryset: QuerySet) -> None:
        count = queryset.active().soft_delete()
        self.message_user(request, _("Soft deleted: %(count)d.") % {"count": count})

    @admin.action(description=_("Restore selected rows"), permissions=["change"])
    def restore_selected(self, request: HttpRequest, queryset: QuerySet) -> None:
        count = queryset.deleted().restore()
        self.message_user(request, _("Restored: %(count)d.") % {"count": count})
