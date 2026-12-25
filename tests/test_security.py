"""Upload validation, quotas, ownership, CSRF and production safety checks."""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured
from django.test import Client, SimpleTestCase
from django.utils import timezone

from apps.shares.models import Share, ShareItem, UploadSession
from apps.storage.client import SupabaseStorage
from config.env import load_local_env
from config.settings.base import database_config_from_url

from .base import PDF_BYTES, PNG_BYTES, ClipneticTestCase

User = get_user_model()
MB = 1024 * 1024
BASE_DIR = Path(settings.BASE_DIR)


class CsrfTests(ClipneticTestCase):
    def test_guest_api_posts_require_csrf(self):
        client = Client(enforce_csrf_checks=True)
        payload = json.dumps({"code_length": 6, "expiry_seconds": 3600})

        missing = client.post("/api/shares/", data=payload, content_type="application/json")
        self.assertEqual(missing.status_code, 403)
        self.assertIn("error", missing.json())

        # Loading any page sets the CSRF cookie used by the frontend.
        page = client.get("/share/")
        self.assertEqual(page.status_code, 200)
        token = client.cookies.get("csrftoken")
        self.assertIsNotNone(token)
        ok = client.post(
            "/api/shares/",
            data=payload,
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token.value,
        )
        self.assertEqual(ok.status_code, 201, ok.content)

    def test_csrf_cookie_is_readable_by_frontend(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        self.assertIn("csrftoken", res.cookies)
        self.assertFalse(res.cookies["csrftoken"]["httponly"])


class DraftOwnershipTests(ClipneticTestCase):
    def test_draft_requires_matching_token(self):
        draft = self.start_share()
        share_id = draft["share_id"]
        url = f"/api/shares/{share_id}/"

        no_token = self.patch_json(url, {"code_length": 4})
        self.assertEqual(no_token.status_code, 403)
        wrong = self.patch_json(url, {"code_length": 4}, HTTP_X_SHARE_TOKEN="wrong-token-value")
        self.assertEqual(wrong.status_code, 403)
        self.assertEqual(wrong.json()["error"]["code"], "forbidden")

        no_text = self.post_json(
            f"{url}items/text/", {"item_type": "text", "content": "x"}
        )
        self.assertEqual(no_text.status_code, 403)
        no_finalize = self.post_json(f"{url}finalize/", {})
        self.assertEqual(no_finalize.status_code, 403)

        # Another visitor cannot read or change the draft.
        other = Client()
        self.assertEqual(other.delete(url).status_code, 403)
        self.assertEqual(
            other.delete(url, HTTP_X_SHARE_TOKEN=draft["draft_token"]).status_code, 200
        )

    def test_token_is_required_for_upload_endpoints(self):
        draft = self.start_share()
        share_id = draft["share_id"]
        token = draft["draft_token"]
        auth = self.authorize_upload(share_id, token, "a.png", PNG_BYTES, "image/png")
        self.assertEqual(auth.status_code, 201)
        upload_id = auth.json()["upload_id"]
        self.assertEqual(
            self.client.post(f"/api/uploads/{upload_id}/complete/").status_code, 403
        )
        self.assertEqual(
            self.client.post(
                f"/api/uploads/{upload_id}/complete/", HTTP_X_SHARE_TOKEN="nope"
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.delete(f"/api/uploads/{upload_id}/").status_code, 403
        )

    def test_management_token_is_separate_from_retrieval(self):
        draft, result = self.make_active_share()
        payload = self.retrieve(result["code"]).json()
        manage_token = result["manage_url"].rstrip("/").rsplit("/", 1)[-1]
        self.assertNotIn(manage_token, json.dumps(payload))
        # The management token is not the draft token either.
        self.assertNotEqual(manage_token, draft["draft_token"])
        self.assertNotEqual(manage_token, result["code"])
        # A random token cannot access management endpoints.
        self.assertEqual(self.client.get("/api/manage/" + "z" * 43 + "/").status_code, 404)
        self.assertEqual(self.client.post("/api/manage/" + "z" * 43 + "/revoke/").status_code, 404)


class UploadValidationTests(ClipneticTestCase):
    def setUp(self):
        super().setUp()
        self.draft = self.start_share()
        self.share_id = self.draft["share_id"]
        self.token = self.draft["draft_token"]

    def auth(self, filename, size, content_type):
        return self.post_json(
            "/api/uploads/authorize/",
            {"share_id": self.share_id, "filename": filename, "size": size, "content_type": content_type},
            HTTP_X_SHARE_TOKEN=self.token,
        )

    def test_executable_and_unknown_extensions_rejected(self):
        for filename in ("virus.exe", "run.bat", "script.sh", "installer.msi", "app.apk", "tool.dll"):
            res = self.auth(filename, 100, "application/octet-stream")
            self.assertEqual(res.status_code, 400, filename)
            self.assertEqual(res.json()["error"]["code"], "unsupported_file_type")
        for filename in ("file.xyz", "noextension", "data.bin", "page.svg"):
            res = self.auth(filename, 100, "")
            self.assertEqual(res.status_code, 400, filename)
            self.assertEqual(res.json()["error"]["code"], "unsupported_file_type")

    def test_mime_mismatch_rejected(self):
        res = self.auth("photo.png", 100, "text/html")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["code"], "mime_mismatch")
        # Generic and empty hints are allowed.
        self.assertEqual(self.auth("photo.png", 100, "application/octet-stream").status_code, 201)
        self.assertEqual(self.auth("photo2.png", 100, "").status_code, 201)

    def test_size_bounds(self):
        self.assertEqual(self.auth("a.png", 0, "image/png").json()["error"]["code"], "file_empty")
        too_big = self.auth("a.png", 10 * MB + 1, "image/png")
        self.assertEqual(too_big.status_code, 413)
        self.assertEqual(too_big.json()["error"]["code"], "file_too_large")
        negative = self.auth("a.png", -5, "image/png")
        self.assertEqual(negative.status_code, 400)

    def test_filename_is_sanitized(self):
        res = self.auth("../../etc/passwd.png", len(PNG_BYTES), "image/png")
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(res.json()["filename"], "passwd.png")
        share = Share.objects.get(pk=self.share_id)
        session = UploadSession.objects.get(share=share)
        self.assertTrue(session.object_path.startswith(f"shares/{share.id.hex}/"))

    def test_complete_without_upload_is_rejected(self):
        auth = self.auth("a.png", len(PNG_BYTES), "image/png").json()
        res = self.client.post(
            f"/api/uploads/{auth['upload_id']}/complete/", HTTP_X_SHARE_TOKEN=self.token
        )
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.json()["error"]["code"], "upload_incomplete")

    def test_forged_signature_is_rejected_and_object_deleted(self):
        res = self.upload_file(self.share_id, self.token, "fake.png", b"not really a png file", "image/png")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["code"], "invalid_file_content")
        self.assertEqual(self.storage.objects, {})
        self.assertEqual(ShareItem.objects.filter(share_id=self.share_id).count(), 0)

    def test_pdf_signature_checked(self):
        res = self.upload_file(self.share_id, self.token, "fake.pdf", b"just text", "application/pdf")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["code"], "invalid_file_content")

    def test_uploaded_size_must_match_authorized_size(self):
        auth = self.auth("a.png", len(PNG_BYTES), "image/png").json()
        self.storage.simulate_upload(auth["upload_url"], PNG_BYTES + b"extra", auth["content_type"])
        res = self.client.post(
            f"/api/uploads/{auth['upload_id']}/complete/", HTTP_X_SHARE_TOKEN=self.token
        )
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["code"], "upload_size_mismatch")

    def test_stored_content_type_must_match(self):
        auth = self.auth("a.png", len(PNG_BYTES), "image/png").json()
        self.storage.simulate_upload(auth["upload_url"], PNG_BYTES, "text/html")
        res = self.client.post(
            f"/api/uploads/{auth['upload_id']}/complete/", HTTP_X_SHARE_TOKEN=self.token
        )
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["code"], "invalid_file_content")

    def test_aborted_upload_cleans_object(self):
        auth = self.auth("a.png", len(PNG_BYTES), "image/png").json()
        self.storage.simulate_upload(auth["upload_url"], PNG_BYTES, auth["content_type"])
        res = self.client.delete(
            f"/api/uploads/{auth['upload_id']}/", HTTP_X_SHARE_TOKEN=self.token
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(self.storage.objects, {})

    def test_active_share_cannot_be_abandoned_with_draft_token(self):
        draft = self.start_share(code_length=4)
        self.add_text(draft["share_id"], draft["draft_token"], "x")
        finalized = self.finalize(draft["share_id"], draft["draft_token"])
        self.assertEqual(finalized.status_code, 200, finalized.content)
        # The draft token is cleared at finalization, so it can no longer change the share.
        res = self.client.delete(
            f"/api/shares/{draft['share_id']}/", HTTP_X_SHARE_TOKEN=draft["draft_token"]
        )
        self.assertIn(res.status_code, (403, 409))
        self.assertEqual(Share.objects.get(pk=draft["share_id"]).status, Share.Status.ACTIVE)
        patched = self.patch_json(
            f"/api/shares/{draft['share_id']}/",
            {"expiry_seconds": 300},
            HTTP_X_SHARE_TOKEN=draft["draft_token"],
        )
        self.assertIn(patched.status_code, (403, 409))
        self.assertEqual(Share.objects.get(pk=draft["share_id"]).expiry_seconds, 3600)


class QuotaTests(ClipneticTestCase):
    def setUp(self):
        super().setUp()
        self.draft = self.start_share()
        self.share_id = self.draft["share_id"]
        self.token = self.draft["draft_token"]

    def upload_png(self, name):
        return self.upload_file(self.share_id, self.token, name, PNG_BYTES, "image/png")

    def test_guest_file_count_limit(self):
        for index in range(5):
            res = self.upload_png(f"img{index}.png")
            self.assertEqual(res.status_code, 200, res.content)
        sixth = self.upload_file(self.share_id, self.token, "img5.png", PNG_BYTES, "image/png")
        self.assertEqual(sixth.status_code, 400)
        self.assertEqual(sixth.json()["error"]["code"], "too_many_files")

    def test_guest_combined_size_limit(self):
        self.add_text(self.share_id, self.token, "x" * 1000)
        res = self.post_json(
            "/api/uploads/authorize/",
            {
                "share_id": self.share_id,
                "filename": "big.zip",
                "size": 10 * MB - 500,
                "content_type": "application/zip",
            },
            HTTP_X_SHARE_TOKEN=self.token,
        )
        self.assertEqual(res.status_code, 413)
        self.assertEqual(res.json()["error"]["code"], "combined_size_exceeded")

    def test_text_and_code_item_limits(self):
        too_big = self.add_text(self.share_id, self.token, "a" * (MB + 1), item_type="text")
        self.assertEqual(too_big.status_code, 413)
        self.assertEqual(too_big.json()["error"]["code"], "item_too_large")
        too_big_code = self.add_text(self.share_id, self.token, "a" * (MB + 1), item_type="code")
        self.assertEqual(too_big_code.status_code, 413)

        empty = self.add_text(self.share_id, self.token, "", item_type="text")
        self.assertEqual(empty.status_code, 400)
        self.assertEqual(empty.json()["error"]["code"], "empty_content")

        wrong_type = self.add_text(self.share_id, self.token, "x", item_type="image")
        self.assertEqual(wrong_type.status_code, 400)
        self.assertEqual(wrong_type.json()["error"]["code"], "invalid_item_type")

        non_string = self.post_json(
            f"/api/shares/{self.share_id}/items/text/",
            {"item_type": "text", "content": 12345},
            HTTP_X_SHARE_TOKEN=self.token,
        )
        self.assertEqual(non_string.status_code, 400)

    def test_guest_cannot_pick_48_hours(self):
        res = self.post_json(
            "/api/shares/", {"code_length": 6, "expiry_seconds": 48 * 3600}
        )
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["code"], "invalid_expiry")

    def test_invalid_code_length_and_expiry(self):
        res = self.post_json("/api/shares/", {"code_length": 5, "expiry_seconds": 3600})
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["code"], "invalid_code_length")
        res = self.post_json("/api/shares/", {"code_length": 6, "expiry_seconds": 120})
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["code"], "invalid_expiry")


