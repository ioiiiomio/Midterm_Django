from django.db.models import Count, IntegerField, OuterRef, QuerySet, Subquery
from django.db.models.functions import Coalesce


def count_related(rows: QuerySet, parent_field: str) -> Coalesce:
    """Number of `rows` that belong to the outer row, as a subquery for annotate().

        Event.objects.annotate(
            waitlist_count=count_related(EventWaitlistEntry.objects.active(), "event")
        )

    Several plain Count()s would join every table in one query and multiply the
    rows: 10 clubs, 20 events and 200 notifications = 40,000 joined rows for one
    user. A subquery per count reads only its own table.
    """
    counted = (
        rows.filter(**{parent_field: OuterRef("pk")})
        .order_by()
        .values(parent_field)
        .annotate(total=Count("pk"))
        .values("total")
    )
    return Coalesce(Subquery(counted, output_field=IntegerField()), 0)
