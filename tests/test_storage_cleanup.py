"""Controlled tests for Supabase Storage deletion and cleanup retry safety."""
from __future__ import annotations

import io
import json
import urllib.error
import urllib.request
from datetime import timedelta
from unittest.mock import patch

from django.test import SimpleTestCase
from django.utils import timezone

from apps.shares.cleanup import cleanup_expired, purge_share
from apps.shares.models import Share, ShareItem
from apps.storage.client import SupabaseStorage
from apps.storage.exceptions import StorageError

from .base import PNG_BYTES, ClipneticTestCase

BUCKET = "clipnetic-shares"
BASE = "https://project.supabase.co"
BUCKET_URL = f"{BASE}/storage/v1/object/{BUCKET}"


class FakeHeaders:
    def __init__(self, values=None):
        self._values = values or {}

    def items(self):
        return list(self._values.items())

    def get(self, key, default=None):
        return self._values.get(key, default)


class FakeResponse:
    def __init__(self, status=200, body=b"", headers=None):
        self.status = status
        self._body = body
        self.headers = FakeHeaders(headers or {})

    def read(self, *args):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def http_error(url, code):
    return urllib.error.HTTPError(url, code, "error", FakeHeaders(), io.BytesIO(b'{"error":"x"}'))


class StorageDeleteTests(SimpleTestCase):
    """Exercise the real SupabaseStorage client through a controlled transport."""

    def _storage(self):
        return SupabaseStorage(BASE, "service-role-key", BUCKET)

    def _run(self, handler, paths):
        calls = []

        def opener(request, timeout=None):
            calls.append(
                {
                    "method": request.get_method(),
                    "url": request.full_url,
                    "headers": {k.lower(): v for k, v in request.header_items()},
                    "body": request.data,
                }
            )
            return handler(request)

        with patch("apps.storage.client.urllib.request.urlopen", side_effect=opener):
            result = self._storage().delete_objects(paths)
        return result, calls

    def test_delete_posts_prefixes_to_bucket_endpoint_and_confirms_response(self):
        def handler(request):
            self.assertEqual(request.get_method(), "DELETE")
            self.assertEqual(request.full_url, BUCKET_URL)
            self.assertEqual(
                json.loads(request.data.decode("utf-8")),
                {"prefixes": ["shares/abc/one.png"]},
            )
            headers = {k.lower(): v for k, v in request.header_items()}
            self.assertEqual(headers["apikey"], "service-role-key")
            self.assertEqual(headers["authorization"], "Bearer service-role-key")
            return FakeResponse(200, json.dumps([{"name": "shares/abc/one.png"}]).encode())

        (confirmed, failed), calls = self._run(
            handler, ["shares/abc/one.png", "shares/abc/one.png", ""]
        )
        self.assertEqual(confirmed, ["shares/abc/one.png"])
        self.assertEqual(failed, [])
        # Only the DELETE call is needed when storage names the removed object.
        self.assertEqual([call["method"] for call in calls], ["DELETE"])

    def test_empty_delete_response_is_confirmed_by_absence_check(self):
        def handler(request):
            if request.get_method() == "DELETE":
                return FakeResponse(200, b"[]")
            self.assertEqual(request.get_method(), "HEAD")
            expected = f"{BASE}/storage/v1/object/authenticated/{BUCKET}/shares/abc/one.png"
            self.assertEqual(request.full_url, expected)
            # Supabase answers 400/404 for a missing object on HEAD.
            raise http_error(request.full_url, 400)

        (confirmed, failed), calls = self._run(handler, ["shares/abc/one.png"])
        self.assertEqual(confirmed, ["shares/abc/one.png"])
        self.assertEqual(failed, [])
        self.assertEqual([call["method"] for call in calls], ["DELETE", "HEAD"])

    def test_object_still_present_after_delete_is_not_confirmed(self):
        def handler(request):
            if request.get_method() == "DELETE":
                return FakeResponse(200, b"[]")
            return FakeResponse(200, b"", {"Content-Length": "120", "Content-Type": "image/png"})

        (confirmed, failed), calls = self._run(handler, ["shares/abc/one.png"])
        self.assertEqual(confirmed, [])
        self.assertEqual(failed, ["shares/abc/one.png"])
        self.assertEqual([call["method"] for call in calls], ["DELETE", "HEAD"])

    def test_retry_of_already_deleted_object_is_confirmed(self):
        def handler(request):
            if request.get_method() == "DELETE":
                raise http_error(request.full_url, 404)
            raise http_error(request.full_url, 404)

        (confirmed, failed), calls = self._run(handler, ["shares/abc/one.png"])
        self.assertEqual(confirmed, ["shares/abc/one.png"])
        self.assertEqual(failed, [])
        self.assertEqual([call["method"] for call in calls], ["DELETE", "HEAD"])

    def test_delete_rejected_by_storage_raises_storage_error(self):
        def handler(request):
            raise http_error(request.full_url, 403)

        with self.assertRaises(StorageError):
            self._run(handler, ["shares/abc/one.png"])

    def test_object_path_is_percent_encoded_per_segment(self):
        seen = {}

        def opener(request, timeout=None):
            seen["url"] = request.full_url
            return FakeResponse(200, b"", {"Content-Length": "42", "Content-Type": "image/png"})

        with patch("apps.storage.client.urllib.request.urlopen", side_effect=opener):
            info = self._storage().head_object("shares/abc/a b#1.png")
        self.assertEqual(info, {"size": 42, "content_type": "image/png"})
        self.assertIn("shares/abc/a%20b%231.png", seen["url"])
        self.assertTrue(seen["url"].startswith(f"{BASE}/storage/v1/object/authenticated/{BUCKET}/"))


