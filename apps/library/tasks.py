"""Celery tasks of the library app.

On demand (started with transaction.on_commit after an upload):
- process_uploaded_file: checks the real file type, records size and page count
- notify_subject_bookmarkers: tells interested users about new material

Periodic (CELERY_BEAT_SCHEDULE in settings/base.py):
- purge_deleted_resource_files: daily, frees disk space 30 days after a soft delete
- recompute_popular_resources: nightly, moves Redis download counters to the DB
"""

from datetime import timedelta
from pathlib import Path
from smtplib import SMTPException

from celery import shared_task
from django.core.mail import send_mail
from django.utils import timezone, translation
from django.utils.translation import gettext
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from apps.library.cache import flush_downloads, rebuild_popular
from apps.library.models import Bookmark, Resource
from apps.users.models import Notification, User


EMAIL_TASK_OPTIONS = {
    "autoretry_for": (SMTPException, ConnectionError),
    "retry_backoff": True,  # 1 s, 2 s, 4 s
    "max_retries": 3,
}

# The first bytes every real file of that type starts with ("magic numbers")
PDF_SIGNATURE = b"%PDF-"
ZIP_SIGNATURE = b"PK\x03\x04"  # .docx and .pptx are zip archives
OLE_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"  # old .doc and .ppt
SIGNATURES = {
    ".pdf": PDF_SIGNATURE,
    ".docx": ZIP_SIGNATURE,
    ".pptx": ZIP_SIGNATURE,
    ".doc": OLE_SIGNATURE,
    ".ppt": OLE_SIGNATURE,
}
HEADER_SIZE = 4096
DELETED_FILES_KEEP_DAYS = 30


def looks_like(extension: str, header: bytes) -> bool:
    """True when the first bytes of the file match what its extension promises."""
    if extension == ".txt":
        # plain text: no zero bytes and readable as UTF-8
        if b"\x00" in header:
            return False
        try:
            header.decode("utf-8")
        except UnicodeDecodeError as error:
            # the 4 KB cut can split one multi-byte letter at the very end
            return error.start >= len(header) - 3
        return True
    signature = SIGNATURES.get(extension)
    return signature is not None and header.startswith(signature)


def count_pdf_pages(resource: Resource) -> int | None:
    """Number of pages, or None when the PDF can't be read."""
    try:
        with resource.file.open("rb") as file:
            return len(PdfReader(file).pages)
    except (PdfReadError, ValueError, OSError):
        return None


def notify(user: User, title: str, body: str) -> None:
    """In-app notification + email. Call inside translation.override(user language)."""
    Notification.objects.create(
        user=user, kind=Notification.Kind.LIBRARY, title=title, body=body
    )
    send_library_email.delay(user.email, title, body)


@shared_task(**EMAIL_TASK_OPTIONS)
def send_library_email(email: str, title: str, body: str) -> None:
    """Send one email. Separate task so an SMTP retry resends only this email,
    not the whole notification run (no duplicates for the other users)."""
    send_mail(title, body, None, [email])


@shared_task
def process_uploaded_file(resource_id: int) -> None:
    """Check the real file type by its first bytes; reject fakes, record size and pages.

    Why: the upload validator only looks at the extension, so an .exe renamed
    to .pdf passes it. Reading the first bytes shows what the file really is.
    """
    resource = (
        Resource.objects.active()
        .select_related("uploader")
        .filter(pk=resource_id, file_size__isnull=True)  # not processed yet: safe to run twice
        .first()
    )
    if resource is None:
        return

    extension = Path(resource.file.name).suffix.lower()
    try:
        with resource.file.open("rb") as file:
            header = file.read(HEADER_SIZE)
        size = resource.file.size
    except OSError:
        return

    if not looks_like(extension, header):
        resource.soft_delete()
        uploader = resource.uploader
        with translation.override(uploader.preferred_language):
            notify(
                uploader,
                gettext("Your file was rejected"),
                gettext(
                    'The file of "%(title)s" is not a real %(type)s file, '
                    "so it was removed from the library."
                )
                % {"title": resource.title, "type": extension.lstrip(".").upper()},
            )
        return

    page_count = count_pdf_pages(resource) if extension == ".pdf" else None
    Resource.objects.filter(pk=resource.pk).update(file_size=size, page_count=page_count)
    notify_subject_bookmarkers.delay(resource.pk)


@shared_task
def notify_subject_bookmarkers(resource_id: int) -> None:
    """Tell users who bookmarked resources of the same subject about the new one.

    Why: a bookmark shows interest in the subject, so these users want to know
    when new material appears, without checking the library every day.
    """
    resource = (
        Resource.objects.active()
        .select_related("subject")
        .filter(pk=resource_id)
        .first()
    )
    if resource is None:
        return

    user_ids = (
        Bookmark.objects.active()
        .filter(
            resource__subject_id=resource.subject_id,
            resource__in=Resource.objects.active(),
        )
        .exclude(user_id=resource.uploader_id)
        .values_list("user_id", flat=True)
        .distinct()
    )
    for user in User.objects.active().filter(pk__in=user_ids, is_active=True):
        with translation.override(user.preferred_language):
            notify(
                user,
                gettext("New material in %(subject)s") % {"subject": resource.subject.name},
                gettext('"%(title)s" was added to %(subject)s in the library.')
                % {"title": resource.title, "subject": resource.subject.name},
            )


@shared_task
def purge_deleted_resource_files() -> int:
    """Delete stored files of resources soft-deleted more than 30 days ago.

    Why: soft delete keeps a 30-day window to restore a resource deleted by
    mistake; after that the file only wastes disk space. The row stays.
    """
    border = timezone.now() - timedelta(days=DELETED_FILES_KEEP_DAYS)
    resources = Resource.objects.deleted().filter(deleted_at__lt=border).exclude(file="")
    purged = 0
    for resource in resources:
        resource.file.delete(save=False)
        Resource.objects.filter(pk=resource.pk).update(file="")
        purged += 1
    return purged


@shared_task
def recompute_popular_resources() -> int:
    """Move Redis download counters into the DB and rebuild the popular lists.

    Why: downloads are counted in Redis so each download doesn't write to the
    database; once a night the totals are saved and "popular" is recomputed.
    """
    updated = flush_downloads()
    subject_ids = list(
        Resource.objects.active().values_list("subject_id", flat=True).distinct()
    )
    rebuild_popular(subject_ids)
    return updated
