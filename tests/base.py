"""Shared test helpers: an in-memory fake for Supabase Storage."""
from __future__ import annotations

import io
import json
from unittest.mock import patch

from django.test import TestCase

from apps.storage.exceptions import StorageNotFound


class FakeStorage:
    """In-memory stand-in for SupabaseStorage with the same method surface."""

    def __init__(self):
        self.objects: dict[str, dict] = {}
        self.uploads: dict[str, str] = {}
        self.fail_delete = False
        # Simulate a partial storage failure: these paths stay stored and are
        # reported as not confirmed while other paths are deleted normally.
        self.fail_paths: set[str] = set()
        self.deleted_paths: list[str] = []
        self.delete_calls: list[list[str]] = []
        self.download_calls: list[dict] = []

    # -- signed uploads --------------------------------------------------
    def create_signed_upload_url(self, object_path: str) -> dict:
        token = f"upload-token-{len(self.uploads) + 1}"
        self.uploads[token] = object_path
        return {
            "upload_url": f"https://storage.example.invalid/upload/{token}",
            "token": token,
        }

    def simulate_upload(self, upload_url: str, data: bytes, content_type: str) -> str:
        """Simulate the browser PUT to the signed upload URL."""
        token = upload_url.rsplit("/", 1)[-1]
        path = self.uploads[token]
        self.objects[path] = {"data": data, "content_type": content_type}
        return path

    # -- object inspection ----------------------------------------------
    def head_object(self, object_path: str):
        obj = self.objects.get(object_path)
        if obj is None:
            return None
        return {"size": len(obj["data"]), "content_type": obj["content_type"]}

    def fetch_prefix(self, object_path: str, max_bytes: int = 4096) -> bytes:
        obj = self.objects.get(object_path)
        if obj is None:
            raise StorageNotFound("Object not found.")
        return obj["data"][:max_bytes]

    def create_signed_download_url(self, object_path, *, expires_in=300, download_name=None):
        self.download_calls.append(
            {"path": object_path, "expires_in": expires_in, "download_name": download_name}
        )
        url = f"https://storage.example.invalid/download/{object_path}?expires={expires_in}"
        if download_name:
            url += f"&download={download_name}"
        return url

    def delete_objects(self, paths):
        unique = list(dict.fromkeys(p for p in paths if p))
        self.delete_calls.append(unique)
        if self.fail_delete:
            return [], unique
        confirmed = []
        failed = []
        for path in unique:
            if path in self.fail_paths:
                failed.append(path)
                continue
            self.objects.pop(path, None)
            self.deleted_paths.append(path)
            confirmed.append(path)
        return confirmed, failed

    def open_object_stream(self, object_path):
        obj = self.objects.get(object_path)
        if obj is None:
            raise StorageNotFound("Object not found.")
        return io.BytesIO(obj["data"])


PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40
JPEG_BYTES = b"\xff\xd8\xff\xe0" + b"\x00" * 40
PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"
ZIP_BYTES = b"PK\x03\x04" + b"\x00" * 30
TXT_BYTES = b"plain text file\nsecond line\n"


class ClipneticTestCase(TestCase):
    def setUp(self):
        super().setUp()
        self.storage = FakeStorage()
        patcher = patch("apps.storage.client.get_storage", return_value=self.storage)
        patcher.start()
        self.addCleanup(patcher.stop)

    # -- request helpers -------------------------------------------------
    def post_json(self, url, payload=None, client=None, **extra):
        client = client or self.client
        return client.post(
            url,
            data=json.dumps(payload if payload is not None else {}),
            content_type="application/json",
            **extra,
        )

    def patch_json(self, url, payload, client=None, **extra):
        client = client or self.client
        return client.patch(
            url,
            data=json.dumps(payload),
            content_type="application/json",
            **extra,
        )

    # -- domain helpers --------------------------------------------------
    def start_share(self, code_length=6, expiry_seconds=3600, client=None):
        response = self.post_json(
            "/api/shares/",
            {"code_length": code_length, "expiry_seconds": expiry_seconds},
            client=client,
        )
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def add_text(self, share_id, token, content, item_type="text", client=None):
        return self.post_json(
            f"/api/shares/{share_id}/items/text/",
            {"item_type": item_type, "content": content},
            client=client,
            HTTP_X_SHARE_TOKEN=token,
        )

    def authorize_upload(self, share_id, token, filename, data, content_type, declared_type=None, client=None):
        payload = {
            "share_id": share_id,
            "filename": filename,
            "size": len(data),
            "content_type": content_type if declared_type is None else declared_type,
        }
        return self.post_json(
            "/api/uploads/authorize/",
            payload,
            client=client,
            HTTP_X_SHARE_TOKEN=token,
        )

    def upload_file(
        self,
        share_id,
        token,
        filename,
        data,
        content_type,
        declared_type=None,
        stored_type=None,
        client=None,
    ):
        """Run authorize -> simulated browser PUT -> complete. Returns the complete response."""
        client = client or self.client
        auth = self.authorize_upload(
            share_id, token, filename, data, content_type, declared_type=declared_type, client=client
        )
        if auth.status_code != 201:
            return auth
        body = auth.json()
        self.storage.simulate_upload(
            body["upload_url"], data, stored_type or body["content_type"]
        )
        return client.post(
            f"/api/uploads/{body['upload_id']}/complete/",
            HTTP_X_SHARE_TOKEN=token,
        )

    def finalize(self, share_id, token, client=None, include_link=True):
        return self.post_json(
            f"/api/shares/{share_id}/finalize/",
            {"include_link": include_link},
            client=client,
            HTTP_X_SHARE_TOKEN=token,
        )

    def make_active_share(
        self,
        *,
        content="hello world",
        item_type="text",
        code_length=6,
        expiry_seconds=3600,
        client=None,
        include_link=True,
    ):
        client = client or self.client
        draft = self.start_share(
            code_length=code_length, expiry_seconds=expiry_seconds, client=client
        )
        added = self.add_text(
            draft["share_id"], draft["draft_token"], content, item_type=item_type, client=client
        )
        self.assertEqual(added.status_code, 201, added.content)
        finalized = self.finalize(
            draft["share_id"], draft["draft_token"], client=client, include_link=include_link
        )
        self.assertEqual(finalized.status_code, 200, finalized.content)
        return draft, finalized.json()

    def make_active_share_with_file(
        self,
        *,
        filename="a.png",
        data=PNG_BYTES,
        content_type="image/png",
        expiry_seconds=3600,
        client=None,
    ):
        client = client or self.client
        draft = self.start_share(expiry_seconds=expiry_seconds, client=client)
        upload = self.upload_file(
            draft["share_id"], draft["draft_token"], filename, data, content_type, client=client
        )
        self.assertEqual(upload.status_code, 200, upload.content)
        added = self.add_text(draft["share_id"], draft["draft_token"], "hello", client=client)
        self.assertEqual(added.status_code, 201, added.content)
        finalized = self.finalize(draft["share_id"], draft["draft_token"], client=client)
        self.assertEqual(finalized.status_code, 200, finalized.content)
        return draft, finalized.json()

    def retrieve(self, code, client=None, **extra):
        client = client or self.client
        return self.post_json("/api/retrieve/", {"code": code}, client=client, **extra)

    def share_token_from_url(self, share_url: str) -> str:
        # http://testserver/s/<token>/
        parts = [p for p in share_url.split("/") if p]
        return parts[-1]
