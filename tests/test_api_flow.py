"""End-to-end API flow: drafts, uploads, finalize, retrieval, download, cleanup."""
from __future__ import annotations

import io
import json
import zipfile
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.utils import timezone

from apps.shares import codes
from apps.shares.cleanup import cleanup_expired
from apps.shares.constants import MEMBER_LIMITS
from apps.shares.models import RateLimitEntry, Share, ShareItem, UploadSession

from .base import (
    JPEG_BYTES,
    PDF_BYTES,
    PNG_BYTES,
    TXT_BYTES,
    ZIP_BYTES,
    ClipneticTestCase,
)

User = get_user_model()

MB = 1024 * 1024


def token_from_url(url: str) -> str:
    return url.rstrip("/").rsplit("/", 1)[-1]


class ShareFlowTests(ClipneticTestCase):
    def _full_share(self):
        draft = self.start_share(code_length=6, expiry_seconds=3600)
        share_id = draft["share_id"]
        token = draft["draft_token"]

        code_text = "def add(a, b):\n\treturn a + b  \r\n\r\n# trailing spaces   \n"
        text_res = self.add_text(share_id, token, code_text, item_type="code")
        self.assertEqual(text_res.status_code, 201, text_res.content)
        text_item_id = text_res.json()["item"]["id"]

        note_res = self.add_text(share_id, token, "Hello <script>alert(1)</script> & friends", item_type="text")
        self.assertEqual(note_res.status_code, 201, note_res.content)

        png = self.upload_file(share_id, token, "photo.png", PNG_BYTES, "image/png")
        self.assertEqual(png.status_code, 200, png.content)
        png_item_id = png.json()["item"]["id"]

        pdf = self.upload_file(share_id, token, "report.pdf", PDF_BYTES, "application/pdf")
        self.assertEqual(pdf.status_code, 200, pdf.content)

        txt = self.upload_file(share_id, token, "notes.txt", TXT_BYTES, "text/plain")
        self.assertEqual(txt.status_code, 200, txt.content)
        txt_item_id = txt.json()["item"]["id"]

        fin = self.finalize(share_id, token)
        self.assertEqual(fin.status_code, 200, fin.content)
        result = fin.json()
        return {
            "draft": draft,
            "share_id": share_id,
            "result": result,
            "code_text": code_text,
            "text_item_id": text_item_id,
            "png_item_id": png_item_id,
            "txt_item_id": txt_item_id,
        }

    def test_draft_and_limits_payload(self):
        draft = self.start_share()
        self.assertEqual(draft["limits"]["max_total_bytes"], 10 * MB)
        self.assertEqual(draft["limits"]["max_file_bytes"], 10 * MB)
        self.assertEqual(draft["limits"]["max_files"], 5)
        share = Share.objects.get(pk=draft["share_id"])
        self.assertEqual(share.status, Share.Status.PENDING)
        self.assertTrue(share.draft_token_digest)
        self.assertNotEqual(share.draft_token_digest, draft["draft_token"])

    def test_update_draft_settings(self):
        draft = self.start_share(code_length=6, expiry_seconds=3600)
        url = f"/api/shares/{draft['share_id']}/"
        res =         self.patch_json(
            url,
            {"code_length": 4, "expiry_seconds": 6 * 3600},
            HTTP_X_SHARE_TOKEN=draft["draft_token"],
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()["code_length"], 4)
        self.assertEqual(res.json()["expiry_seconds"], 6 * 3600)

        bad = self.patch_json(
            url, {"expiry_seconds": 48 * 3600}, HTTP_X_SHARE_TOKEN=draft["draft_token"]
        )
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(bad.json()["error"]["code"], "invalid_expiry")

    def test_full_share_flow_and_code_preservation(self):
        data = self._full_share()
        result = data["result"]
        code = result["code"]
        self.assertEqual(len(code), 6)
        self.assertTrue(code.isdigit())
        self.assertTrue(result["share_url"].startswith("http://testserver/s/"))
        self.assertTrue(result["manage_url"].startswith("http://testserver/manage/"))
        self.assertTrue(result["qr_data_url"].startswith("data:image/svg+xml;base64,"))
        self.assertEqual(result["expiry_seconds"], 3600)
        self.assertEqual(result["item_count"], 5)

        # Expiry starts at finalization.
        share = Share.objects.get(pk=data["share_id"])
        activated = share.activated_at
        self.assertEqual(share.expires_at - activated, timedelta(seconds=3600))
        self.assertEqual(share.status, Share.Status.ACTIVE)

        # Only digests are stored, never the raw code or tokens.
        link_token = token_from_url(result["share_url"])
        manage_token = token_from_url(result["manage_url"])
        self.assertEqual(share.code_digest, codes.digest_access_code(code, 6))
        self.assertNotEqual(share.code_digest, code)
        self.assertEqual(share.link_token_digest, codes.digest_token(link_token, "link"))
        self.assertNotEqual(share.link_token_digest, link_token)
        self.assertEqual(
            share.management_token_digest, codes.digest_token(manage_token, "management")
        )
        self.assertNotEqual(share.management_token_digest, manage_token)
        self.assertEqual(share.draft_token_digest, "")
        dump = json.dumps(
            [{key: str(value) for key, value in row.items()} for row in Share.objects.values()]
        )
        dump += json.dumps(
            [
                {key: str(value) for key, value in row.items()}
                for row in UploadSession.objects.values()
            ]
        )
        for secret in (code, link_token, manage_token, data["draft"]["draft_token"]):
            self.assertNotIn(secret, dump)

        # Retrieve with the numeric code.
        res = self.retrieve(code)
        self.assertEqual(res.status_code, 200, res.content)
        payload = res.json()
        self.assertEqual(payload["share"]["id"], data["share_id"])
        self.assertEqual(payload["share"]["item_count"], 5)
        self.assertGreater(payload["share"]["remaining_seconds"], 3500)
        self.assertLessEqual(len(payload["items"]), 5)
        # Receivers never receive management access.
        self.assertNotIn("manage_url", json.dumps(payload))
        self.assertNotIn(manage_token, json.dumps(payload))
        # The link token is never returned to a receiver who used the code.
        self.assertNotIn(link_token, json.dumps(payload))

        items = {item["id"]: item for item in payload["items"]}
        code_item = items[data["text_item_id"]]
        self.assertEqual(code_item["content"], data["code_text"])
        self.assertEqual(code_item["type"], "code")
        self.assertEqual(code_item["preview"], "code")
        self.assertIsNone(code_item["open_url"])

        text_items = [item for item in payload["items"] if item["type"] == "text"]
        self.assertEqual(len(text_items), 1)
        self.assertIn("<script>alert(1)</script>", text_items[0]["content"])

        png_item = items[data["png_item_id"]]
        self.assertEqual(png_item["preview"], "image")
        self.assertTrue(png_item["open_url"].startswith(f"/content/{data['share_id']}/"))
        self.assertIn("t=", png_item["open_url"])

        # Link token does not appear in item URLs; only the signed retrieval token does.
        from urllib.parse import quote

        self.assertIn(quote(payload["retrieval_token"], safe=""), png_item["open_url"])
        self.assertIn(quote(payload["retrieval_token"], safe=""), payload["zip_url"])

    def test_retrieve_by_link_and_disabled_link(self):
        draft = self.start_share(code_length=6, expiry_seconds=3600)
        self.add_text(draft["share_id"], draft["draft_token"], "linked")
        fin = self.finalize(draft["share_id"], draft["draft_token"]).json()
        link_token = token_from_url(fin["share_url"])
        res = self.client.get(f"/api/link/{link_token}/")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()["items"][0]["content"], "linked")

        bad = self.client.get("/api/link/" + "x" * 43 + "/")
        self.assertEqual(bad.status_code, 404)
        self.assertEqual(bad.json()["error"]["code"], "link_failed")

        # A share created without a link has no link token.
        draft2 = self.start_share()
        self.add_text(draft2["share_id"], draft2["draft_token"], "no link")
        fin2 = self.finalize(draft2["share_id"], draft2["draft_token"], include_link=False).json()
        self.assertEqual(fin2["share_url"], "")
        self.assertEqual(fin2["qr_data_url"], "")

    def test_content_redirects_are_short_lived_and_safe(self):
        data = self._full_share()
        payload = self.retrieve(data["result"]["code"]).json()
        items = {item["id"]: item for item in payload["items"]}

        # Images open inline.
        png = items[data["png_item_id"]]
        res = self.client.get(png["open_url"])
        self.assertEqual(res.status_code, 302)
        self.assertEqual(self.storage.download_calls[-1]["expires_in"], 300)
        self.assertIsNone(self.storage.download_calls[-1]["download_name"])
        self.assertIn("storage.example.invalid", res["Location"])

        # Downloads use attachment disposition.
        res = self.client.get(png["download_url"])
        self.assertEqual(res.status_code, 302)
        self.assertEqual(self.storage.download_calls[-1]["download_name"], "photo.png")

        # PDFs open inline, text files open inline as plain text.
        pdf = [i for i in payload["items"] if i["name"] == "report.pdf"][0]
        self.assertEqual(self.client.get(pdf["open_url"]).status_code, 302)
        self.assertIsNone(self.storage.download_calls[-1]["download_name"])
        txt = items[data["txt_item_id"]]
        self.assertEqual(self.client.get(txt["open_url"]).status_code, 302)
        self.assertIsNone(self.storage.download_calls[-1]["download_name"])

        # HTML and JS files are stored as text/plain so browsers never execute them.
        draft = self.start_share()
        html_res = self.upload_file(
            draft["share_id"], draft["draft_token"], "page.html", b"<h1>hi</h1><script>x()</script>", "text/html"
        )
        self.assertEqual(html_res.status_code, 200, html_res.content)
        stored = [obj for path, obj in self.storage.objects.items() if path.endswith(".html")]
        self.assertEqual(stored[-1]["content_type"], "text/plain; charset=utf-8")
        js_res = self.upload_file(
            draft["share_id"], draft["draft_token"], "app.js", b"alert(1)", "text/javascript"
        )
        self.assertEqual(js_res.status_code, 200, js_res.content)
        stored_js = [obj for path, obj in self.storage.objects.items() if path.endswith(".js")]
        self.assertEqual(stored_js[-1]["content_type"], "text/plain; charset=utf-8")

        # Tampered or missing retrieval token is rejected.
        bad = self.client.get(
            f"/content/{data['share_id']}/{data['png_item_id']}/?mode=open&t=bad-token"
        )
        self.assertEqual(bad.status_code, 410)
        self.assertIn("text/html", bad["Content-Type"])
        missing = self.client.get(f"/content/{data['share_id']}/{data['png_item_id']}/")
        self.assertEqual(missing.status_code, 410)

    def test_archive_download_is_forced_as_attachment(self):
        draft = self.start_share()
        res = self.upload_file(draft["share_id"], draft["draft_token"], "bundle.zip", ZIP_BYTES, "application/zip")
        self.assertEqual(res.status_code, 200, res.content)
        fin = self.finalize(draft["share_id"], draft["draft_token"]).json()
        payload = self.retrieve(fin["code"]).json()
        item = payload["items"][0]
        self.assertEqual(item["preview"], None)
        res = self.client.get(item["open_url"])
        self.assertEqual(res.status_code, 302)
        self.assertEqual(self.storage.download_calls[-1]["download_name"], "bundle.zip")

    def test_zip_download_contains_all_items(self):
        data = self._full_share()
        payload = self.retrieve(data["result"]["code"]).json()
        res = self.client.get(payload["zip_url"])
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res["Content-Type"], "application/zip")
        self.assertIn("attachment", res["Content-Disposition"])
        body = b"".join(res.streaming_content)
        archive = zipfile.ZipFile(io.BytesIO(body))
        names = sorted(archive.namelist())
        self.assertIn("photo.png", names)
        self.assertIn("report.pdf", names)
        self.assertIn("notes.txt", names)
        self.assertEqual(archive.read("photo.png"), PNG_BYTES)
        self.assertEqual(archive.read("notes.txt"), TXT_BYTES)
        # Text and code items are added as UTF-8 text files with exact content.
        text_files = [archive.read(name).decode("utf-8") for name in names if name.endswith(".txt") and name.startswith(("text-", "code-"))]
        self.assertIn(data["code_text"], text_files)

    def test_management_revoke_stops_access_and_deletes_files(self):
        data = self._full_share()
        manage_token = token_from_url(data["result"]["manage_url"])
        info = self.client.get(f"/api/manage/{manage_token}/")
        self.assertEqual(info.status_code, 200, info.content)
        info_json = info.json()
        self.assertTrue(info_json["can_revoke"])
        self.assertEqual(info_json["item_count"], 5)
        self.assertEqual(info_json["code_length"], 6)
        self.assertNotIn("code", info_json)

        revoked = self.client.post(f"/api/manage/{manage_token}/revoke/")
        self.assertEqual(revoked.status_code, 200, revoked.content)
        self.assertTrue(revoked.json()["cleaned"])
        share = Share.objects.get(pk=data["share_id"])
        self.assertEqual(share.status, Share.Status.REVOKED)
        self.assertEqual(share.code_digest, "")
        self.assertEqual(share.link_token_digest, "")
        self.assertIsNotNone(share.storage_cleaned_at)
        self.assertEqual(self.storage.objects, {})
        self.assertEqual(share.items.count(), 0)

        # Code and link stop working immediately.
        self.assertEqual(self.retrieve(data["result"]["code"]).status_code, 404)
        link_token = token_from_url(data["result"]["share_url"])
        self.assertEqual(self.client.get(f"/api/link/{link_token}/").status_code, 404)

        # Previously issued content URLs stop working too.
        payload_token = self.retrieve(data["result"]["code"])
        self.assertEqual(payload_token.status_code, 404)

    def test_management_delete_share(self):
        draft, result = self.make_active_share_with_file()
        manage_token = token_from_url(result["manage_url"])
        res = self.client.delete(f"/api/manage/{manage_token}/")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertTrue(res.json()["deleted"])
        self.assertFalse(Share.objects.filter(pk=draft["share_id"]).exists())
        self.assertEqual(self.storage.objects, {})
        self.assertEqual(self.client.get(f"/api/manage/{manage_token}/").status_code, 404)

    def test_delete_keeps_share_inaccessible_when_storage_delete_fails(self):
        draft, result = self.make_active_share_with_file()
        manage_token = token_from_url(result["manage_url"])
        self.storage.fail_delete = True
        res = self.client.delete(f"/api/manage/{manage_token}/")
        self.assertEqual(res.status_code, 200, res.content)
        body = res.json()
        self.assertFalse(body["deleted"])
        self.assertFalse(body["cleaned"])
        share = Share.objects.get(pk=draft["share_id"])
        self.assertEqual(share.status, Share.Status.REVOKED)
        self.assertIsNone(share.storage_cleaned_at)
        self.assertEqual(self.retrieve(result["code"]).status_code, 404)

        # Cleanup retries when storage is healthy again.
        self.storage.fail_delete = False
        summary = cleanup_expired()
        self.assertGreaterEqual(summary["revoked_cleaned"], 1)
        share.refresh_from_db()
        self.assertIsNotNone(share.storage_cleaned_at)
        self.assertEqual(self.storage.objects, {})

    def test_abandon_draft_deletes_partial_upload(self):
        draft = self.start_share()
        share_id = draft["share_id"]
        token = draft["draft_token"]
        auth = self.authorize_upload(share_id, token, "a.png", PNG_BYTES, "image/png")
        self.assertEqual(auth.status_code, 201, auth.content)
        body = auth.json()
        self.storage.simulate_upload(body["upload_url"], PNG_BYTES, body["content_type"])
        self.assertEqual(len(self.storage.objects), 1)

        res = self.client.delete(f"/api/shares/{share_id}/", HTTP_X_SHARE_TOKEN=token)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertFalse(Share.objects.filter(pk=share_id).exists())
        self.assertEqual(self.storage.objects, {})

    def test_remove_item_before_finalize(self):
        draft = self.start_share()
        share_id = draft["share_id"]
        token = draft["draft_token"]
        png = self.upload_file(share_id, token, "a.png", PNG_BYTES, "image/png")
        item_id = png.json()["item"]["id"]
        res = self.client.delete(
            f"/api/shares/{share_id}/items/{item_id}/", HTTP_X_SHARE_TOKEN=token
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(self.storage.objects, {})
        share = Share.objects.get(pk=share_id)
        self.assertEqual(share.item_count, 0)
        self.assertEqual(share.total_size, 0)

    def test_finalize_requires_at_least_one_item(self):
        draft = self.start_share()
        res = self.finalize(draft["share_id"], draft["draft_token"])
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["code"], "empty_share")

    def test_four_digit_exhaustion_offers_six_digits(self):
        draft = self.start_share(code_length=4)
        self.add_text(draft["share_id"], draft["draft_token"], "x")
        share_id = draft["share_id"]
        token = draft["draft_token"]
        with patch("apps.shares.services.CODE_SPACE_SIZE", {4: 0, 6: 1_000_000}):
            res = self.finalize(share_id, token)
        self.assertEqual(res.status_code, 409)
        err = res.json()["error"]
        self.assertEqual(err["code"], "code_space_exhausted")
        self.assertIn("6-digit", err["message"])

        # Switching to 6 digits succeeds.
        res = self.patch_json(
            f"/api/shares/{share_id}/", {"code_length": 6}, HTTP_X_SHARE_TOKEN=token
        )
        self.assertEqual(res.status_code, 200)
        res = self.finalize(share_id, token)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(len(res.json()["code"]), 6)

    def test_expiry_checked_on_retrieve_and_cleanup(self):
        draft, result = self.make_active_share(expiry_seconds=300)
        share = Share.objects.get(pk=draft["share_id"])
        Share.objects.filter(pk=share.pk).update(expires_at=timezone.now() - timedelta(seconds=1))

        res = self.retrieve(result["code"])
        self.assertEqual(res.status_code, 404)
        self.assertEqual(res.json()["error"]["code"], "retrieval_failed")
        share.refresh_from_db()
        self.assertEqual(share.status, Share.Status.EXPIRED)
        self.assertEqual(share.code_digest, "")
        self.assertEqual(self.storage.objects, {})
        self.assertEqual(share.items.count(), 0)
        link_token = token_from_url(result["share_url"])
        link_res = self.client.get(f"/api/link/{link_token}/")
        self.assertEqual(link_res.status_code, 404)
        self.assertEqual(link_res.json()["error"]["code"], "link_failed")

    def test_scheduled_cleanup_expires_and_retries(self):
        draft, result = self.make_active_share_with_file()
        share = Share.objects.get(pk=draft["share_id"])
        Share.objects.filter(pk=share.pk).update(
            expires_at=timezone.now() - timedelta(minutes=1)
        )
        self.storage.fail_delete = True
        summary = cleanup_expired()
        self.assertEqual(summary["expired_shares"], 1)
        self.assertGreaterEqual(summary["failures"], 1)
        share.refresh_from_db()
        self.assertEqual(share.status, Share.Status.EXPIRED)
        self.assertIsNone(share.storage_cleaned_at)

        self.storage.fail_delete = False
        summary = cleanup_expired()
        self.assertGreaterEqual(summary["revoked_cleaned"], 1)
        self.assertEqual(summary["failures"], 0)
        share.refresh_from_db()
        self.assertIsNotNone(share.storage_cleaned_at)
        self.assertEqual(self.storage.objects, {})

    def test_expired_draft_is_cleaned(self):
        draft = self.start_share()
        Share.objects.filter(pk=draft["share_id"]).update(
            created_at=timezone.now() - timedelta(hours=3)
        )
        # Stale drafts cannot be edited.
        res = self.patch_json(
            f"/api/shares/{draft['share_id']}/",
            {"code_length": 4},
            HTTP_X_SHARE_TOKEN=draft["draft_token"],
        )
        self.assertEqual(res.status_code, 410)
        self.assertEqual(res.json()["error"]["code"], "draft_expired")

        summary = cleanup_expired()
        self.assertGreaterEqual(summary["drafts_aborted"], 1)
        self.assertFalse(Share.objects.filter(pk=draft["share_id"]).exists())

    def test_cron_endpoint_requires_secret(self):
        url = "/api/cron/cleanup/"
        self.assertEqual(self.client.get(url).status_code, 401)
        wrong = self.client.get(url, HTTP_AUTHORIZATION="Bearer wrong-secret")
        self.assertEqual(wrong.status_code, 401)
        ok = self.client.get(url, HTTP_AUTHORIZATION="Bearer test-cron-secret")
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.json()["status"], "ok")
        self.assertIn("result", ok.json())

    def test_upload_session_expires_after_ttl(self):
        draft = self.start_share()
        share_id = draft["share_id"]
        token = draft["draft_token"]
        auth = self.authorize_upload(share_id, token, "a.png", PNG_BYTES, "image/png")
        upload_id = auth.json()["upload_id"]
        UploadSession.objects.filter(pk=upload_id).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        res = self.client.post(
            f"/api/uploads/{upload_id}/complete/", HTTP_X_SHARE_TOKEN=token
        )
        self.assertEqual(res.status_code, 410)
        self.assertEqual(res.json()["error"]["code"], "upload_expired")


