from django.db import migrations


def verify_existing_users(apps, schema_editor):
    """Users from the midterm registered before email verification existed.

    Without this they would be locked out once login requires a verified email.
    """
    User = apps.get_model("users", "User")
    User.objects.update(is_email_verified=True)


class Migration(migrations.Migration):

    dependencies = [
        ("users", "0003_profile_language_notifications"),
    ]

    operations = [
        migrations.RunPython(verify_existing_users, migrations.RunPython.noop),
    ]
