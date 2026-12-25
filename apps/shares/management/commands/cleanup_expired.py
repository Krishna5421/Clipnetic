"""Run the Clipnetic cleanup pass manually or from a scheduled task."""
from __future__ import annotations

import json

from django.core.management.base import BaseCommand

from apps.shares.cleanup import cleanup_expired


class Command(BaseCommand):
    help = "Expire old shares, abort stale drafts and delete confirmed storage objects."

    def handle(self, *args, **options):
        summary = cleanup_expired()
        self.stdout.write(json.dumps(summary, indent=2))
