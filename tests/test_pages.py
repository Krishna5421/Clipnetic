"""Interface and page tests: required copy, structure, headers and static assets."""
from __future__ import annotations

import re

from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.shares.models import Share

from .base import ClipneticTestCase

User = get_user_model()


class LandingPageTests(TestCase):
    def setUp(self):
        self.response = self.client.get("/")
        self.html = self.response.content.decode("utf-8")

    def test_landing_renders(self):
        self.assertEqual(self.response.status_code, 200)

    def test_required_hero_heading_and_text(self):
        h1 = re.search(r"<h1[^>]*>(.*?)</h1>", self.html, flags=re.S)
        self.assertIsNotNone(h1)
        heading = " ".join(re.sub(r"<[^>]+>", " ", h1.group(1)).split())
        self.assertEqual(heading, "YOUR CONTENT. CONNECTED EVERYWHERE.")
        # Original small label and left-side copy are restored.
        self.assertIn('class="eyebrow">COPY. CONNECT. SHARE.</p>', self.html)
        self.assertIn(
            "Share text, code, images and files between your devices. Generate a secure sharing code or link, access your content from anywhere and keep your digital resources within reach.",
            self.html,
        )
        self.assertRegex(self.html, r'<a class="btn btn-primary btn-lg" href="/share/">SEND CONTENT</a>')
        self.assertRegex(self.html, r'<a class="btn btn-secondary btn-lg" href="/access/">ACCESS SHARED CONTENT</a>')
        for point in (
            "No account required",
            "4/6-digit sharing codes",
            "Sharing links and QR codes",
        ):
            self.assertIn(point, self.html)

    def test_hero_has_interactive_sharing_orbit(self):
        self.assertIn("data-orbit-stage", self.html)
        for content_type in ("images", "text", "code", "files"):
            self.assertIn('data-orbit-card="' + content_type + '"', self.html)
            self.assertIn("orbit-card--" + content_type, self.html)
            self.assertIn("orbit-link--" + content_type, self.html)
        self.assertEqual(len(re.findall(r'<button type="button" class="orbit-card[^"]*"[^>]*aria-pressed="false"', self.html)), 4)
        self.assertIn("orbit-hub", self.html)
        # The illustration is interactive, so it is not hidden from assistive tech.
        self.assertIn('role="group" aria-label="Clipnetic sharing orbit.', self.html)

    def test_two_action_cards_with_exact_buttons(self):
        self.assertIn("Send Content", self.html)
        self.assertIn("Access Shared Content", self.html)
        self.assertRegex(self.html, r'<a class="action-card" href="/share/"')
        self.assertRegex(self.html, r'<a class="action-card" href="/access/"')
        self.assertRegex(self.html, r'>Start Sharing</span>')
        self.assertRegex(self.html, r'>Access Content</span>')
        self.assertIn("Share files, images, text and code with a secure access code.", self.html)
        self.assertIn(
            "Retrieve shared content using an access code or private sharing link.",
            self.html,
        )

    def test_copy_describes_an_online_clipboard_not_temporary_storage(self):
        about_html = self.client.get("/about/").content.decode("utf-8")
        combined = (self.html + about_html).lower()
        self.assertNotIn("temporary storage", combined)
        self.assertNotIn("temporary sharing", self.html.lower())
        self.assertIn("online clipboard", about_html.lower())
        self.assertIn("cross-device access", self.html.lower())
        self.assertIn("time-limited", self.html.lower())

    def test_required_sections_exist(self):
        for anchor in (
            'id="how-it-works"',
            'id="content-types"',
            'id="code-sharing"',
            'id="cross-device"',
            'id="privacy"',
            'id="why"',
        ):
            self.assertIn(anchor, self.html)
        # No pool of unverifiable claims.
        lower = self.html.lower()
        for banned in ("testimonial", "trusted by", "million users", "5-star", "★"):
            self.assertNotIn(banned, lower)

    def test_limits_are_shown_honestly(self):
        self.assertIn("10.0 MB", self.html)
        self.assertIn("50.0 MB", self.html)
        self.assertIn("25.0 MB", self.html)
        self.assertIn("24 hours", self.html)
        self.assertIn("48 hours", self.html)

    def test_theme_lamp_is_present(self):
        self.assertIn("data-lamp", self.html)
        self.assertIn("Pull the chain to switch to light theme", self.html)
        self.assertIn("theme-init.js", self.html)
        # Separate parts: fixed fixture, extending chain, pull handle, bulb glow.
        fixture = self.html.index('class="lamp-fixture"')
        chain = self.html.index('class="lamp-chain"')
        pull = self.html.index('class="lamp-pull"')
        self.assertLess(fixture, chain)
        self.assertLess(chain, pull)
        self.assertIn('class="lamp-glow"', self.html)
        self.assertIn('class="lamp-bulb"', self.html)
        self.assertNotIn('class="lamp-btn"', self.html)
        # First-time hint next to the lamp.
        self.assertIn("Pull to switch theme", self.html)
        self.assertIn("data-lamp-hint", self.html)

    def test_landing_animations_are_attached(self):
        self.assertIn("/static/js/landing.js", self.html)
        self.assertIn("data-orbit-card", self.html)
        self.assertIn("data-reveal", self.html)
        self.assertIn("data-reveal-group", self.html)


