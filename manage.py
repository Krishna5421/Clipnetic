#!/usr/bin/env python
"""Django management entry point for Clipnetic."""
import os
import sys


def _requested_settings(argv):
    """Read --settings=... before Django parses the arguments."""
    for index, arg in enumerate(argv):
        if arg.startswith("--settings="):
            return arg.split("=", 1)[1].strip()
        if arg == "--settings" and index + 1 < len(argv):
            return argv[index + 1].strip()
    return ""


def main():
    # `manage.py test` runs with the isolated test settings unless the caller
    # chose a settings module explicitly. Other commands default to development.
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    default_settings = (
        "config.settings.test" if command == "test" else "config.settings.development"
    )
    settings_module = _requested_settings(sys.argv) or default_settings
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", settings_module)

    # Load the root .env file for local use only. The loader skips Vercel and
    # the test/production settings modules.
    from config.env import load_local_env

    load_local_env(os.environ.get("DJANGO_SETTINGS_MODULE", settings_module))

    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:  # pragma: no cover
        raise ImportError(
            "Django is not installed. Install the requirements first: pip install -r requirements.txt"
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
