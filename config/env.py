"""Local .env loading for Clipnetic.

The root .env file is read only for local development. Vercel deployments never
read it: they receive their values from the project's environment variables, and
a file that is missing from the build would silently change production.
"""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = BASE_DIR / ".env"

# Settings modules that must never inherit a local .env file.
HERMETIC_SUFFIXES = (".test", ".production")


def is_deployment() -> bool:
    """True when the code runs on Vercel (production or preview)."""
    return bool(
        os.environ.get("VERCEL")
        or os.environ.get("VERCEL_ENV")
        or os.environ.get("VERCEL_URL")
    )


def load_local_env(settings_module: str | None = None, path: Path | None = None) -> bool:
    """Load the root .env file into os.environ for local development.

    Returns True when a file was loaded. Existing environment variables always
    win, so values exported in the shell are never overwritten by the file.
    """
    module = (settings_module or os.environ.get("DJANGO_SETTINGS_MODULE") or "").strip()
    if is_deployment():
        return False
    if module.endswith(HERMETIC_SUFFIXES):
        return False

    target = path or ENV_FILE
    if not target.is_file():
        return False

    # Imported lazily so a missing optional dependency cannot break settings
    # that do not need the file at all.
    from dotenv import load_dotenv

    return bool(load_dotenv(dotenv_path=target, override=False, encoding="utf-8"))
