"""Security headers for every HTML and API response."""
from __future__ import annotations

from django.conf import settings


class SecurityHeadersMiddleware:
    """Adds a strict Content Security Policy and related headers.

    The frontend uses only external same-origin scripts and styles, so no
    'unsafe-inline' or 'unsafe-eval' sources are allowed. Supabase is allowed
    only for direct signed uploads and signed file display.
    """

    def __init__(self, get_response):
        self.get_response = get_response
        supabase = getattr(settings, "SUPABASE_ORIGIN", "") or ""
        supabase_source = f" {supabase}" if supabase else ""
        # The policy is identical for every response, so build it once.
        self.csp = (
            "default-src 'self'; "
            "script-src 'self'; "
            "style-src 'self'; "
            f"img-src 'self' data: blob:{supabase_source}; "
            f"media-src 'self' blob:{supabase_source}; "
            f"frame-src 'self'{supabase_source}; "
            f"connect-src 'self'{supabase_source}; "
            "font-src 'self'; "
            "object-src 'none'; "
            "base-uri 'self'; "
            "form-action 'self' https://accounts.google.com; "
            "frame-ancestors 'none'"
        )

    def __call__(self, request):
        response = self.get_response(request)
        response.setdefault("Content-Security-Policy", self.csp)
        response.setdefault(
            "Permissions-Policy",
            "camera=(), microphone=(), geolocation=(), payment=()",
        )
        response.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        response.setdefault("X-Content-Type-Options", "nosniff")
        return response