class AccessPageTests(TestCase):
    def setUp(self):
        self.response = self.client.get("/access/")
        self.html = self.response.content.decode("utf-8")

    def test_access_page_copy(self):
        self.assertEqual(self.response.status_code, 200)
        self.assertRegex(self.html, r"<h1>\s*ACCESS SHARED CONTENT\s*</h1>")
        self.assertIn(
            "Enter the 4-digit or 6-digit access code provided by the sender to view the shared content.",
            self.html,
        )
        self.assertRegex(self.html, r">Retrieve Content</button>")
        self.assertIn(
            "have an access code? Request it from the person who shared the content.",
            self.html,
        )
        self.assertIn("data-access-form", self.html)
        self.assertIn("data-access-result", self.html)

    def test_access_code_length_toggle_defaults_to_four(self):
        self.assertIn('data-code-length="4"', self.html)
        self.assertRegex(self.html, r'name="code_length" value="4" checked data-code-length')
        self.assertRegex(self.html, r'name="code_length" value="6" data-code-length')
        self.assertIn(">4 Digits</span>", self.html)
        self.assertIn(">6 Digits</span>", self.html)
        self.assertIn("class=\"code-length-thumb\"", self.html)

    def test_access_code_digit_boxes(self):
        # Six boxes exist; the last two are revealed by CSS in 6-digit mode.
        self.assertEqual(len(re.findall(r'<input class="code-box[^"]*"[^>]*data-code-box', self.html)), 6)
        self.assertEqual(len(re.findall(r'<input class="code-box code-box--extra"', self.html)), 2)
        self.assertIn('inputmode="numeric"', self.html)
        self.assertRegex(self.html, r'<button type="submit"[^>]*data-access-submit disabled>Retrieve Content</button>')
        self.assertNotIn('placeholder="Enter access code"', self.html)

    def test_access_page_loads_scripts_as_external_files(self):
        self.assertIn("/static/js/access.js", self.html)
        self.assertIn("/static/js/share-view.js", self.html)


