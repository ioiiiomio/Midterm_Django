from django.db import migrations


def copy_subjects(apps, schema_editor):
    """Step 2 of 3: point every resource at the tutoring.Subject with the same name.

    A library subject with no tutoring twin is created there (case-insensitive match,
    so "linear algebra" and "Linear Algebra" become one subject).
    """
    LibrarySubject = apps.get_model("library", "Subject")
    SharedSubject = apps.get_model("tutoring", "Subject")
    Resource = apps.get_model("library", "Resource")

    for old in LibrarySubject.objects.all():
        shared = SharedSubject.objects.filter(name__iexact=old.name).first()
        if shared is None:
            shared = SharedSubject.objects.create(name=old.name, deleted_at=old.deleted_at)
        Resource.objects.filter(subject_id=old.pk).update(shared_subject=shared)


class Migration(migrations.Migration):

    dependencies = [
        ("library", "0003_resource_shared_subject"),
    ]

    operations = [
        migrations.RunPython(copy_subjects, migrations.RunPython.noop),
    ]
