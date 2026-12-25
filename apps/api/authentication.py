"""Session authentication that enforces CSRF for every unsafe request.

DRF's stock SessionAuthentication only checks CSRF for logged-in users.
Clipnetic also accepts guest requests, so CSRF is enforced for anonymous
API calls as well.
"""
from __future__ import annotations

from rest_framework.authentication import SessionAuthentication


class CsrfSessionAuthentication(SessionAuthentication):
    def authenticate(self, request):
        # Always run Django's CSRF check for unsafe methods, even for guests.
        self.enforce_csrf(request)
        user = getattr(request._request, "user", None)
        if not user or not getattr(user, "is_active", False):
            return None
        return (user, None)
