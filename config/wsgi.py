"""WSGI entry point used by Vercel."""
import os

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.production")

# Local-only helper: it refuses to read .env on Vercel and for the production
# settings module, so a deployed app never picks up a developer's file.
from config.env import load_local_env  # noqa: E402

load_local_env(os.environ.get("DJANGO_SETTINGS_MODULE", ""))

from django.core.wsgi import get_wsgi_application  # noqa: E402

application = get_wsgi_application()
