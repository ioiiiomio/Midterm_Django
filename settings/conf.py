from decouple import Csv, config


ENV_ID = config("CAMPUS_ENV_ID", cast=str)
SECRET_KEY = config("CAMPUS_SECRET_KEY", cast=str)
ALLOWED_HOSTS = config("CAMPUS_ALLOWED_HOSTS", cast=Csv(), default="")

# for database postgreSQL
DB_NAME = config("CAMPUS_DB_NAME", cast=str, default="")
DB_USER = config("CAMPUS_DB_USER", cast=str, default="")
DB_PASSWORD = config("CAMPUS_DB_PASSWORD", cast=str, default="")
DB_HOST = config("CAMPUS_DB_HOST", cast=str, default="localhost")
DB_PORT = config("CAMPUS_DB_PORT", cast=int, default="5432")

# Redis: db 0 = cache, db 1 = Celery broker and results
CACHE_REDIS_URL = config("CAMPUS_REDIS_URL", cast=str, default="redis://127.0.0.1:6379/0")
CELERY_REDIS_URL = config(
    "CAMPUS_CELERY_BROKER_URL", cast=str, default="redis://127.0.0.1:6379/1"
)

# Email (Mailpit in Docker, console backend locally)
MAIL_HOST = config("CAMPUS_EMAIL_HOST", cast=str, default="localhost")
MAIL_PORT = config("CAMPUS_EMAIL_PORT", cast=int, default=1025)

TRUSTED_PROXIES = config("CAMPUS_TRUSTED_PROXIES", cast=Csv(), default="")
