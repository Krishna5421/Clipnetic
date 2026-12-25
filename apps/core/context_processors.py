"""Template context shared by every page."""
from __future__ import annotations

from django.conf import settings


def _google_oauth_enabled() -> bool:
    """True only when allauth has a Google client ID and secret to use.

    Reads the same places allauth does: SOCIALACCOUNT_PROVIDERS["google"]["APP"]
    (used by production and test settings) and the GOOGLE_CLIENT_ID /
    GOOGLE_CLIENT_SECRET settings (used by base settings).
    """
    providers = getattr(settings, "SOCIALACCOUNT_PROVIDERS", None) or {}
    google = providers.get("google") or {}
    app = google.get("APP") or {}
    client_id = app.get("client_id") or getattr(settings, "GOOGLE_CLIENT_ID", None)
    secret = app.get("secret") or getattr(settings, "GOOGLE_CLIENT_SECRET", None)
    return bool(client_id and secret)


def site(request):
    return {
        "SITE_NAME": "Clipnetic",
        "SITE_TAGLINE": "Copy. Connect. Share.",
        "GOOGLE_OAUTH_ENABLED": _google_oauth_enabled(),
    }
