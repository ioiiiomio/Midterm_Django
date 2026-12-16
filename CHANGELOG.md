# Changelog

Newest first. Only what matters to someone who uses or runs the project; details are in the pull requests.

## 2.0.0 - 17.12.2026 - Final

### Added
- Separate serializers for reading and writing in every app, with nested objects and counts
- Filters, search and ordering on the list endpoints (`FilterSet` in every app)
- Custom pagination: `total_pages`, `current_page`, `page_size`, and `?page_size=` up to 100
- `seed_demo`: demo data for every model, one student per language, `--flush`
- Live notifications through Redis pub/sub (`listen_notifications`)
- New admin look (django-unfold) with inlines, soft delete / restore and other bulk actions
- Query budget tests: a list of 21 rows costs the same number of queries as a list of 1
- Database indexes, CHECK constraints and help texts on the models

### Changed
- API answers show nested objects instead of ids (organizer, club, subject, uploader, student). Request bodies still take ids
- ruff checks type hints on the whole project and forbids `Any` (`ANN401`)
- Every app has the same file layout; `/` opens Swagger
- README is shorter; the details moved to `docs/`. The ER diagram shows the current models

### Fixed
- Logout blocks the access token too, not only the refresh token
- `meeting_url` of a tutoring session is visible only to the tutor, admins and booked students
- `?club=abc` on announcements is a 403 instead of a 500
- The same email in another letter case can't be registered twice
- The clubs list cache mixed up pages of different sizes
- Free seats of an event are always up to date
- A removed club member waits 7 days before asking to join again
- Demo accounts can log in
- `POST` / `PUT` on memberships and `PUT` on bookings answered 500; these routes are gone
- Logout works from Swagger too: it now sends the access token
- An unconfirmed account is cleaned up after 72 hours even if someone tried to log in
- A new password makes all older tokens invalid

### Removed
- Midterm HTML pages, forms and templates

## 1.20.0 - 03.12.2026 - Endterm plan alignment
### Added
- events: API with permissions, Redis cache, rate limits, Celery tasks and three languages
- Schedule for event reminders (15 min), tutoring reminders (10 min) and review requests (hourly)
- clubs: tests for removing members, changing roles and announcement permissions

### Changed
- clubs: API moved from `/clubs/` to `/api/v1/clubs/`; each email is sent in its own task
- events: registering for a full event answers with `waitlist_available`

### Fixed
- clubs: memberships and announcements lists were unreachable
- library: files are no longer served at `/media/`, only through the download endpoint
- Home page gave a 500 to anonymous visitors

### Removed
- clubs: unused HTML views, forms and templates

## 1.19.0 - 03.12.2026 - Library translations and tests
- Added: RU and KK translations, translated field names, tests split by topic (87 tests)
- Fixed: the "File is too large" message can be translated

## 1.18.0 - 03.12.2026 - Shared platform and users
### Added
- One error format for the whole API: `detail`, `code`, and `errors` per field
- Language per request: `?lang=`, then the user's language, then `Accept-Language`, then English
- `notify()`: in-app notification and email in the user's language
- users: welcome notification, nightly clean-up of unconfirmed accounts, weekly clean-up of old read notifications
- users: email templates and login errors in EN, RU and KK
- Celery heartbeat `abstracts.ping` every 10 min

### Changed
- `register` answers in the chosen language, `set-language` in the new one

### Fixed
- Rate limit tests failed when they crossed a minute boundary

## 1.17.0 - 02.12.2026 - Clubs: Redis and Celery
- Added: club list cache, rate limits on join, leave, club creation and announcements
- Added: tasks for join requests, decisions and announcements, and a daily task that expires requests after 14 days

## 1.16.0 - 02.12.2026 - Library: Redis and Celery
- Added: cache for subjects and the popular list, download counter in Redis saved nightly
- Added: rate limits on upload and download
- Added: tasks that check uploaded files, notify interested users, rebuild the popular list and delete old files
- Added: `file_size` and `page_count` on resources (`pypdf`)

