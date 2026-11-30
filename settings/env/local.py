from settings.base import *  # noqa


DEBUG = True

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}

# Emails are printed to the console (runserver / celery worker output)
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
