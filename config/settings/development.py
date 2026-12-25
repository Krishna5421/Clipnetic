"""Local development settings.

The root .env file is loaded here first, before base settings read any value.
Development uses Supabase PostgreSQL and refuses to start without DATABASE_URL,
so SQLite can never be chosen by accident. Set CLIPNETIC_ALLOW_SQLITE=1 to use
an offline SQLite file on purpose. Production always uses PostgreSQL.
"""
from __future__ import annotations

# The loader skips Vercel and the production/test settings modules. Importing
# base below reads environment variables, so this call must come first.
from config.env import load_local_env

load_local_env(__name__)

from django.core.exceptions import ImproperlyConfigured  # noqa: E402

from .base import *  # noqa: F401,F403,E402
from .base import BASE_DIR, database_config_from_url, env, env_bool, env_list  # noqa: E402

DEBUG = True

SECRET_KEY = env("DJANGO_SECRET_KEY", "dev-only-insecure-secret-key-change-me")
CLIPNETIC_HMAC_KEY = env("CLIPNETIC_HMAC_KEY", "dev-only-insecure-hmac-key-change-me-0000")
CRON_SECRET = env("CRON_SECRET", "dev-cron-secret")

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,.localhost")
CSRF_TRUSTED_ORIGINS = env_list(
    "DJANGO_CSRF_TRUSTED_ORIGINS",
    "http://localhost:8000,http://127.0.0.1:8000,http://localhost:3000,http://127.0.0.1:3000",
)

DATABASE_URL = (env("DATABASE_URL") or "").strip()
if DATABASE_URL:
    DATABASES = {"default": database_config_from_url(DATABASE_URL)}
elif env_bool("CLIPNETIC_ALLOW_SQLITE", False):
    # Deliberate offline mode, for example on a plane. Never used in production.
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }
else:
    raise ImproperlyConfigured(
        "DATABASE_URL is not set. Local development uses Supabase PostgreSQL. "
        "Add DATABASE_URL to .env (use the Supabase pooler URI with port 6543), "
        "or set CLIPNETIC_ALLOW_SQLITE=1 to use an offline SQLite file on purpose."
    )

ACCOUNT_DEFAULT_HTTP_PROTOCOL = "http"
