"""django-allauth adapter for Google-only sign-in.

Google Sign-In creates ordinary user accounts. It never grants staff or
superuser privileges.
"""
from __future__ import annotations

from allauth.socialaccount.adapter import DefaultSocialAccountAdapter


class ClipneticSocialAccountAdapter(DefaultSocialAccountAdapter):
    def is_open_for_signup(self, request, sociallogin):
        return True

    def populate_user(self, request, sociallogin, data):
        user = super().populate_user(request, sociallogin, data)
        user.is_staff = False
        user.is_superuser = False
        user.is_active = True
        return user

    def save_user(self, request, sociallogin, form=None):
        user = super().save_user(request, sociallogin, form)
        if user.is_staff or user.is_superuser:
            user.is_staff = False
            user.is_superuser = False
            user.save(update_fields=["is_staff", "is_superuser"])
        return user
