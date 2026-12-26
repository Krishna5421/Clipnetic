"""PostgreSQL-only tests for row locking in upload completion.

Run with a disposable PostgreSQL database:

    CLIPNETIC_TEST_POSTGRES_URL=postgresql://user@127.0.0.1:55432/clipnetic_test \
        DJANGO_SETTINGS_MODULE=config.settings.test_postgres \
        python manage.py test tests.test_postgres_locking

SQLite ignores SELECT ... FOR UPDATE, so these tests are skipped on SQLite.
"""
from __future__ import annotations

import threading
from unittest import skipUnless
from unittest.mock import patch

from django.db import OperationalError, connection, connections
from django.test import TransactionTestCase

from apps.shares import services
from apps.shares.models import Share, ShareItem, UploadSession

from .base import PNG_BYTES, ClipneticTestCase, FakeStorage


@skipUnless(connection.vendor == "postgresql", "Requires PostgreSQL row locking")
class PostgreSQLUploadLockTests(ClipneticTestCase):
    def _prepare_upload(self):
        draft = self.start_share()
        auth = self.authorize_upload(
            draft["share_id"], draft["draft_token"], "photo.png", PNG_BYTES, "image/png"
        )
        self.assertEqual(auth.status_code, 201, auth.content)
        body = auth.json()
        self.storage.simulate_upload(body["upload_url"], PNG_BYTES, body["content_type"])
        return draft, body

    def test_complete_upload_succeeds_on_postgresql(self):
        draft, body = self._prepare_upload()
        res = self.client.post(
            f"/api/uploads/{body['upload_id']}/complete/",
            HTTP_X_SHARE_TOKEN=draft["draft_token"],
        )
        # Before the fix this returned 500 with NotSupportedError:
        # "FOR UPDATE cannot be applied to the nullable side of an outer join".
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()["item"]["type"], "image")
        session = UploadSession.objects.get(pk=body["upload_id"])
        self.assertEqual(session.status, UploadSession.Status.COMPLETED)
        self.assertEqual(Share.objects.get(pk=draft["share_id"]).file_count, 1)

    def test_complete_upload_twice_on_postgresql_keeps_one_item(self):
        draft, body = self._prepare_upload()
        args = {"HTTP_X_SHARE_TOKEN": draft["draft_token"]}
        first = self.client.post(f"/api/uploads/{body['upload_id']}/complete/", **args)
        second = self.client.post(f"/api/uploads/{body['upload_id']}/complete/", **args)
        self.assertEqual(first.status_code, 200, first.content)
        self.assertEqual(second.status_code, 200, second.content)
        self.assertEqual(first.json()["item"]["id"], second.json()["item"]["id"])
        self.assertEqual(ShareItem.objects.filter(share_id=draft["share_id"]).count(), 1)

    def test_abort_upload_on_postgresql(self):
        draft, body = self._prepare_upload()
        res = self.client.delete(
            f"/api/uploads/{body['upload_id']}/",
            HTTP_X_SHARE_TOKEN=draft["draft_token"],
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(UploadSession.objects.get(pk=body["upload_id"]).status, UploadSession.Status.ABORTED)


@skipUnless(connection.vendor == "postgresql", "Requires PostgreSQL row locking")
class PostgreSQLUploadConcurrencyTests(TransactionTestCase):
    def setUp(self):
        super().setUp()
        self.storage = FakeStorage()
        patcher = patch("apps.storage.client.get_storage", return_value=self.storage)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _prepare_upload(self):
        share, draft_token = services.create_draft_share(
            user=None, code_length=6, expiry_seconds=3600
        )
        result = services.authorize_upload(
            share.id,
            draft_token=draft_token,
            user=None,
            filename="photo.png",
            size=len(PNG_BYTES),
            declared_mime="image/png",
        )
        session = result["session"]
        self.storage.simulate_upload(result["upload_url"], PNG_BYTES, result["upload_content_type"])
        return share, draft_token, session

    def test_simultaneous_completion_requests_create_one_item(self):
        share, draft_token, session = self._prepare_upload()
        barrier = threading.Barrier(2)
        results: list = []
        errors: list = []

        def worker():
            try:
                connections.close_all()
                barrier.wait(timeout=15)
                completed = services.complete_upload(
                    session.pk, draft_token=draft_token, user=None
                )
                results.append((completed.pk, completed.item_id))
            except Exception as exc:  # noqa: BLE001 - captured for assertions
                errors.append(exc)
            finally:
                connections.close_all()

        threads = [threading.Thread(target=worker) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        self.assertEqual(errors, [])
        self.assertEqual(len(results), 2)
        item_ids = {item_id for _session_id, item_id in results}
        self.assertEqual(len(item_ids), 1)
        self.assertIsNotNone(next(iter(item_ids)))
        self.assertEqual(ShareItem.objects.filter(share_id=share.pk).count(), 1)
        self.assertEqual(UploadSession.objects.filter(pk=session.pk).count(), 1)
        self.assertEqual(UploadSession.objects.get(pk=session.pk).status, UploadSession.Status.COMPLETED)
        self.assertEqual(Share.objects.get(pk=share.pk).item_count, 1)

    def test_complete_and_abort_together_do_not_deadlock(self):
        share, draft_token, session = self._prepare_upload()
        barrier = threading.Barrier(2)
        outcomes: list = []

        def complete_worker():
            try:
                connections.close_all()
                barrier.wait(timeout=15)
                services.complete_upload(session.pk, draft_token=draft_token, user=None)
                outcomes.append("completed")
            except services.ServiceError as exc:
                outcomes.append(f"complete:{exc.code}")
            except OperationalError as exc:
                outcomes.append(f"deadlock:{exc}")
            finally:
                connections.close_all()

        def abort_worker():
            try:
                connections.close_all()
                barrier.wait(timeout=15)
                services.abort_upload(session.pk, draft_token=draft_token, user=None)
                outcomes.append("aborted")
            except services.ServiceError as exc:
                outcomes.append(f"abort:{exc.code}")
            except OperationalError as exc:
                outcomes.append(f"deadlock:{exc}")
            finally:
                connections.close_all()

        threads = [
            threading.Thread(target=complete_worker),
            threading.Thread(target=abort_worker),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        self.assertEqual(len(outcomes), 2, outcomes)
        self.assertFalse(any(o.startswith("deadlock:") for o in outcomes), outcomes)
        self.assertTrue(
            all(o in {"completed", "aborted", "complete:upload_failed", "abort:invalid_state"} for o in outcomes),
            outcomes,
        )
        final_session = UploadSession.objects.get(pk=session.pk)
        self.assertIn(
            final_session.status,
            (
                UploadSession.Status.COMPLETED,
                UploadSession.Status.ABORTED,
                UploadSession.Status.FAILED,
            ),
        )
        items = ShareItem.objects.filter(share_id=share.pk).count()
        if final_session.status == UploadSession.Status.COMPLETED:
            self.assertEqual(items, 1)
        else:
            self.assertEqual(items, 0)
