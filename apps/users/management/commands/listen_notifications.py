"""Print one user's notifications the moment they are created (Redis pub/sub).

    python manage.py listen_notifications --user demo.student@example.com
    docker compose exec web python manage.py listen_notifications --user 5

Ctrl+C stops it. Older notifications are not shown: pub/sub keeps no history.
"""

import json
from argparse import ArgumentParser

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from redis.exceptions import RedisError

from apps.users.models import User
from apps.users.pubsub import channel_name, subscribe


class Command(BaseCommand):
    help = "Listen to a user's live notifications (Redis pub/sub)."

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("--user", required=True, help="User id or email.")

    def handle(self, *args: object, **options: object) -> None:
        user = self.find_user(str(options["user"]))
        try:
            with subscribe(user.pk) as pubsub:
                self.show(f"Listening to {channel_name(user.pk)} ({user.email}). Ctrl+C to stop.")
                for message in pubsub.listen():
                    data = json.loads(message["data"])
                    now = timezone.localtime().strftime("%H:%M:%S")
                    self.show(self.style.SUCCESS(f"[{now}] {data['kind']}: {data['title']}"))
        except KeyboardInterrupt:
            self.show("Stopped.")
        except RedisError as error:
            raise CommandError(f"Redis is not available: {error}") from error

    @staticmethod
    def find_user(value: str) -> User:
        lookup = {"pk": value} if value.isdecimal() else {"email__iexact": value}
        user = User.objects.active().filter(**lookup).first()
        if user is None:
            raise CommandError(f"No active user {value!r}.")
        return user

    def show(self, text: str) -> None:
        self.stdout.write(text)
        self.stdout.flush()  # print at once, also when the output is piped
