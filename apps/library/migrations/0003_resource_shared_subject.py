import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Step 1 of 3: add a temporary link from Resource to the shared tutoring.Subject."""

    dependencies = [
        ("library", "0002_alter_resource_deleted_at_alter_subject_deleted_at"),
        ("tutoring", "0003_reminder_and_review_request_flags"),
    ]

    operations = [
        migrations.AddField(
            model_name="resource",
            name="shared_subject",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="tutoring.subject",
            ),
        ),
    ]