## 1.15.0 - 02.12.2026 - Library fixes
- Changed: every permission checks both the request and the object; bookmarks hide deleted resources
- Changed: validator messages can be translated
- Removed: unused `mixins.py`

## 1.14.0 - 30.11.2026 - Tutoring API
### Added
- API for tutor profiles, sessions, bookings and reviews, with permissions
- Booking locks the student and the session, so seats can't be overbooked
- Reviews only after a completed booking, editable for 7 days
- EN, RU and KK messages; API and concurrency tests

### Changed
- Delete is a soft delete; cancelling a session cancels its bookings
- Deleted bookings no longer take a seat

## 1.13.0 - 30.11.2026 - App models
### Added
- events: waitlist, attendance mark, hosting club
- clubs: roles, announcements, `expired` and `left` statuses, first tests
- library: bookmarks and download count
- tutoring: reminder and review request marks

### Changed
- Library and tutoring share one `Subject` table
- library: only tutors and admins upload
- clubs: deleting is a soft delete and frees the name; a rejected user can apply again after 7 days

## 1.12.0 - 30.11.2026 - Platform setup
### Added
- Docker Compose: Django, Postgres, Redis, Celery worker and beat, Mailpit
- Redis cache helpers, Celery, email settings
- Soft delete for every model, `SoftDeleteModelViewSet`, `IsAdminRole`
- users: language and "email verified" on `User`, new `StudentProfile` and `Notification`
- users API: register, login, refresh and `me`

### Changed
- Existing users and new superusers count as email-verified

## 1.11.0 - 30.11.2026 - Translations
- Added: English, Russian and Kazakh, with a `locale/` folder per app
- Changed: the default language code is `en`

## 1.10.0 - 30.11.2026 - Django REST Framework
- Added: DRF with JWT (access 15 min, refresh 7 days), Swagger at `/api/docs/`, filters and pages of 20
- Added: an API router per app at `/api/v1/<app>/`
- Changed: every endpoint needs a login by default

## 1.9.0 - 30.11.2026 - Repo cleanup
- Fixed: tests were not found (0 tests, then 64), missing migrations, a crash on fresh install, broken production settings
- Removed: `.idea/`, `logs/`, `media/` and `requirements.txt` from git

## 1.8.0 - 16.10.2026 - Midterm: all apps merged
### Added
- HTML pages for clubs and tutoring, club logos
- `.gitignore`, `.gitattributes`, `.env.example`

### Changed
- One naming rule for list URLs; clubs URLs have a namespace
- Only `soft_delete()` can set `deleted_at`

### Fixed
- Duplicated clubs code after merge conflicts, broken links, a hidden tutoring session

## 1.7.0 - 15.10.2026 - Events
- Added: event pages with filters, registration with a safe capacity check, cancel and rejoin, admin and tests

## 1.6.0 - 15.10.2026 - Tutoring, library, clubs
- Added: tutoring with tutor directory, schedule, bookings, reviews and `seed_tutoring`
- Added: library with upload, download and role-based access
- Added: clubs with join requests and president rights

## 1.5.0 - 15.10.2026 - Navigation
- Added: links to all apps in the navbar and on the home page
- Changed: login and logout URLs are `users:login` and `users:logout`
- Fixed: broken login and logout links

## 1.4.0 - 15.10.2026 - Profile
- Added: profile page and profile editing (first and last name)

## 1.3.0 - 15.10.2026 - Accounts
- Added: register, login and logout pages, base template, home page, ruff rules
- Changed: time zone is Asia/Almaty; database settings moved to the env files

## 1.2.0 - 15.10.2026 - Project base
- Added: custom user with email login and roles, `AbstractBaseModel` with soft delete, empty apps, split settings
- Changed: Python 3.12
- Removed: the `education` and `auths` apps

## 1.1.0 - 15.10.2026 - Start
- Added: README, changelog, project structure, ruff