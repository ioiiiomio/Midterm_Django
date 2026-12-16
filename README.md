# KBTU CampusHub

One campus portal for KBTU students: accounts, events, clubs, a study library and tutoring.
It is a REST API (Django + DRF) in English, Russian and Kazakh. The only HTML pages are Swagger and `/admin/`.

**Stack:** Python 3.12, Django 5.2, Django REST Framework, JWT (simplejwt), PostgreSQL, Redis, Celery, drf-spectacular, django-filter, django-unfold, Docker.

## Run with Docker

```bash
git clone https://github.com/ioiiiomio/Midterm_Django.git
cd Midterm_Django
cp settings/.env.example settings/.env
docker compose up --build
```

In a second terminal, fill the database with demo data:

```bash
docker compose exec web python manage.py seed_demo
```

It adds rows to every model and prints the demo accounts with their password. It is safe to run again; `--flush` empties the database first.

| What | Where |
|---|---|
| Swagger | http://localhost:8000/api/docs/ |
| Admin | http://localhost:8000/admin/ (log in as `demo.admin@example.com`) |
| Emails sent by the app (Mailpit) | http://localhost:8025 |

In Swagger: call `POST /api/v1/users/auth/login/`, copy `access`, press **Authorize** and paste it.

## Run without Docker (SQLite)

Redis is still needed.

```bash
cp settings/.env.example settings/.env
uv venv --python 3.12 && source .venv/bin/activate    # Windows: .venv\Scripts\activate
uv pip install -r requirements/dev.txt
docker compose up -d redis
python manage.py migrate
python manage.py seed_demo
python manage.py runserver
```

Celery runs in two more terminals; locally it prints emails to the console:

```bash
celery -A settings worker -l info
celery -A settings beat -l info
```

## Tests

```bash
docker compose exec web python manage.py test    # Postgres + Redis, includes the concurrency tests
ruff check .                                     # from the local venv
```

CI runs ruff, the Django system check, the migrations check and all tests on every PR.

## Apps

| App | What it does | API |
|---|---|---|
| `users` | email login with JWT, email codes, roles (student / tutor / admin), student profiles, notifications | `/api/v1/users/` |
| `events` | events with limited seats, registration, waitlist, check-in | `/api/v1/events/` |
| `clubs` | clubs, join requests, roles, announcements for members | `/api/v1/clubs/` |
| `library` | study files: upload, download, bookmarks, popular list | `/api/v1/library/` |
| `tutoring` | tutor profiles, sessions, bookings, reviews | `/api/v1/tutoring/` |
| `abstracts` | shared code: base model, ViewSet, pagination, filters, cache, rate limit, language | - |

## Documentation

| Document | Read it for |
|---|---|
| [docs/API.md](docs/API.md) | every endpoint, filters, permissions, rate limits, error and page format |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | how it works: database, Redis keys, Celery tasks, languages |
| [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) | team rules, how to add an endpoint, translations, git, common errors |
| [docs/tutoring/DEFENSE.md](docs/tutoring/DEFENSE.md) | tutoring walkthrough and demo script (in Russian) |
| [CHANGELOG.md](CHANGELOG.md) | what changed in each version |

## Database

16 models in 5 apps (17 tables with the tutor-subject link table).

![ER diagram](docs/ERD.png)

## Structure

```
apps/<app>/     models, serializers, filters, permissions, views, api_urls, tasks, cache, tests, locale
settings/       base.py, env/ (local, docker, prod), celery.py, urls.py, .env.example
requirements/   base, dev, prod
docs/           documentation and the ER diagram
```

## Team

| App | Who |
|---|---|
| users, events, shared platform | Arslan (team lead) |
| clubs | Isenbai Moldir |
| library | Fawad Hakimi |
| tutoring | ninosh210804 |

Tasks, epics and sprints are in Actarum.