class SendPageTests(ClipneticTestCase):
    def test_send_page_for_guest(self):
        res = self.client.get("/share/")
        self.assertEqual(res.status_code, 200)
        html = res.content.decode("utf-8")
        self.assertIn("Send Content", html)
        self.assertIn('data-max-total="10485760"', html)
        self.assertIn('data-max-file="10485760"', html)
        self.assertIn('data-max-files="5"', html)
        self.assertIn('data-max-text="1048576"', html)
        self.assertIn('data-max-code="1048576"', html)
        self.assertIn("5 Minutes", html)
        self.assertIn("24 Hours", html)
        self.assertNotIn("48 Hours", html)
        self.assertIn('value="3600" selected', html)
        self.assertIn("Generate Access Code", html)
        self.assertIn("/static/js/send.js", html)

    def test_send_page_for_signed_in_member(self):
        user = User.objects.create_user(username="u1", email="u1@example.com", password="x")
        self.client.force_login(user)
        res = self.client.get("/share/")
        html = res.content.decode("utf-8")
        self.assertIn('data-max-total="52428800"', html)
        self.assertIn('data-max-file="26214400"', html)
        self.assertIn('data-max-files="10"', html)
        self.assertIn("48 Hours", html)
        self.assertIn("Signed in", html)

    def test_send_page_has_no_inline_script_or_style(self):
        html = self.client.get("/share/").content.decode("utf-8")
        self.assertEqual(_inline_scripts(html), [])


class PrivatePageTests(ClipneticTestCase):
    def test_link_page_is_private(self):
        res = self.client.get("/s/" + "a" * 43 + "/")
        self.assertEqual(res.status_code, 200)
        html = res.content.decode("utf-8")
        self.assertIn("SHARED CONTENT", html)
        self.assertIn('name="robots" content="noindex, nofollow"', html)
        self.assertEqual(res["Cache-Control"], "private, no-store")
        self.assertEqual(res["Referrer-Policy"], "no-referrer")
        self.assertIn("/static/js/link.js", html)

    def test_manage_page_is_private(self):
        res = self.client.get("/manage/" + "b" * 43 + "/")
        self.assertEqual(res.status_code, 200)
        html = res.content.decode("utf-8")
        self.assertIn("MANAGE SHARE", html)
        self.assertIn('name="robots" content="noindex, nofollow"', html)
        self.assertEqual(res["Cache-Control"], "private, no-store")
        self.assertIn("/static/js/manage.js", html)


class AuthAndAccountPageTests(TestCase):
    def test_login_page_uses_google_only(self):
        res = self.client.get("/accounts/login/")
        self.assertEqual(res.status_code, 200)
        html = res.content.decode("utf-8")
        self.assertIn("Sign in to Clipnetic", html)
        self.assertIn("Continue with Google", html)
        self.assertIn("accounts/google/login", html)
        self.assertIn('method="post"', html)
        self.assertIn("private, no-store", res["Cache-Control"])
        # No password field is offered.
        self.assertNotIn('type="password"', html)

    def test_account_page_requires_login(self):
        res = self.client.get("/account/")
        self.assertEqual(res.status_code, 302)
        self.assertIn("/accounts/login/", res["Location"])

    def test_account_page_for_signed_in_user(self):
        from datetime import timedelta

        from django.utils import timezone

        user = User.objects.create_user(
            username="person", email="person@example.com", password="x", first_name="Pat"
        )
        now = timezone.now()
        Share.objects.create(
            user=user,
            code_length=6,
            expiry_seconds=3600,
            status=Share.Status.ACTIVE,
            is_complete=True,
            activated_at=now,
            expires_at=now + timedelta(hours=1),
            item_count=2,
            total_size=2048,
        )
        Share.objects.create(
            user=user,
            code_length=6,
            expiry_seconds=3600,
            status=Share.Status.EXPIRED,
            item_count=1,
            total_size=1024,
        )
        self.client.force_login(user)
        res = self.client.get("/account/")
        self.assertEqual(res.status_code, 200)
        html = res.content.decode("utf-8")
        self.assertIn("person@example.com", html)
        self.assertIn("Your recent shares", html)
        self.assertIn("data-revoke-share", html)
        self.assertIn("Delete My Account", html)
        self.assertIn("Sign Out", html)

    def test_logout_requires_post(self):
        user = User.objects.create_user(username="p2", email="p2@example.com", password="x")
        self.client.force_login(user)
        self.assertEqual(self.client.get("/accounts/logout/").status_code, 405)
        res = self.client.post("/accounts/logout/")
        self.assertEqual(res.status_code, 302)
        self.assertEqual(self.client.get("/account/").status_code, 302)

    def test_google_signup_never_grants_staff(self):
        from types import SimpleNamespace

        from apps.accounts.adapters import ClipneticSocialAccountAdapter

        adapter = ClipneticSocialAccountAdapter()
        sociallogin = SimpleNamespace(user=User())
        user = adapter.populate_user(
            None,
            sociallogin,
            {"email": "g3@example.com", "first_name": "G", "last_name": "User", "username": "g3"},
        )
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertTrue(user.is_active)
        self.assertEqual(user.email, "g3@example.com")