class TextPreservationTests(ClipneticTestCase):
    def test_text_and_code_are_stored_exactly(self):
        content = (
            "line one  \r\n"
            "\tindented with tab\n"
            "    four spaces\n"
            "\n"
            "unicode: héllo ✓ 日本語 😀\n"
            "<script>alert('xss')</script> &amp; {{ 7*7 }}\n"
            "trailing spaces   "
        )
        draft, result = self.make_active_share(content=content, item_type="code")
        payload = self.retrieve(result["code"]).json()
        self.assertEqual(payload["items"][0]["content"], content)
        item = ShareItem.objects.get(share_id=draft["share_id"])
        self.assertEqual(item.content, content)
        self.assertEqual(item.size_bytes, len(content.encode("utf-8")))
        self.assertEqual(item.mime_type, "text/plain")

    def test_large_text_under_limit_is_preserved(self):
        content = ("abc\t " * 100000) + "end"
        self.assertLessEqual(len(content.encode("utf-8")), MB)
        draft, result = self.make_active_share(content=content, item_type="text")
        payload = self.retrieve(result["code"]).json()
        self.assertEqual(payload["items"][0]["content"], content)


class ContentExpiryTests(ClipneticTestCase):
    def test_content_urls_stop_after_expiry(self):
        draft, result = self.make_active_share()
        payload = self.retrieve(result["code"]).json()
        zip_url = payload["zip_url"]
        self.assertEqual(self.client.get(zip_url).status_code, 200)
        Share.objects.filter(pk=draft["share_id"]).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        expired = self.client.get(zip_url)
        self.assertEqual(expired.status_code, 410)
        self.assertIn("text/html", expired["Content-Type"])

    def test_zip_for_share_with_missing_storage_object_fails_before_streaming(self):
        draft = self.start_share()
        uploaded = self.upload_file(
            draft["share_id"], draft["draft_token"], "a.png", PNG_BYTES, "image/png"
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.content)
        result = self.finalize(draft["share_id"], draft["draft_token"]).json()
        payload = self.retrieve(result["code"]).json()
        self.storage.objects.clear()
        res = self.client.get(payload["zip_url"])
        self.assertEqual(res.status_code, 502)
        self.assertIn("text/html", res["Content-Type"])