class CleanupSafetyTests(ClipneticTestCase):
    def test_cleanup_never_deletes_objects_of_another_share(self):
        first, first_result = self.make_active_share_with_file(filename="first.png")
        second, second_result = self.make_active_share_with_file(filename="second.png")
        first_share = Share.objects.get(pk=first["share_id"])
        second_share = Share.objects.get(pk=second["share_id"])
        second_path = second_share.items.exclude(storage_path="").get().storage_path
        self.assertIn(second_path, self.storage.objects)

        Share.objects.filter(pk=first_share.pk).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        summary = cleanup_expired()
        self.assertGreaterEqual(summary["expired_cleaned"], 1)

        first_share.refresh_from_db()
        second_share.refresh_from_db()
        self.assertIsNotNone(first_share.storage_cleaned_at)
        self.assertEqual(second_share.status, Share.Status.ACTIVE)
        self.assertIn(second_path, self.storage.objects)
        self.assertNotIn(second_path, self.storage.deleted_paths)
        # Every storage path sent for deletion belongs to the expired share.
        for batch in self.storage.delete_calls:
            for path in batch:
                self.assertTrue(path.startswith(f"shares/{first_share.id.hex}/"), path)
        # The second share still works with its code.
        self.assertEqual(self.retrieve(second_result["code"]).status_code, 200)

    def test_foreign_storage_path_on_an_expired_share_is_not_deleted(self):
        first, _ = self.make_active_share_with_file(filename="first.png")
        second, _ = self.make_active_share_with_file(filename="second.png")
        first_share = Share.objects.get(pk=first["share_id"])
        second_share = Share.objects.get(pk=second["share_id"])
        second_item = second_share.items.exclude(storage_path="").get()
        second_path = second_item.storage_path
        first_item = first_share.items.exclude(storage_path="").get()
        # Simulate corrupted data that points at another share's object.
        ShareItem.objects.filter(pk=first_item.pk).update(storage_path=second_path)

        Share.objects.filter(pk=first_share.pk).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        cleanup_expired()

        self.assertIn(second_path, self.storage.objects)
        for batch in self.storage.delete_calls:
            self.assertNotIn(second_path, batch)
        first_share.refresh_from_db()
        self.assertIsNotNone(first_share.storage_cleaned_at)
        self.assertEqual(first_share.items.count(), 0)
        self.assertEqual(ShareItem.objects.filter(pk=second_item.pk).count(), 1)

    def test_partial_delete_failure_keeps_record_for_retry_and_completes_later(self):
        draft = self.start_share()
        share_id = draft["share_id"]
        token = draft["draft_token"]
        first = self.upload_file(share_id, token, "one.png", PNG_BYTES, "image/png")
        self.assertEqual(first.status_code, 200, first.content)
        second = self.upload_file(
            share_id, token, "two.png", PNG_BYTES + b"x", "image/png"
        )
        self.assertEqual(second.status_code, 200, second.content)
        self.assertEqual(self.finalize(share_id, token).status_code, 200)
        share = Share.objects.get(pk=share_id)
        paths = sorted(share.items.exclude(storage_path="").values_list("storage_path", flat=True))
        self.assertEqual(len(paths), 2)

        # One object deletes, the other is not confirmed.
        self.storage.fail_paths = {paths[0]}
        Share.objects.filter(pk=share.pk).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        summary = cleanup_expired()
        self.assertEqual(summary["expired_shares"], 1)
        self.assertEqual(summary["expired_cleaned"], 0)
        self.assertGreaterEqual(summary["failures"], 1)
        self.assertEqual(summary["objects_deleted"], 1)
        share.refresh_from_db()
        self.assertEqual(share.status, Share.Status.EXPIRED)
        self.assertIsNone(share.storage_cleaned_at)
        # The item record stays so the failed object can be retried.
        self.assertEqual(share.items.count(), 2)
        self.assertIn(paths[0], self.storage.objects)
        self.assertNotIn(paths[1], self.storage.objects)

        # Retry is idempotent: both paths are sent, the already-deleted one is
        # confirmed as absent and the pending one is removed.
        self.storage.fail_paths = set()
        summary = cleanup_expired()
        self.assertGreaterEqual(summary["revoked_cleaned"], 1)
        share.refresh_from_db()
        self.assertIsNotNone(share.storage_cleaned_at)
        self.assertEqual(share.items.count(), 0)
        self.assertEqual(self.storage.objects, {})
        self.assertEqual(self.storage.fail_paths, set())

    def test_aborted_draft_with_failed_delete_is_retried_and_removed(self):
        draft = self.start_share()
        share_id = draft["share_id"]
        token = draft["draft_token"]
        auth = self.authorize_upload(share_id, token, "a.png", PNG_BYTES, "image/png")
        self.assertEqual(auth.status_code, 201, auth.content)
        body = auth.json()
        self.storage.simulate_upload(body["upload_url"], PNG_BYTES, body["content_type"])

        self.storage.fail_delete = True
        res = self.client.delete(f"/api/shares/{share_id}/", HTTP_X_SHARE_TOKEN=token)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertFalse(res.json()["cleaned"])
        share = Share.objects.get(pk=share_id)
        self.assertEqual(share.status, Share.Status.ABORTED)
        self.assertIsNone(share.storage_cleaned_at)
        self.assertEqual(len(self.storage.objects), 1)

        self.storage.fail_delete = False
        summary = cleanup_expired()
        self.assertGreaterEqual(summary["aborted_cleaned"], 1)
        self.assertFalse(Share.objects.filter(pk=share_id).exists())
        self.assertEqual(self.storage.objects, {})

    def test_management_delete_with_failed_storage_keeps_share_for_retry(self):
        draft, result = self.make_active_share_with_file()
        manage_token = result["manage_url"].rstrip("/").rsplit("/", 1)[-1]
        self.storage.fail_delete = True
        res = self.client.delete(f"/api/manage/{manage_token}/")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertFalse(res.json()["deleted"])
        self.assertFalse(res.json()["cleaned"])
        share = Share.objects.get(pk=draft["share_id"])
        self.assertEqual(share.status, Share.Status.REVOKED)
        self.assertIsNone(share.storage_cleaned_at)
        self.assertNotEqual(self.storage.objects, {})

        self.storage.fail_delete = False
        summary = cleanup_expired()
        self.assertGreaterEqual(summary["revoked_cleaned"], 1)
        share.refresh_from_db()
        self.assertIsNotNone(share.storage_cleaned_at)
        self.assertEqual(share.items.count(), 0)
        self.assertEqual(self.storage.objects, {})