class ErrorAndHealthTests(TestCase):
    def test_health_check(self):
        res = self.client.get("/health/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json(), {"status": "ok"})

    def test_custom_404_page(self):
        res = self.client.get("/this-page-does-not-exist/")
        self.assertEqual(res.status_code, 404)
        html = res.content.decode("utf-8")
        self.assertIn("Page not found", html)
        self.assertIn("Go Home", html)

    def test_api_404_is_json(self):
        res = self.client.get("/api/does-not-exist/")
        self.assertEqual(res.status_code, 404)
        self.assertEqual(res.json()["error"]["code"], "not_found")

    def test_error_pages_are_standalone(self):
        # Error templates do not extend the main layout or touch the database.
        from pathlib import Path

        from django.conf import settings

        base = Path(settings.BASE_DIR) / "templates" / "errors" / "base_error.html"
        text = base.read_text(encoding="utf-8")
        self.assertNotIn("{% extends", text)
        self.assertNotIn("csrftoken", text)
        self.assertIn("theme-init.js", text)
        self.assertIn("css/app.css", text)


class SecurityHeaderTests(TestCase):
    def test_csp_is_strict(self):
        res = self.client.get("/")
        csp = res["Content-Security-Policy"]
        self.assertIn("default-src 'self'", csp)
        self.assertIn("script-src 'self'", csp)
        self.assertIn("style-src 'self'", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertIn("object-src 'none'", csp)
        self.assertIn("form-action 'self' https://accounts.google.com", csp)
        self.assertNotIn("unsafe-inline", csp)
        self.assertNotIn("unsafe-eval", csp)
        self.assertEqual(res["X-Content-Type-Options"], "nosniff")
        self.assertIn("camera=()", res["Permissions-Policy"])

    def test_landing_has_no_inline_scripts(self):
        html = self.client.get("/").content.decode("utf-8")
        self.assertEqual(_inline_scripts(html), [])
        self.assertEqual(re.findall(r'\sstyle="', html), [])

    def test_pages_have_no_inline_styles(self):
        for path in ("/access/", "/share/", "/about/", "/accounts/login/", "/s/" + "a" * 43 + "/", "/manage/" + "b" * 43 + "/"):
            html = self.client.get(path).content.decode("utf-8")
            self.assertEqual(re.findall(r'\sstyle="', html), [], path)


class StaticAssetTests(TestCase):
    EXPECTED = [
        "css/app.css",
        "js/theme-init.js",
        "js/common.js",
        "js/theme.js",
        "js/landing.js",
        "js/share-view.js",
        "js/send.js",
        "js/access.js",
        "js/link.js",
        "js/manage.js",
        "js/account.js",
        "icons/favicon.svg",
        "icons/logo-icon.svg",
        "icons/logo-full.svg",
    ]

    def test_all_static_assets_exist(self):
        from django.contrib.staticfiles import finders

        for relative in self.EXPECTED:
            self.assertIsNotNone(finders.find(relative), relative)

    def test_default_dark_theme_and_light_override_in_css(self):
        from django.contrib.staticfiles import finders
        from pathlib import Path

        css = Path(finders.find("css/app.css")).read_text(encoding="utf-8")
        for color in (
            "#101412", "#171D19", "#1D2721", "#263329", "#45C78A", "#B7DC78", "#8BE3B2", "#F4F6F0",
            "#F7F9F5", "#EDF2EB", "#18231C", "#68766C", "#DCE5DC", "#269B65", "#8BBE55",
        ):
            self.assertIn(color, css)

    def test_theme_preference_is_saved_and_restored(self):
        from django.contrib.staticfiles import finders
        from pathlib import Path

        init_js = Path(finders.find("js/theme-init.js")).read_text(encoding="utf-8")
        theme_js = Path(finders.find("js/theme.js")).read_text(encoding="utf-8")
        css = Path(finders.find("css/app.css")).read_text(encoding="utf-8")
        self.assertIn("clipnetic-theme", init_js)
        self.assertIn("localStorage", init_js)
        self.assertIn("localStorage", theme_js)
        # Pointer drag pulls: capture, move, release and cancel are handled.
        self.assertIn("pointerdown", theme_js)
        self.assertIn("pointermove", theme_js)
        self.assertIn("pointerup", theme_js)
        self.assertIn("pointercancel", theme_js)
        self.assertIn("setPointerCapture", theme_js)
        # Keyboard pull (hold Space or Enter), reduced motion and lamp state.
        self.assertIn("keydown", theme_js)
        self.assertIn("keyup", theme_js)
        self.assertIn("prefers-reduced-motion", theme_js)
        self.assertIn("aria-pressed", theme_js)
        # A click does not toggle the theme; only a completed pull does.
        self.assertNotIn("toggleTheme", theme_js)
        self.assertIn("completePull", theme_js)
        click_block = theme_js.split('handle.addEventListener("click"', 1)[1].split("}", 1)[0]
        self.assertIn("preventDefault", click_block)
        # Only the small pull handle receives touch input; the page still scrolls.
        lamp_css = css.split("/* Lamp theme switch", 1)[1].split("/* Header and navigation", 1)[0]
        self.assertEqual(lamp_css.count("touch-action: none"), 1)
        pull_css = lamp_css.split(".lamp-pull {", 1)[1].split("}", 1)[0]
        self.assertIn("touch-action: none", pull_css)
        # The whole lamp wrapper is never translated or scaled.
        self.assertNotIn("translateY(var(--lamp-pull", lamp_css)
        self.assertIn("height: calc(34px + var(--lamp-pull, 0px))", lamp_css)
        self.assertIn("lamp.is-used .lamp-hint", lamp_css)
        landing_js = Path(finders.find("js/landing.js")).read_text(encoding="utf-8")
        self.assertIn("IntersectionObserver", landing_js)
        self.assertIn("prefers-reduced-motion", landing_js)
        self.assertIn("visibilitychange", landing_js)
        self.assertIn("reveal-ready", landing_js)
        # Content is hidden only after landing.js adds a class, so it stays
        # visible if JavaScript fails.
        reveal_css = css.split("/* Scroll reveal", 1)[1]
        self.assertIn(".reveal-ready {", reveal_css)
        self.assertNotIn("[data-reveal]", reveal_css)

    def test_code_viewer_uses_text_content_not_html(self):
        from django.contrib.staticfiles import finders
        from pathlib import Path

        share_js = Path(finders.find("js/share-view.js")).read_text(encoding="utf-8")
        self.assertIn("pre.textContent = item.content", share_js)
        self.assertNotIn("innerHTML", share_js)
        self.assertNotIn("eval(", share_js)

    def test_no_syntax_highlighting_library_is_loaded(self):
        from django.conf import settings
        from pathlib import Path

        static_dir = Path(settings.BASE_DIR) / "static"
        for path in static_dir.rglob("*.js"):
            text = path.read_text(encoding="utf-8")
            for banned in ("highlight.js", "prism", "hljs", "CodeMirror"):
                self.assertNotIn(banned, text, str(path))


def _inline_scripts(html: str):
    """Return script tags that have no src attribute (inline JavaScript)."""
    tags = re.findall(r"<script\b[^>]*>", html, flags=re.IGNORECASE)
    return [tag for tag in tags if "src=" not in tag.lower()]