class DatabaseConfigurationTests(SimpleTestCase):
    def test_only_postgresql_urls_are_accepted(self):
        with self.assertRaisesMessage(ImproperlyConfigured, "PostgreSQL"):
            database_config_from_url("sqlite:///db.sqlite3")
        with self.assertRaisesMessage(ImproperlyConfigured, "empty"):
            database_config_from_url("   ")
        with self.assertRaisesMessage(ImproperlyConfigured, "host"):
            database_config_from_url("postgresql://user:pw@/postgres")

    def test_transaction_pooler_url_is_parsed(self):
        config = database_config_from_url(
            "postgresql://postgres.abcdefgh:p%40ss@aws-0-eu-central-1.pooler.supabase.com:6543/postgres"
        )
        self.assertEqual(config["ENGINE"], "django.db.backends.postgresql")
        self.assertEqual(config["NAME"], "postgres")
        self.assertEqual(config["USER"], "postgres.abcdefgh")
        self.assertEqual(config["PASSWORD"], "p@ss")
        self.assertEqual(config["HOST"], "aws-0-eu-central-1.pooler.supabase.com")
        self.assertEqual(config["PORT"], "6543")
        self.assertTrue(config["DISABLE_SERVER_SIDE_CURSORS"])
        # Bounded reuse per warm serverless instance, with health checks on reuse.
        self.assertEqual(config["CONN_MAX_AGE"], 300)
        self.assertTrue(config["CONN_HEALTH_CHECKS"])
        self.assertEqual(config["OPTIONS"]["sslmode"], "require")

    def test_connection_reuse_can_be_disabled(self):
        with patch.dict(os.environ, {"DATABASE_CONN_MAX_AGE": "0"}):
            config = database_config_from_url(
                "postgresql://postgres:pw@aws-0-ap-northeast-1.pooler.supabase.com:6543/postgres"
            )
        self.assertEqual(config["CONN_MAX_AGE"], 0)
        self.assertFalse(config["CONN_HEALTH_CHECKS"])

    def test_direct_connection_keeps_server_side_cursors(self):
        config = database_config_from_url(
            "postgresql://postgres:pw@db.example.com:5432/postgres?sslmode=verify-full"
        )
        self.assertFalse(config["DISABLE_SERVER_SIDE_CURSORS"])
        self.assertEqual(config["OPTIONS"]["sslmode"], "verify-full")

    def test_quoted_url_is_accepted(self):
        config = database_config_from_url('  "postgresql://u:p@db.example.com:5432/postgres"  ')
        self.assertEqual(config["HOST"], "db.example.com")


