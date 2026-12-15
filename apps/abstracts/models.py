from django.db.models import DateTimeField, Model, QuerySet
from django.utils import timezone


class ActiveQuerySet(QuerySet):
    """Soft-delete aware queryset. Rows are never hidden by default: call .active()."""

    def active(self) -> "ActiveQuerySet":
        """Rows that are not soft-deleted."""
        return self.filter(deleted_at__isnull=True)

    def deleted(self) -> "ActiveQuerySet":
        """Only soft-deleted rows."""
        return self.filter(deleted_at__isnull=False)

    def soft_delete(self) -> int:
        """Soft-delete every row in the queryset with one UPDATE. Returns the row count."""
        now = timezone.now()
        return self.update(deleted_at=now, updated_at=now)

    def restore(self) -> int:
        """Undo a soft delete with one UPDATE. Returns the row count."""
        return self.update(deleted_at=None, updated_at=timezone.now())


class AbstractBaseModel(Model):
    created_at = DateTimeField(auto_now_add=True)
    updated_at = DateTimeField(auto_now=True)
    deleted_at = DateTimeField(null=True, blank=True, editable=False)

    # Not filtered by default on purpose: admin, related lookups and
    # "restore a cancelled registration" logic must still see deleted rows.
    objects = ActiveQuerySet.as_manager()

    def soft_delete(self) -> None:
        self.deleted_at = timezone.now()
        self.save(update_fields=["deleted_at", "updated_at"])

    class Meta:
        abstract = True
