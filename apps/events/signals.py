from django.db import transaction
from django.db.models import Model
from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver

from . import tasks
from .cache import invalidate_events
from .models import Event, EventRegistration, EventWaitlistEntry


@receiver(pre_save, sender=Event)
def capture_change(sender: type[Event], instance: Event, **kwargs: object) -> None:
    previous = Event.objects.filter(pk=instance.pk).first() if instance.pk else None
    instance._event_change = {}
    if previous:
        for field in ("date", "location", "deleted_at"):
            if getattr(previous, field) != getattr(instance, field):
                instance._event_change[field] = str(getattr(instance, field))
        if previous.deleted_at and not instance.deleted_at:
            # "None" is a true value in the template, it would say "Event cancelled"
            del instance._event_change["deleted_at"]
            instance._event_change["restored"] = "yes"


@receiver(post_save, sender=Event)
@receiver(post_delete, sender=Event)
@receiver(post_save, sender=EventRegistration)
@receiver(post_delete, sender=EventRegistration)
@receiver(post_save, sender=EventWaitlistEntry)
def changed(sender: type[Model], instance: Model, **kwargs: object) -> None:
    transaction.on_commit(invalidate_events)
    if sender is Event and getattr(instance, "_event_change", {}):
        change = {**instance._event_change, "revision": instance.updated_at.isoformat()}
        transaction.on_commit(
            lambda: tasks.notify_participants_event_changed.delay(instance.pk, change)
        )
    if sender is EventRegistration:
        if instance.deleted_at:
            transaction.on_commit(lambda: tasks.promote_from_waitlist.delay(instance.event_id))
        elif instance.confirmation_sent_at is None:
            transaction.on_commit(lambda: tasks.send_registration_confirmation.delay(instance.pk))