class LocalEnvLoadingTests(SimpleTestCase):
    def test_dotenv_is_skipped_on_vercel_and_for_production_and_test_settings(self):
        with tempfile.NamedTemporaryFile("w", suffix=".env", delete=False, encoding="utf-8") as handle:
            handle.write("CLIPNETIC_DOTENV_PROBE=loaded\n")
            path = Path(handle.name)
        saved = {key: os.environ.pop(key) for key in ("VERCEL", "VERCEL_ENV", "VERCEL_URL") if key in os.environ}
        try:
            os.environ.pop("CLIPNETIC_DOTENV_PROBE", None)
            with patch.dict(os.environ, {"VERCEL": "1"}):
                self.assertFalse(load_local_env("config.settings.development", path))
            self.assertFalse(load_local_env("config.settings.production", path))
            self.assertFalse(load_local_env("config.settings.test", path))
            self.assertNotIn("CLIPNETIC_DOTENV_PROBE", os.environ)
            self.assertTrue(load_local_env("config.settings.development", path))
            self.assertEqual(os.environ.get("CLIPNETIC_DOTENV_PROBE"), "loaded")
        finally:
            os.environ.pop("CLIPNETIC_DOTENV_PROBE", None)
            os.environ.update(saved)
            path.unlink(missing_ok=True)


