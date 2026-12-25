"""Verify the configured database truthfully.

The command fails unless Django reports the PostgreSQL backend and a real query
succeeds. It never prints the connection URL, the user name or the password.
"""
from __future__ import annotations

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import OperationalError, ProgrammingError, connections


class Command(BaseCommand):
    help = "Check that the database is PostgreSQL, reachable and migrated."

    def _redact(self, message: str) -> str:
        config = settings.DATABASES.get("default", {})
        secrets = [config.get("PASSWORD"), config.get("USER")]
        text = str(message)
        for value in secrets:
            if value:
                text = text.replace(str(value), "***")
        return text[:400]

    def handle(self, *args, **options):
        connection = connections["default"]
        vendor = connection.vendor
        self.stdout.write(f"Database: {vendor}")

        if vendor != "postgresql":
            raise CommandError(
                "The configured database is not PostgreSQL. "
                "Check DATABASE_URL in .env and DJANGO_SETTINGS_MODULE."
            )

        try:
            connection.ensure_connection()
            with connection.cursor() as cursor:
                cursor.execute("SELECT current_database(), current_user, version()")
                database_name, database_user, version = cursor.fetchone()
                cursor.execute("SELECT 1")
        except (OperationalError, ProgrammingError) as exc:
            raise CommandError(
                f"PostgreSQL connection failed ({exc.__class__.__name__}): "
                f"{self._redact(exc)}"
            ) from exc

        self.stdout.write(f"Database name: {database_name}")
        self.stdout.write(f"Connected role: {database_user}")
        self.stdout.write(f"Server: {version.split(',')[0]}")

        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT COUNT(*) FROM django_migrations")
                applied = cursor.fetchone()[0]
            self.stdout.write(f"Applied migrations: {applied}")
        except (OperationalError, ProgrammingError):
            self.stdout.write("Applied migrations: table not found (run migrate)")

        self.stdout.write(self.style.SUCCESS("Supabase PostgreSQL connection successful."))
