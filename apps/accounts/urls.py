from django.urls import path

from . import views

urlpatterns = [
    path("login/", views.login_page, name="account_login"),
    path("logout/", views.logout_view, name="account_logout"),
]
