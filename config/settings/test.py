"""Isolated test settings.

Tests run against an in-memory SQLite database (test environment only). Supabase
Storage is replaced by an in-memory fake through dependency injection in tests.
Production settings never use SQLite or fake storage.
"""
from __future__ import annotations

from .base import *  # noqa: F401,F403

DEBUG = False
SECRET_KEY = "test-secret-key-not-for-production-use-only-000000000000"
CLIPNETIC_HMAC_KEY = "test-hmac-key-not-for-production-use-only-0000000000"
CRON_SECRET = "test-cron-secret"

ALLOWED_HOSTS = ["testserver", "localhost", "127.0.0.1"]
CSRF_TRUSTED_ORIGINS = ["http://testserver"]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    }
}

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

# Give allauth a configured provider so the login template renders the Google form.
GOOGLE_CLIENT_ID = "test-google-client-id"
GOOGLE_CLIENT_SECRET = "test-google-client-secret"
SOCIALACCOUNT_PROVIDERS["google"]["APP"] = {
    "client_id": GOOGLE_CLIENT_ID,
    "secret": GOOGLE_CLIENT_SECRET,
    "key": "",
}

SUPABASE_URL = "https://test-project.supabase.co"
SUPABASE_SERVICE_ROLE_KEY = "test-service-role-key"
SUPABASE_STORAGE_BUCKET = "clipnetic-shares"
SUPABASE_ORIGIN = "https://test-project.supabase.co"

ACCOUNT_DEFAULT_HTTP_PROTOCOL = "http"
SECURE_SSL_REDIRECT = False

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"null": {"class": "logging.NullHandler"}},
    "root": {"handlers": ["null"], "level": "CRITICAL"},
}
