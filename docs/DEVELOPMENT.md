# Developer guide

## Rules

- `main` is protected. Make a branch from it, open a small PR, one teammate approves, **Squash and merge**.
- Update your branch with `git merge origin/main`. Don't rebase or force-push a pushed branch.
- Work in your own app. Changes in `settings/`, `apps/abstracts/` or `docker-compose.yml` go through the team lead.
- Never commit `.env`, `db.sqlite3` or `media/`.

Before a PR (Redis must be running):

```bash
ruff check .
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
```

## Add an endpoint

Only ViewSets. Each app has the same files: `models`, `serializers`, `filters`, `permissions`, `views`, `api_urls`, `tasks`, `cache`, `tests/`.

```python
# apps/events/filters.py
class EventFilterSet(CampusFilterSet):  # adds ?created_after= and ?created_before=
    class Meta:
        model = Event
        fields = ("category", "organizer", "club")


# apps/events/views.py
class EventViewSet(SoftDeleteModelViewSet):
    queryset = Event.objects.select_related("organizer", "club")
    serializer_classes = {
        "list": EventListSerializer,
        "retrieve": EventDetailSerializer,
        "create": EventCreateSerializer,
        "update": EventUpdateSerializer,
        "partial_update": EventUpdateSerializer,
    }
    filterset_class = EventFilterSet
    search_fields = ("title", "description")
    ordering_fields = ("date", "created_at")
```

- Models inherit `AbstractBaseModel`. Link to a user with `settings.AUTH_USER_MODEL`.
- Never set `filter_backends = ()`: it turns off filters, search and ordering.
- Each permission has both `has_permission` and `has_object_permission`.
- The owner comes from `request.user` in `perform_create()`, never from the request body.
- Type hints everywhere, no `Any`.
- Add the new model or field to `seed_demo` too.

## Shared code (`apps/abstracts`)

| What | Use it for |
|---|---|
| `SoftDeleteModelViewSet` | hides deleted rows, DELETE = soft delete, separate read and write serializers |
| `CampusPagination` | on for every list |
| `@rate_limit("user", "5/m")` | scope `user`, `ip` or `user_or_ip` |
| `IsAdminRole`, `is_admin()` | admin-only actions |
| `get_or_set`, `invalidate_prefix`, `make_localized_key` | cache; put the whole query string in the key |
| `count_related()` | counts as subqueries |
| `CampusModelAdmin` | base of every model admin; add the model to the sidebar in `settings/admin_theme.py` |
| `QueryBudgetMixin` | tests for N+1 queries |

Send a notification and an email in the user's language from a Celery task:

```python
from apps.users.notifications import notify

notify(registration.student_id, "events/reminder", {"event": event.title})
```

The template is `apps/events/templates/emails/events/reminder.txt`: the first line is the subject, the rest is the body.

## Query budget test

```python
class EventQueryTests(RedisTestMixin, QueryBudgetMixin, TestCase):
    def test_event_list(self) -> None:
        self.client.credentials(HTTP_AUTHORIZATION=bearer(self.user))
        self.assert_constant_queries("/api/v1/events/events/", self.make_event)
```

## Celery tasks

- Put them in `apps/<app>/tasks.py` with `@shared_task`.
- Pass ids and start after the save: `transaction.on_commit(lambda: task.delay(obj.pk))`.
- A task must be safe to run twice.
- Periodic tasks go into `CELERY_BEAT_SCHEDULE` in `settings/base.py`, with a comment on why that interval.

## Translations

Wrap every text a user can see: `gettext_lazy` in models and serializers, `gettext` inside functions. Then:

```bash
cd apps/<app>
django-admin makemessages -l en -l ru -l kk
# fill msgstr in the .po files and delete the "#, fuzzy" lines
cd ../..
python manage.py compilemessages --ignore ".venv/*"
```

Commit both `.po` and `.mo`. Kazakh is `kk`, not `kz`. You need gettext: `brew install gettext`, `sudo apt install gettext`, or the [Windows build](https://mlocati.github.io/articles/gettext-iconv-windows.html).

## If something breaks

| Error | Fix |
|---|---|
| `CAMPUS_ENV_ID not found` | `cp settings/.env.example settings/.env` |
| `Connection refused` on port 6379 | Redis is off: `docker compose up -d redis` |
| `No module named ...` | activate the venv, then `uv pip install -r requirements/dev.txt`; in Docker: `docker compose build` |
| 401 | the access token expired (15 min): log in again |
| A translation doesn't show | run `compilemessages`; check for `#, fuzzy` or an empty `msgstr` |
| `Can't find msgfmt` or `msguniq` | install gettext |
| A row is in the admin but not in the API | check `deleted_at`, `is_available`, `is_cancelled` and the date |
| An old error after a fix | restart `runserver` and the Celery worker |
