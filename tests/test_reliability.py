"""Reliability regression tests: navigation scope, page markup and expiry cost."""
from __future__ import annotations

from datetime import timedelta
from html.parser import HTMLParser

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from apps.core.context_processors import asset_version
from apps.shares.models import Share

from .base import ClipneticTestCase

User = get_user_model()


class _PageStructure(HTMLParser):
    """Collect the ancestors of selected data attributes without a browser."""

    VOID = {
        "area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr",
    }
    TARGETS = ("data-qr-modal", "data-qr-image", "data-qr-link", "data-qr-close")

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []
        self.ancestors: dict[str, list[list[str]]] = {}

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        names = set(values)
        for target in self.TARGETS:
            if target in names:
                self.ancestors.setdefault(target, []).append(list(self.stack))
        if tag not in self.VOID:
            marker = f"{tag}#{values['id']}" if values.get("id") else f"{tag}.{values.get('class', '')}"
            self.stack.append(marker)

    def handle_endtag(self, tag):
        if tag in self.VOID:
            return
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index].split("#")[0].split(".")[0] == tag:
                del self.stack[index:]
                break


class NavigationScopeTests(TestCase):
    def test_every_layout_page_has_an_asset_version_marker(self):
        for path in ("/", "/about/", "/share/", "/access/", "/accounts/login/"):
            html = self.client.get(path).content.decode("utf-8")
            self.assertIn(
                f'<meta name="asset-version" content="{asset_version()}">',
                html,
                path,
            )

    def test_only_landing_marks_a_partial_page_script(self):
        landing = self.client.get("/").content.decode("utf-8")
        self.assertIn("js/landing.js", landing)
        self.assertIn("data-page-script", landing)
        for path in ("/share/", "/access/", "/manage/not-a-token/", "/s/not-a-token/"):
            html = self.client.get(path).content.decode("utf-8")
            self.assertNotIn("data-page-script", html, path)
        user = User.objects.create_user(username="nav@example.com", email="nav@example.com")
        self.client.force_login(user)
        account = self.client.get("/account/").content.decode("utf-8")
        self.assertNotIn("data-page-script", account)

    def test_send_page_qr_controls_are_outside_the_builder_root(self):
        html = self.client.get("/share/").content.decode("utf-8")
        parser = _PageStructure()
        parser.feed(html)
        for target in ("data-qr-modal", "data-qr-image", "data-qr-link", "data-qr-close"):
            self.assertIn(target, parser.ancestors, target)
            for ancestors in parser.ancestors[target]:
                self.assertFalse(
                    any(item.startswith("div#send-app") for item in ancestors),
                    f"{target} must not be inside #send-app",
                )


class AccountExpiryReliabilityTests(ClipneticTestCase):
    def setUp(self):
        super().setUp()
        self.user = User.objects.create_user(
            username="expiry@example.com", email="expiry@example.com", password="x"
        )
        self.client.force_login(self.user)
        now = timezone.now()
        self.share = Share.objects.create(
            user=self.user,
            code_length=6,
            expiry_seconds=3600,
            status=Share.Status.ACTIVE,
            is_complete=True,
            activated_at=now - timedelta(hours=2),
            expires_at=now - timedelta(hours=1),
            code_digest="old-code-digest",
            link_token_digest="old-link-digest",
            item_count=1,
            total_size=64,
        )

    def test_account_page_expires_without_waiting_for_storage(self):
        res = self.client.get("/account/")
        self.assertEqual(res.status_code, 200)
        self.share.refresh_from_db()
        self.assertEqual(self.share.status, Share.Status.EXPIRED)
        self.assertEqual(self.share.code_digest, "")
        self.assertEqual(self.share.link_token_digest, "")
        self.assertEqual(self.storage.delete_calls, [])

    def test_account_api_reports_expired_share_without_storage_calls(self):
        res = self.client.get("/api/account/")
        self.assertEqual(res.status_code, 200, res.content)
        shares = res.json()["shares"]
        self.assertEqual(shares[0]["id"], str(self.share.pk))
        self.assertEqual(shares[0]["status"], "expired")
        self.assertFalse(shares[0]["can_revoke"])
        self.assertEqual(self.storage.delete_calls, [])
