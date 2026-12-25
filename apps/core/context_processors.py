"""Template context shared by every page."""
from __future__ import annotations

import functools
import hashlib
from pathlib import Path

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


@functools.lru_cache(maxsize=1)
def asset_version() -> str:
    """Cache-busting token for static files.

    Hashes the relative name and bytes of every file in the static directory.
    It is computed once per process, changes whenever an asset changes, and
    stays the same across deployments that do not touch static files. Versioned
    assets can therefore be cached by the browser and CDN for a long time.
    """
    static_root = Path(settings.BASE_DIR) / "static"
    digest = hashlib.md5(usedforsecurity=False)
    try:
        for path in sorted(static_root.rglob("*")):
            if not path.is_file():
                continue
            digest.update(path.relative_to(static_root).as_posix().encode("utf-8"))
            digest.update(path.read_bytes())
    except OSError:
        return "1"
    return digest.hexdigest()[:12]


def site(request):
    return {
        "SITE_NAME": "Clipnetic",
        "SITE_TAGLINE": "Copy. Connect. Share.",
        "GOOGLE_OAUTH_ENABLED": _google_oauth_enabled(),
        "ASSET_VERSION": asset_version(),
    }