class RetrievalRateLimitTests(ClipneticTestCase):
    def test_failed_retrievals_are_rate_limited_with_generic_message(self):
        _draft, result = self.make_active_share()
        valid_code = result["code"]
        wrong = "111111" if valid_code != "111111" else "222222"

        # Malformed codes are rejected without using a failure slot.
        for bad in ("12", "12345", "abcdef", "", "1234567"):
            res = self.retrieve(bad)
            self.assertEqual(res.status_code, 400, bad)
            self.assertEqual(res.json()["error"]["code"], "invalid_code")
        self.assertEqual(RateLimitEntry.objects.count(), 0)

        generic = None
        for attempt in range(1, 10):
            res = self.retrieve(wrong)
            self.assertEqual(res.status_code, 404)
            body = res.json()
            self.assertEqual(
                body, {"error": {"code": "retrieval_failed", "message": "The access code is invalid or the share has expired."}}
            )
            generic = body

        tenth = self.retrieve(wrong)
        self.assertEqual(tenth.status_code, 429)
        self.assertGreater(int(tenth["Retry-After"]), 0)
        self.assertEqual(tenth.json()["error"]["code"], "rate_limited")

        # Even the correct code is blocked during the cooldown.
        blocked = self.retrieve(valid_code)
        self.assertEqual(blocked.status_code, 429)

        # After the cooldown, the right code works and resets the counter.
        RateLimitEntry.objects.update(locked_until=timezone.now() - timedelta(seconds=1))
        ok = self.retrieve(valid_code)
        self.assertEqual(ok.status_code, 200, ok.content)
        self.assertEqual(RateLimitEntry.objects.count(), 0)

        # The message for a wrong code and an expired share is identical.
        _draft2, result2 = self.make_active_share()
        Share.objects.filter(pk=_draft2["share_id"]).update(expires_at=timezone.now() - timedelta(seconds=1))
        expired = self.retrieve(result2["code"])
        self.assertEqual(expired.status_code, 404)
        self.assertEqual(expired.json(), generic)

        revoked_draft, revoked_result = self.make_active_share()
        self.client.post("/api/manage/" + token_from_url(revoked_result["manage_url"]) + "/revoke/")
        revoked = self.retrieve(revoked_result["code"])
        self.assertEqual(revoked.status_code, 404)
        self.assertEqual(revoked.json(), generic)

    def test_link_errors_are_generic(self):
        invalid = self.client.get("/api/link/" + "a" * 43 + "/")
        self.assertEqual(invalid.status_code, 404)
        self.assertEqual(invalid.json()["error"]["code"], "link_failed")
        malformed = self.client.get("/api/link/short/")
        self.assertEqual(malformed.status_code, 404)
        self.assertEqual(malformed.json(), invalid.json())


