"""Sign-in page, secure logout and signed-in account page."""
from __future__ import annotations

from django.conf import settings
from django.contrib.auth import logout as django_logout
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from apps.shares import services


def _safe_next(request) -> str:
    candidate = request.GET.get("next") or ""
    if candidate and url_has_allowed_host_and_scheme(
        candidate, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return candidate
    return ""


@require_GET
@never_cache
def login_page(request):
    if request.user.is_authenticated:
        return redirect(_safe_next(request) or settings.LOGIN_REDIRECT_URL)
    response = render(request, "authentication/login.html", {"next": _safe_next(request)})
    response["Cache-Control"] = "private, no-store"
    return response


@require_POST
def logout_view(request):
    django_logout(request)
    response = redirect("landing")
    response["Cache-Control"] = "private, no-store"
    return response


@require_GET
@login_required
@never_cache
def account_page(request):
    shares = services.list_owned_shares(request.user)
    return render(request, "pages/account.html", {"account_shares": shares})
