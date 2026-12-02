import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch

from django.core.cache import cache
from django.db import OperationalError, close_old_connections, connection
from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.events.models import Event
from apps.users.models import User


class APIRegistrationConcurrencyTests(TransactionTestCase):
    def test_two_connections_compete_for_last_spot(self) -> None:
        cache.clear()
        students = [User.objects.create_user(email=f"race{i}@kbtu.kz") for i in range(2)]
        event = Event.objects.create(
            title="One seat",
            description="Race",
            location="Hall",
            date=timezone.now() + timedelta(days=1),
            category="academic",
            capacity=1,
            organizer=students[0],
        )
        barrier = Barrier(2)

        def book(student: User) -> tuple[int, str]:
            close_old_connections()
            client = APIClient()
            client.force_authenticate(student)
            barrier.wait(timeout=10)
            try:
                for _ in range(30):
                    try:
                        response = client.post(f"/api/v1/events/events/{event.pk}/register/")
                    except OperationalError as error:
                        if connection.vendor != "sqlite" or "locked" not in str(error).lower():
                            raise
                        time.sleep(0.02)
                        continue
                    if "busy" in str(response.data).lower():
                        time.sleep(0.02)
                        continue
                    return response.status_code, str(response.data)
                raise AssertionError("Registration stayed busy")
            finally:
                close_old_connections()

        with (
            patch("apps.abstracts.ratelimit.hit", return_value=1),
            patch("apps.events.tasks.send_registration_confirmation.delay"),
        ):
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(book, students))
        self.assertEqual(sorted(code for code, _ in results), [201, 400], results)
        self.assertEqual(event.registrations.active().count(), 1)