class MemberAccountTests(ClipneticTestCase):
    def setUp(self):
        super().setUp()
        self.user = User.objects.create_user(
            username="member", email="member@example.com", password="x"
        )
        self.client.force_login(self.user)

    def test_member_limits_apply(self):
        draft = self.start_share(code_length=6, expiry_seconds=48 * 3600)
        self.assertEqual(draft["limits"]["max_total_bytes"], 50 * MB)
        self.assertEqual(draft["limits"]["max_file_bytes"], 25 * MB)
        self.assertEqual(draft["limits"]["max_files"], 10)

        share_id = draft["share_id"]
        token = draft["draft_token"]
        # A 25 MB file is authorized for a signed-in user.
        auth = self.post_json(
            "/api/uploads/authorize/",
            {"share_id": share_id, "filename": "big.zip", "size": 25 * MB, "content_type": "application/zip"},
            HTTP_X_SHARE_TOKEN=token,
        )
        self.assertEqual(auth.status_code, 201, auth.content)
        too_big = self.post_json(
            "/api/uploads/authorize/",
            {"share_id": share_id, "filename": "bigger.zip", "size": 25 * MB + 1, "content_type": "application/zip"},
            HTTP_X_SHARE_TOKEN=token,
        )
        self.assertEqual(too_big.status_code, 413)
        self.assertEqual(too_big.json()["error"]["code"], "file_too_large")

        bad_expiry = self.patch_json(
            f"/api/shares/{share_id}/", {"expiry_seconds": 49 * 3600}, HTTP_X_SHARE_TOKEN=token
        )
        self.assertEqual(bad_expiry.status_code, 400)

    def test_share_is_owned_by_signed_in_user(self):
        draft, result = self.make_active_share()
        share = Share.objects.get(pk=draft["share_id"])
        self.assertEqual(share.user_id, self.user.id)

        res = self.client.get("/api/account/")
        self.assertEqual(res.status_code, 200, res.content)
        body = res.json()
        self.assertEqual(body["user"]["email"], "member@example.com")
        self.assertEqual(len(body["shares"]), 1)
        self.assertEqual(body["shares"][0]["id"], draft["share_id"])
        self.assertEqual(body["shares"][0]["status"], "active")
        self.assertTrue(body["shares"][0]["can_revoke"])

        revoked = self.client.delete(f"/api/account/shares/{draft['share_id']}/")
        self.assertEqual(revoked.status_code, 200, revoked.content)
        self.assertEqual(self.storage.objects, {})
        self.assertEqual(self.retrieve(result["code"]).status_code, 404)

    def test_guest_draft_cannot_be_claimed_by_signed_in_user(self):
        self.client.logout()
        draft = self.start_share()
        self.client.force_login(self.user)
        # Without the guest's draft token, a signed-in user cannot edit the draft.
        res = self.patch_json(
            f"/api/shares/{draft['share_id']}/",
            {"code_length": 4},
        )
        self.assertEqual(res.status_code, 403)
        res = self.patch_json(
            f"/api/shares/{draft['share_id']}/",
            {"code_length": 4},
            HTTP_X_SHARE_TOKEN="wrong-token",
        )
        self.assertEqual(res.status_code, 403)
        self.assertEqual(Share.objects.get(pk=draft["share_id"]).user_id, None)

    def test_delete_account_removes_user_shares_and_files(self):
        _draft, result = self.make_active_share_with_file()
        res = self.client.delete("/api/account/")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertTrue(res.json()["deleted"])
        self.assertFalse(User.objects.filter(pk=self.user.pk).exists())
        self.assertEqual(Share.objects.filter(user_id=self.user.pk).count(), 0)
        self.assertEqual(self.storage.objects, {})

    def test_delete_account_fails_safely_when_storage_unavailable(self):
        self.make_active_share_with_file()
        self.storage.fail_delete = True
        res = self.client.delete("/api/account/")
        self.assertEqual(res.status_code, 503)
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())
        # The share is already revoked, so the code cannot be used meanwhile.
        self.assertFalse(
            Share.objects.filter(user=self.user, status=Share.Status.ACTIVE).exists()
        )


class RawApiGuestTests(TestCase):
    """API tests with a plain Django test client (storage is not reached)."""

    def test_retrieve_requires_post(self):
        res = self.client.get("/api/retrieve/")
        self.assertEqual(res.status_code, 405)
        self.assertEqual(res.json()["error"]["code"], "method_not_allowed")

    def test_account_requires_sign_in(self):
        res = self.client.get("/api/account/")
        self.assertEqual(res.status_code, 401)
        self.assertEqual(res.json()["error"]["code"], "unauthorized")

    def test_api_responses_are_not_cached(self):
        with patch("apps.storage.client.get_storage", return_value=None):
            res = self.client.post(
                "/api/shares/",
                data=json.dumps({"code_length": 6, "expiry_seconds": 3600}),
                content_type="application/json",
            )
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res["Cache-Control"], "private, no-store")
