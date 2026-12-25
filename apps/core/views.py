"""Public pages, health check and friendly error handlers."""
from __future__ import annotations

import logging

from django.core.exceptions import DisallowedHost
from django.db import DatabaseError, connection
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.template.loader import render_to_string
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from apps.shares.constants import (
    GUEST_LIMITS,
    MEMBER_LIMITS,
    SUPPORTED_FORMAT_GROUPS,
    format_bytes,
)

from .context_processors import asset_version

logger = logging.getLogger("clipnetic")

# The landing and about pages share the same static data; build it once.
_PUBLIC_PAGE_CONTEXT = {
    "guest_limits": GUEST_LIMITS,
    "member_limits": MEMBER_LIMITS,
    "format_groups": SUPPORTED_FORMAT_GROUPS,
}


def _render_error(template_name: str, status: int) -> HttpResponse:
    """Render a standalone error page without database or session access."""
    html = render_to_string(template_name, {"ASSET_VERSION": asset_version()})
    return HttpResponse(html, status=status, content_type="text/html; charset=utf-8")


def _api_error(request, status: int, code: str, message: str) -> JsonResponse:
    return JsonResponse({"error": {"code": code, "message": message}}, status=status)


def _path_is_api(request) -> bool:
    return request.path.startswith("/api/")


def bad_request(request, exception=None):
    if _path_is_api(request):
        return _api_error(request, 400, "bad_request", "The request could not be processed.")
    return _render_error("errors/400.html", 400)


def permission_denied(request, exception=None):
    if _path_is_api(request):
        return _api_error(request, 403, "forbidden", "You do not have permission to do that.")
    return _render_error("errors/403.html", 403)


def csrf_failure(request, reason=""):
    if _path_is_api(request):
        return _api_error(
            request,
            403,
            "csrf_failed",
            "Your session expired or the request could not be verified. Refresh the page and try again.",
        )
    return _render_error("errors/403.html", 403)


def page_not_found(request, exception=None):
    if _path_is_api(request):
        return _api_error(request, 404, "not_found", "The requested resource was not found.")
    return _render_error("errors/404.html", 404)


def server_error(request):
    if _path_is_api(request):
        return _api_error(
            request, 500, "server_error", "Something went wrong on our side. Please try again."
        )
    return _render_error("errors/500.html", 500)


def rate_limited(request, exception=None):
    if _path_is_api(request):
        return _api_error(request, 429, "rate_limited", "Too many requests. Please wait and try again.")
    return _render_error("errors/429.html", 429)


@require_GET
def landing(request):
    return render(request, "pages/landing.html", _PUBLIC_PAGE_CONTEXT)


@require_GET
def about(request):
    return render(request, "pages/about.html", _PUBLIC_PAGE_CONTEXT)


@require_GET
@never_cache
def health(request):
    """Lightweight readiness check: verifies the database connection only."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except (DatabaseError, DisallowedHost):
        logger.exception("Health check failed: database unavailable")
        return JsonResponse({"status": "unavailable"}, status=503)
    return JsonResponse({"status": "ok"})


__all__ = [
    "about",
    "bad_request",
    "csrf_failure",
    "format_bytes",
    "health",
    "landing",
    "page_not_found",
    "permission_denied",
    "rate_limited",
    "server_error",
]
