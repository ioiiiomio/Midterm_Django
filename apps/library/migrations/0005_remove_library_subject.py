import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Step 3 of 3: drop the old FK and the library Subject table, rename the new FK."""

    dependencies = [
        ("library", "0004_copy_subjects_to_shared"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="resource",
            name="subject",
        ),
        migrations.RenameField(
            model_name="resource",
            old_name="shared_subject",
            new_name="subject",
        ),
        migrations.AlterField(
            model_name="resource",
            name="subject",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="resources",
                to="tutoring.subject",
            ),
        ),
        migrations.DeleteModel(
            name="Subject",
        ),
    ]
