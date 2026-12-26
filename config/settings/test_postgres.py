"""Test settings against a real PostgreSQL database.

Use this to verify PostgreSQL-specific behavior such as row locking with
SELECT ... FOR UPDATE. Point CLIPNETIC_TEST_POSTGRES_URL at a disposable
test database. Never point it at production data.
"""
from __future__ import annotations

import os

from django.core.exceptions import ImproperlyConfigured

from .base import database_config_from_url
from .test import *  # noqa: F401,F403

_url = os.environ.get("CLIPNETIC_TEST_POSTGRES_URL", "").strip()
if not _url:
    raise ImproperlyConfigured(
        "CLIPNETIC_TEST_POSTGRES_URL is required for PostgreSQL tests."
    )

_db = database_config_from_url(_url)
# Tests open short-lived connections; do not reuse them.
_db["CONN_MAX_AGE"] = 0
_db["CONN_HEALTH_CHECKS"] = False
# "GMT" is built into PostgreSQL and needs no timezone files. It matches UTC.
_db["TIME_ZONE"] = "GMT"
DATABASES = {"default": _db}
TIME_ZONE = "GMT"
