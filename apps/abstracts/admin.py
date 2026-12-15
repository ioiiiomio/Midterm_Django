from django.contrib import admin
from django.db.models import QuerySet
from django.http import HttpRequest
from django.utils.translation import gettext_lazy as _


class SoftDeleteAdminActions:
    """Soft delete / restore actions for the admin list of any AbstractBaseModel.

    class BookmarkAdmin(SoftDeleteAdminActions, admin.ModelAdmin):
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
