from typing import Any

from apps.abstracts.cache import get_or_set, invalidate_prefix, make_localized_key, params_part


def invalidate_events() -> None:
    invalidate_prefix("events:")


def spots(event: Any) -> int:
    return get_or_set(f"events:spots:{event.pk}", lambda: event.available_spots, 60)


def list_key(request: Any) -> str:
    # Pagination contains absolute URLs, so isolate hosts as well as query parameters.
    return make_localized_key(
        "events",
        "list",
        request.build_absolute_uri(request.path),
        params_part(request.query_params),
    )
