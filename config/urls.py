"""Root URL configuration for Clipnetic."""
from django.urls import include, path

from apps.accounts import views as account_views

urlpatterns = [
    path("", include("apps.core.urls")),
    path("", include("apps.shares.urls")),
    path("accounts/", include("apps.accounts.urls")),
    path("accounts/", include("allauth.urls")),
    path("account/", account_views.account_page, name="account"),
    path("api/", include("apps.api.urls")),
]

handler400 = "apps.core.views.bad_request"
handler403 = "apps.core.views.permission_denied"
handler404 = "apps.core.views.page_not_found"
handler500 = "apps.core.views.server_error"
