# How it works

```
client -> Django (middleware: language) -> DRF ViewSet (JWT, permission, rate limit, filter)
                                              |-> PostgreSQL   data
                                              |-> Redis db 0   cache, rate limits, codes, token blacklist, pub/sub
                                              '-> Redis db 1   Celery queue -> worker -> email (Mailpit) + notification
                                                                               ^ beat starts the periodic tasks
```

## Database

![ER diagram](ERD.png)

- `users.User` logs in by email. Roles: student, tutor, admin.
- `tutoring.Subject` is shared by tutoring and library.
- `TutorProfile.subjects` is the many-to-many relation; every other link is a foreign key or one-to-one.
- **Soft delete.** Every model has `created_at`, `updated_at` and `deleted_at`. DELETE in the API only sets `deleted_at`, so admins can restore the row. API querysets use `.active()` to hide deleted rows.
- Rules are also in the database: unique and CHECK constraints, for example one registration per student and event.
- **Race conditions.** Registering for an event and booking a session run in a transaction that locks the event or session row, so two people can't take the last seat.

## Query optimization

Related objects come from `select_related` and `prefetch_related` (`Prefetch`), counts and averages from `annotate` and subqueries. Query budget tests compare the number of queries for 1 row and for 21 rows; it must stay the same.

## Redis

Django adds the prefix `campus:1:` to each key, except the `notifications:` channel.

| Key | Lives | Why |
|---|---|---|
| `users:lang:<user_id>` | 24 h | the language is needed on every request |
| `users:otp:<email>`, `users:otp_attempts:<email>` | 5 min | email code and wrong tries (the 6th deletes the code) |
| `users:otp_cooldown:<email>` | 60 s | one code email per minute |
| `users:pwreset:<token>` | 15 min | one-time password reset token |
| `users:jwt_bl:<jti>` | until the token expires | tokens blocked by logout or refresh |
| `events:list:...` | 60 s | most-read list; cleared on any event, registration or waitlist change |
| `clubs:list:...` | 5 min | cleared when a club or its members change |
| `library:subjects` | 1 h | cleared when a subject changes |
| `library:popular:<subject or all>` | 25 h | rebuilt every night |
| `library:downloads:<id>` | until saved | counts downloads without a database write each time; saved every night |
| `tutoring:tutors:...` | 5 min | tutor directory; cleared when a profile or its subjects change |
| `tutoring:rating:<tutor_id>` | 5 min | average rating; cleared when a review changes |
| `rl:<scope>:<who>:<action>:...` | one window | rate limit counter |
| `abstracts:ping:last` | 30 min | shows that beat and the worker are alive |
| channel `notifications:<user_id>` | - | pub/sub: live notifications |

See live notifications in a terminal:

```bash
docker compose exec web python manage.py listen_notifications --user demo.student@example.com
```

Pub/sub stores nothing. Whoever isn't listening finds the notification in `GET /api/v1/users/notifications/`.

## Celery tasks

Tasks get ids, not objects, and start after the transaction is saved (`transaction.on_commit`). Email tasks retry 3 times on SMTP errors.

| App | Task | Starts | Why |
|---|---|---|---|
| users | `send_otp_email`, `send_password_reset_email` | register, resend, reset | email is slow and can fail |
| users | `send_welcome_notification` | email confirmed | first notification |
| users | `purge_unverified_users` | daily 03:00 | removes accounts not confirmed in 72 h |
| users | `purge_old_read_notifications` | Sunday 04:00 | removes notifications read over 90 days ago |
| events | `send_registration_confirmation` | register | confirmation |
| events | `notify_participants_event_changed` | date or place changed, event deleted | plans changed; one `send_event_notification` per person |
| events | `promote_from_waitlist` | a seat is freed | the next student gets it and is told (`notify_waitlist_promotion`) |
| events | `send_event_reminders` | every 15 min | events starting in the next 24 h |
| clubs | `notify_president_new_request`, `notify_applicant_decision` | join request, approve or reject | |
| clubs | `broadcast_announcement` | new announcement | tells every member; emails go through `send_club_email` |
| clubs | `expire_stale_join_requests` | daily 03:30 | requests nobody answered in 14 days |
| library | `process_uploaded_file` | upload | checks the real file type, counts pages |
| library | `notify_subject_bookmarkers` | file accepted | tells people who bookmarked the same subject; emails go through `send_library_email` |
| library | `recompute_popular_resources` | daily 02:00 | saves download counters, rebuilds the popular list |
| library | `purge_deleted_resource_files` | daily 03:30 | deletes files 30 days after a soft delete |
| tutoring | `send_booking_confirmation` | booking | tells the student and the tutor |
| tutoring | `notify_students_session_cancelled` | session cancelled | |
| tutoring | `send_session_reminders` | every 10 min | sessions starting within 1 h |
| tutoring | `request_reviews` | hourly | asks for a review after the session |
| abstracts | `abstracts.ping` | every 10 min | health check |

The schedule is `CELERY_BEAT_SCHEDULE` in `settings/base.py`. Reminder tasks save a "sent" time, so running one twice doesn't send twice.

Is Celery alive? `None` here means beat or the worker is down:

```bash
docker compose exec web python manage.py shell -c "from django.core.cache import cache; print(cache.get('abstracts:ping:last'))"
```

## Languages

`UserLanguageMiddleware` picks one language per request:

1. `?lang=ru`
2. the user's `preferred_language`
3. the `Accept-Language` header
4. English

DRF checks the JWT inside the view, after the middleware, so the middleware reads the user id from the token itself and takes the language from Redis. Emails and notifications use the language of the person who receives them.
