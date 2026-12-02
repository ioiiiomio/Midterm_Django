from django.db.models import QuerySet
from rest_framework.viewsets import ModelViewSet

from apps.abstracts.models import AbstractBaseModel


class SoftDeleteModelViewSet(ModelViewSet):
    """ModelViewSet for AbstractBaseModel models.

    - list / retrieve / update never see soft-deleted rows
    - DELETE calls soft_delete() instead of removing the row

    If you override get_queryset(), start from super().get_queryset()
    so deleted rows stay hidden.
    """

    def get_queryset(self) -> QuerySet:
        return super().get_queryset().active()

    def perform_destroy(self, instance: AbstractBaseModel) -> None:
        instance.soft_delete()
