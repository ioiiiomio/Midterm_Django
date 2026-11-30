from django.db import migrations
from django.db.models import F


def backfill(apps, schema_editor):
    """Existing data after the refactor.

    - a membership's created_at = when the request was sent (joined_at), not migration time
    - every club president has an approved membership with the president role
    """
    Club = apps.get_model("clubs", "Club")
    Membership = apps.get_model("clubs", "Membership")

    Membership.objects.update(created_at=F("joined_at"), updated_at=F("joined_at"))

    for club in Club.objects.all():
        membership, _ = Membership.objects.get_or_create(
            club=club,
            user_id=club.president_id,
            defaults={"status": "approved"},
        )
        membership.status = "approved"
        membership.role = "president"
        membership.save(update_fields=["status", "role"])


class Migration(migrations.Migration):

    dependencies = [
        ("clubs", "0002_base_model_roles_announcements"),
    ]

    operations = [
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