class SupabaseKeyHeaderTests(SimpleTestCase):
    def test_opaque_secret_key_uses_apikey_header_only(self):
        storage = SupabaseStorage("https://project.supabase.co", "sb_secret_example", "bucket")
        headers = storage._auth_headers()
        self.assertEqual(headers["apikey"], "sb_secret_example")
        self.assertNotIn("Authorization", headers)

    def test_legacy_service_role_jwt_uses_both_headers(self):
        key = "eyJhbGciOiJIUzI1NiJ9.payload.signature"
        storage = SupabaseStorage("https://project.supabase.co", key, "bucket")
        headers = storage._auth_headers()
        self.assertEqual(headers["apikey"], key)
        self.assertEqual(headers["Authorization"], f"Bearer {key}")


class ProductionSafetyTests(ClipneticTestCase):
    REQUIRED = {
        "DJANGO_SECRET_KEY": "s" * 50,
        "CLIPNETIC_HMAC_KEY": "h" * 40,
        "DATABASE_URL": "postgresql://user:pass@db.example.com:6543/postgres?sslmode=require",
        "DJANGO_ALLOWED_HOSTS": "clipnetic.example.com",
        "DJANGO_CSRF_TRUSTED_ORIGINS": "https://clipnetic.example.com",
        "SUPABASE_URL": "https://project.supabase.co",
        "SUPABASE_SERVICE_ROLE_KEY": "service-role-key",
        "GOOGLE_CLIENT_ID": "google-client-id",
        "GOOGLE_CLIENT_SECRET": "google-client-secret",
        "CRON_SECRET": "cron-secret",
    }

    def _run_import(self, env_overrides, remove=()):
        env = dict(os.environ)
        for key in list(self.REQUIRED) + ["VERCEL_URL", "DJANGO_SETTINGS_MODULE"]:
            env.pop(key, None)
        env.update(env_overrides)
        for key in remove:
            env.pop(key, None)
        return subprocess.run(
            [sys.executable, "-c", "import config.settings.production as p; print(p.DATABASES['default']['ENGINE'])"],
            cwd=str(BASE_DIR),
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def test_production_fails_closed_without_required_env(self):
        result = self._run_import({})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ImproperlyConfigured", result.stderr)
        self.assertIn("Missing required production environment variable", result.stderr)

    def test_production_requires_postgresql_url(self):
        env = {key: value for key, value in self.REQUIRED.items() if key != "DATABASE_URL"}
        result = self._run_import(env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("DATABASE_URL", result.stderr)

    def test_production_rejects_non_postgres_url(self):
        env = dict(self.REQUIRED)
        env["DATABASE_URL"] = "sqlite:///db.sqlite3"
        result = self._run_import(env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("PostgreSQL", result.stderr)

    def test_production_uses_postgresql_when_configured(self):
        result = self._run_import(self.REQUIRED)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("django.db.backends.postgresql", result.stdout)

    def test_production_settings_never_fall_back_to_sqlite(self):
        source = (BASE_DIR / "config" / "settings" / "production.py").read_text(encoding="utf-8")
        self.assertNotIn("sqlite3", source)
        self.assertIn('required("DATABASE_URL")', source)

    def test_production_required_secret_lengths(self):
        env = dict(self.REQUIRED)
        env["DJANGO_SECRET_KEY"] = "short"
        result = self._run_import(env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("DJANGO_SECRET_KEY", result.stderr)
        env = dict(self.REQUIRED)
        env["CLIPNETIC_HMAC_KEY"] = "short"
        result = self._run_import(env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("CLIPNETIC_HMAC_KEY", result.stderr)

    def test_production_requires_https_supabase_url(self):
        env = dict(self.REQUIRED)
        env["SUPABASE_URL"] = "http://project.supabase.co"
        result = self._run_import(env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("HTTPS", result.stderr)
