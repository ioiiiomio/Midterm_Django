# Events Sprint 3 coverage

All 32 original Midterm scenarios have API equivalents. Frozen HTML/model tests remain as additional compatibility regressions.

| Midterm scenario | API regression |
| --- | --- |
| `test_public_list_and_detail` | `test_midterm_api.MidtermAPIRegressionTests.test_public_list_and_detail` |
| `test_filters` | `test_midterm_api.MidtermAPIRegressionTests.test_filters` |
| `test_invalid_filters_display_errors` | `test_midterm_api.MidtermAPIRegressionTests.test_invalid_filters_display_errors` |
| `test_create_and_server_assigned_organizer` | `test_midterm_api.MidtermAPIRegressionTests.test_create_and_server_assigned_organizer` |
| `test_owner_edits_event` | `test_midterm_api.MidtermAPIRegressionTests.test_owner_edits_event` |
| `test_delete_confirmation_then_soft_delete` | `test_midterm_api.MidtermAPIRegressionTests.test_delete_confirmation_then_soft_delete` |
| `test_other_user_cannot_edit_or_delete` | `test_midterm_api.MidtermAPIRegressionTests.test_other_user_cannot_edit_or_delete` |
| `test_admin_can_manage` | `test_midterm_api.MidtermAPIRegressionTests.test_admin_can_manage` |
| `test_staff_alone_does_not_grant_ownership` | `test_midterm_api.MidtermAPIRegressionTests.test_staff_alone_does_not_grant_ownership` |
| `test_mutations_require_login` | `test_midterm_api.MidtermAPIRegressionTests.test_mutations_require_login` |
| `test_get_cannot_register_or_cancel` | `test_midterm_api.MidtermAPIRegressionTests.test_get_cannot_register_or_cancel` |
| `test_csrf_required` | `test_midterm_api.MidtermAPIRegressionTests.test_csrf_required` |
| `test_registration_and_participants` | `test_midterm_api.MidtermAPIRegressionTests.test_registration_and_participants` |
| `test_duplicate_registration_message` | `test_midterm_api.MidtermAPIRegressionTests.test_duplicate_registration_message` |
| `test_duplicate_database_constraint` | `test_midterm_api.MidtermAPIRegressionTests.test_duplicate_database_constraint` |
| `test_full_event` | `test_midterm_api.MidtermAPIRegressionTests.test_full_event` |
| `test_cancel_only_own_registration_and_rejoin` | `test_midterm_api.MidtermAPIRegressionTests.test_cancel_only_own_registration_and_rejoin` |
| `test_cancelling_without_registration_is_safe` | `test_midterm_api.MidtermAPIRegressionTests.test_cancelling_without_registration_is_safe` |
| `test_service_cancellation_frees_place_for_another_student` | `test_midterm_api.MidtermAPIRegressionTests.test_service_cancellation_frees_place_for_another_student` |
| `test_superuser_can_manage` | `test_midterm_api.MidtermAPIRegressionTests.test_superuser_can_manage` |
| `test_admin_pages_and_registration_controls` | `test_midterm_api.MidtermAPIRegressionTests.test_admin_pages_and_registration_controls` |
| `test_started_event_registration_closed` | `test_midterm_api.MidtermAPIRegressionTests.test_started_event_registration_closed` |
| `test_deleted_event_actions_return_404` | `test_midterm_api.MidtermAPIRegressionTests.test_deleted_event_actions_return_404` |
| `test_missing_event_returns_404` | `test_midterm_api.MidtermAPIRegressionTests.test_missing_event_returns_404` |
| `test_form_validation` | `test_midterm_api.MidtermAPIRegressionTests.test_form_validation` |
| `test_unchanged_past_date_can_be_corrected` | `test_midterm_api.MidtermAPIRegressionTests.test_unchanged_past_date_can_be_corrected` |
| `test_invalid_create_does_not_save` | `test_midterm_api.MidtermAPIRegressionTests.test_invalid_create_does_not_save` |
| `test_capacity_cannot_shrink_below_participants` | `test_midterm_api.MidtermAPIRegressionTests.test_capacity_cannot_shrink_below_participants` |
| `test_database_capacity_and_category_constraints` | `test_midterm_api.MidtermAPIRegressionTests.test_database_capacity_and_category_constraints` |
| `test_model_relationships_and_strings` | `test_midterm_api.MidtermAPIRegressionTests.test_model_relationships_and_strings` |
| `test_logged_in_home_navbar_integration` | `test_midterm_api.MidtermAPIRegressionTests.test_logged_in_home_navbar_integration` |
| `test_two_connections_compete_for_last_spot` | `test_api_concurrency.APIRegistrationConcurrencyTests.test_two_connections_compete_for_last_spot` |

API changes from Midterm: lists/details require authentication; participants require organizer/admin; JWT uses Bearer authentication instead of browser CSRF; API discovery replaces navbar assertions. Django admin and frozen browser CSRF tests are retained in test_legacy.py.

Additional coverage: test_i18n.py checks EN/RU/KK API errors, JWT preferred language, category/field labels, all four email templates and in-app content. test_sprint3_rules.py checks every endpoint requires authentication, organizer/admin/registrant visibility, check-in cutoffs and cancellation races, owned collections, waitlist rejoin/FIFO/inactive students, reminder windows and deleted registrations. Existing test_sprint2.py and test_notifications.py verify real Redis TTL/invalidation/rate limits, SMTP retries and partial broadcast retry idempotency.

Run with PostgreSQL and Redis for database locking and cache assertions: `python manage.py test apps.events`. Full repository validation: `ruff check .`, `python manage.py makemigrations --check`, `python manage.py test`.

Translations: change .po files and compile .mo files for en/ru/kk. Event titles/descriptions are user content and are not machine translated. Migration events.0005 changes verbose labels/options only and preserves existing rows.
