"""Server-side client for the Supabase Storage REST API.

Only this module knows the service-role key. The browser never receives it:
the browser gets narrow, short-lived signed upload/download URLs for one object.
"""
from __future__ import annotations

import json
import logging
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings

from .exceptions import StorageError, StorageNotFound, StorageUnavailable

logger = logging.getLogger("clipnetic.storage")

__all__ = [
    "StorageError",
    "StorageNotFound",
    "StorageUnavailable",
    "SupabaseStorage",
    "get_storage",
]


class SupabaseStorage:
    def __init__(self, base_url: str, service_key: str, bucket: str, timeout: int = 20):
        if not base_url or not service_key or not bucket:
            raise StorageUnavailable("Supabase Storage is not configured.")
        self.base_url = base_url.rstrip("/")
        self.service_key = service_key
        self.bucket = bucket
        self.timeout = timeout

    # -- helpers ---------------------------------------------------------
    def _url(self, path: str) -> str:
        return f"{self.base_url}/storage/v1{path}"

    def _auth_headers(self, extra: dict | None = None) -> dict:
        """Build request headers for the configured Supabase key.

        Legacy service_role keys are JWTs and work on both headers. New
        `sb_secret_...` keys are opaque and are not JWTs, so they must be sent on
        `apikey` only: Supabase rejects them on `Authorization: Bearer`.
        """
        headers = {"apikey": self.service_key}
        if not self.service_key.startswith("sb_"):
            headers["Authorization"] = f"Bearer {self.service_key}"
        if extra:
            headers.update(extra)
        return headers

    @staticmethod
    def _quote_path(object_path: str) -> str:
        return "/".join(urllib.parse.quote(segment, safe="") for segment in object_path.split("/"))

    def _request(
        self,
        method: str,
        url: str,
        *,
        data: bytes | None = None,
        headers: dict | None = None,
        timeout: int | None = None,
    ) -> tuple[int, dict, bytes]:
        request = urllib.request.Request(url, data=data, method=method, headers=headers or {})
        try:
            with urllib.request.urlopen(request, timeout=timeout or self.timeout) as response:
                return response.status, dict(response.headers.items()), response.read()
        except urllib.error.HTTPError as exc:
            try:
                body = exc.read(2048)
            except Exception:  # noqa: BLE001 - never mask the HTTP error
                body = b""
            if exc.code in (400, 404):
                raise StorageNotFound(f"Storage object not found ({exc.code}).") from exc
            if exc.code in (401, 403, 409, 422):
                logger.error("Supabase Storage rejected request: %s %s", method, exc.code)
                raise StorageError(f"Storage rejected the request ({exc.code}).") from exc
            body_preview = body[:200].decode("utf-8", "replace") if body else ""
            logger.error("Supabase Storage error: %s %s %s", method, exc.code, body_preview)
            raise StorageUnavailable(f"Storage returned HTTP {exc.code}.") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            logger.error("Supabase Storage connection failed: %s", exc.__class__.__name__)
            raise StorageUnavailable("Storage is unreachable.") from exc

    @staticmethod
    def _json(body: bytes):
        try:
            return json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise StorageUnavailable("Storage returned an invalid response.") from exc

    # -- public API ------------------------------------------------------
    def create_signed_upload_url(self, object_path: str) -> dict:
        """Create a one-object signed upload URL (valid for Supabase's short window)."""
        url = self._url(f"/object/upload/sign/{self.bucket}/{self._quote_path(object_path)}")
        _, _, body = self._request(
            "POST",
            url,
            data=b"",
            headers=self._auth_headers({"x-upsert": "false", "Content-Length": "0"}),
        )
        payload = self._json(body)
        if not isinstance(payload, dict) or not payload.get("url"):
            raise StorageUnavailable("Storage did not return a signed upload URL.")
        signed_path = str(payload["url"])
        full_url = (
            signed_path
            if signed_path.startswith("http")
            else f"{self.base_url}/storage/v1{signed_path}"
        )
        return {"upload_url": full_url, "token": payload.get("token", "")}

    def head_object(self, object_path: str) -> dict | None:
        """Return {'size', 'content_type'} for a stored object, or None if absent."""
        url = self._url(f"/object/authenticated/{self.bucket}/{self._quote_path(object_path)}")
        try:
            status, headers, _ = self._request("HEAD", url, headers=self._auth_headers())
        except StorageNotFound:
            return None
        if status != 200:
            return None
        lower = {key.lower(): value for key, value in headers.items()}
        try:
            size = int(lower.get("content-length", ""))
        except ValueError as exc:
            raise StorageUnavailable("Storage did not report the object size.") from exc
        return {"size": size, "content_type": lower.get("content-type", "")}

    def fetch_prefix(self, object_path: str, max_bytes: int = 4096) -> bytes:
        """Read up to max_bytes from the start of an object (for signature checks)."""
        url = self._url(f"/object/authenticated/{self.bucket}/{self._quote_path(object_path)}")
        headers = self._auth_headers({"Range": f"bytes=0-{max_bytes - 1}"})
        request = urllib.request.Request(url, method="GET", headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return response.read(max_bytes)
        except urllib.error.HTTPError as exc:
            if exc.code in (400, 404):
                raise StorageNotFound("Uploaded object was not found.") from exc
            logger.error("Supabase Storage prefix read failed: %s", exc.code)
            raise StorageUnavailable(f"Storage returned HTTP {exc.code}.") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            logger.error("Supabase Storage connection failed: %s", exc.__class__.__name__)
            raise StorageUnavailable("Storage is unreachable.") from exc

    def create_signed_download_url(
        self, object_path: str, *, expires_in: int = 300, download_name: str | None = None
    ) -> str:
        """Create a short-lived signed URL. Adds attachment disposition if download_name is set."""
        url = self._url(f"/object/sign/{self.bucket}/{self._quote_path(object_path)}")
        payload = json.dumps({"expiresIn": int(expires_in)}).encode("utf-8")
        _, _, body = self._request(
            "POST",
            url,
            data=payload,
            headers=self._auth_headers({"Content-Type": "application/json"}),
        )
        data = self._json(body)
        if not isinstance(data, dict):
            raise StorageUnavailable("Storage did not return a signed URL.")
        signed = data.get("signedURL") or data.get("signedUrl")
        if not signed:
            raise StorageUnavailable("Storage did not return a signed URL.")
        full = signed if str(signed).startswith("http") else f"{self.base_url}/storage/v1{signed}"
        if download_name:
            parts = urllib.parse.urlsplit(full)
            query = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
            query.append(("download", download_name))
            full = urllib.parse.urlunsplit(
                (parts.scheme, parts.netloc, parts.path, urllib.parse.urlencode(query), "")
            )
        return full

    def delete_objects(self, paths: list[str]) -> tuple[list[str], list[str]]:
        """Delete objects and confirm deletion.

        Returns (confirmed_deleted, failed). A path counts as deleted only when
        Storage reports it removed or a follow-up HEAD confirms it is gone.
        """
        unique = list(dict.fromkeys(p for p in paths if p))
        if not unique:
            return [], []
        bucket = urllib.parse.quote(self.bucket, safe="")
        url = self._url(f"/object/{bucket}")
        payload = json.dumps({"prefixes": unique}).encode("utf-8")
        try:
            _, _, body = self._request(
                "DELETE",
                url,
                data=payload,
                headers=self._auth_headers({"Content-Type": "application/json"}),
            )
        except StorageNotFound:
            # Deleting an object that is already gone is a retry of a
            # previous success. Treat it as possibly removed and confirm
            # every path with a HEAD request below.
            body = b""
        data = self._json(body) if body.strip() else []
        removed: set[str] = set()
        if isinstance(data, list):
            for entry in data:
                if isinstance(entry, dict):
                    name = entry.get("name") or entry.get("path")
                    if isinstance(name, str):
                        removed.add(name)
        confirmed: list[str] = []
        failed: list[str] = []
        for path in unique:
            basename = path.rsplit("/", 1)[-1]
            if path in removed or basename in removed:
                confirmed.append(path)
                continue
            # Not listed as removed: verify absence before claiming deletion.
            try:
                still_there = self.head_object(path)
            except StorageUnavailable:
                failed.append(path)
                continue
            if still_there is None:
                confirmed.append(path)
            else:
                failed.append(path)
        return confirmed, failed

    def open_object_stream(self, object_path: str):
        """Open a streaming GET response. Caller must close it."""
        url = self._url(f"/object/authenticated/{self.bucket}/{self._quote_path(object_path)}")
        request = urllib.request.Request(url, method="GET", headers=self._auth_headers())
        try:
            return urllib.request.urlopen(request, timeout=30)
        except urllib.error.HTTPError as exc:
            if exc.code in (400, 404):
                raise StorageNotFound("Stored object was not found.") from exc
            logger.error("Supabase Storage download failed: %s", exc.code)
            raise StorageUnavailable(f"Storage returned HTTP {exc.code}.") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            logger.error("Supabase Storage connection failed: %s", exc.__class__.__name__)
            raise StorageUnavailable("Storage is unreachable.") from exc


def get_storage() -> SupabaseStorage:
    """Return a storage client built from server-side settings."""
    return SupabaseStorage(
        settings.SUPABASE_URL,
        settings.SUPABASE_SERVICE_ROLE_KEY,
        settings.SUPABASE_STORAGE_BUCKET,
    )
