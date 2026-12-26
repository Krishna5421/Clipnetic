"""Application logic for Quick Share.

Every rule in this module is enforced on the server. The browser is never
trusted for file sizes, MIME types, codes, limits or ownership.
"""
from __future__ import annotations

import base64
import hmac
import io
import logging
import math
import re
import secrets
from datetime import timedelta
from urllib.parse import urlencode

from django.conf import settings
from django.core import signing
from django.db import IntegrityError, transaction
from django.db.models import Count, Max, Q, Sum
from django.db.models.functions import Coalesce
from django.urls import reverse
from django.utils import timezone

from apps.storage import client as storage_client
from apps.storage.exceptions import StorageError, StorageNotFound, StorageUnavailable

from . import codes
from .cleanup import (
    abandon_pending_share,
    expire_share,
    invalidate_share,
    purge_share,
)
from .constants import (
    CODE_LENGTHS,
    CODE_SPACE_SIZE,
    allowed_expiry_seconds,
    expiry_label,
    format_bytes,
    limits_for_member,
)
from .filetypes import (
    classify_file,
    mime_hint_matches,
    sanitize_filename,
    verify_signature,
)
from .models import RateLimitEntry, Share, ShareItem, UploadSession

logger = logging.getLogger("clipnetic.shares")

RETRIEVAL_SALT = "clipnetic.retrieval.v1"
CODE_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{20,200}$")
MAX_CODE_GENERATION_ATTEMPTS = 24


class ServiceError(Exception):
    """A safe, user-facing error with a stable machine code."""

    def __init__(self, code: str, message: str, status: int = 400, extra: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.extra = extra or {}

    def to_dict(self) -> dict:
        payload = {"code": self.code, "message": self.message}
        if self.extra:
            payload["details"] = self.extra
        return payload


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def _storage():
    return storage_client.get_storage()


def client_ip(request) -> str:
    real_ip = request.META.get("HTTP_X_REAL_IP")
    if real_ip:
        return real_ip.strip()[:64]
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    return (request.META.get("REMOTE_ADDR") or "unknown")[:64]


def _delete_objects_best_effort(paths: list[str]) -> tuple[list[str], list[str]]:
    unique = [p for p in dict.fromkeys(paths) if p]
    if not unique:
        return [], []
    try:
        return _storage().delete_objects(unique)
    except StorageError as exc:
        logger.warning("Storage delete failed: %s", exc.__class__.__name__)
        return [], unique


def _check_owner(share: Share, draft_token: str | None, user) -> None:
    if draft_token and share.draft_token_digest:
        expected = codes.digest_token(draft_token, "draft")
        if hmac.compare_digest(share.draft_token_digest, expected):
            return
    if (
        user is not None
        and getattr(user, "is_authenticated", False)
        and share.user_id == user.id
    ):
        return
    raise ServiceError("forbidden", "You do not have access to this share draft.", 403)


def _lock_pending_share(share_id, draft_token, user, now=None) -> Share:
    share = Share.objects.select_for_update().filter(pk=share_id).first()
    if share is None:
        raise ServiceError("not_found", "This share was not found.", 404)
    _check_owner(share, draft_token, user)
    if share.status != Share.Status.PENDING:
        raise ServiceError("invalid_state", "This share is no longer editable.", 409)
    if share.is_draft_stale(now):
        raise ServiceError("draft_expired", "This share draft has expired. Start a new share.", 410)
    return share


def _items_total(share: Share) -> int:
    agg = share.items.aggregate(total=Coalesce(Sum("size_bytes"), 0))
    return int(agg["total"] or 0)


def _items_summary(share: Share) -> tuple[int, int]:
    """Total bytes and file-like item count in one aggregate query."""
    agg = share.items.aggregate(
        total=Coalesce(Sum("size_bytes"), 0),
        files=Count("id", filter=Q(item_type__in=["file", "image"])),
    )
    return int(agg["total"] or 0), int(agg["files"] or 0)


def _active_sessions_summary(share: Share, now, exclude_id=None) -> tuple[int, int]:
    qs = share.upload_sessions.filter(
        status=UploadSession.Status.AUTHORIZED, expires_at__gt=now
    )
    if exclude_id is not None:
        qs = qs.exclude(pk=exclude_id)
    agg = qs.aggregate(total=Coalesce(Sum("expected_size"), 0), count=Count("id"))
    return int(agg["total"] or 0), int(agg["count"] or 0)


def _sync_share_totals(share: Share) -> None:
    agg = share.items.aggregate(
        total=Coalesce(Sum("size_bytes"), 0),
        files=Count("id", filter=Q(item_type__in=["file", "image"])),
        count=Count("id"),
    )
    share.total_size = int(agg["total"] or 0)
    share.file_count = int(agg["files"] or 0)
    share.item_count = int(agg["count"] or 0)
    share.save(update_fields=["total_size", "file_count", "item_count", "updated_at"])


def _fail_session(session: UploadSession, now) -> None:
    UploadSession.objects.filter(pk=session.pk).update(
        status=UploadSession.Status.FAILED,
        verification_status=UploadSession.VerificationStatus.FAILED,
        updated_at=now,
    )
    deleted, failed = _delete_objects_best_effort([session.object_path])
    if deleted and not failed:
        UploadSession.objects.filter(pk=session.pk).update(object_cleaned_at=now)


# ---------------------------------------------------------------------------
# Draft shares
# ---------------------------------------------------------------------------
def create_draft_share(*, user, code_length: int, expiry_seconds: int) -> tuple[Share, str]:
    member = bool(user is not None and user.is_authenticated)
    if code_length not in CODE_LENGTHS:
        raise ServiceError("invalid_code_length", "Choose a 4-digit or 6-digit access code.", 400)
    if expiry_seconds not in allowed_expiry_seconds(member):
        raise ServiceError("invalid_expiry", "Choose a valid expiry time for your plan.", 400)

    draft_token = codes.generate_token()
    share = Share.objects.create(
        user=user if member else None,
        guest_ref=codes.digest_token(draft_token, "guest-ref"),
        code_length=code_length,
        expiry_seconds=expiry_seconds,
        status=Share.Status.PENDING,
        draft_token_digest=codes.digest_token(draft_token, "draft"),
    )
    return share, draft_token


def update_draft_share(
    share_id,
    *,
    draft_token: str | None,
    user,
    code_length: int | None = None,
    expiry_seconds: int | None = None,
) -> Share:
    now = timezone.now()
    with transaction.atomic():
        share = _lock_pending_share(share_id, draft_token, user, now)
        member = share.is_member_share
        changed = []
        if code_length is not None:
            if code_length not in CODE_LENGTHS:
                raise ServiceError(
                    "invalid_code_length", "Choose a 4-digit or 6-digit access code.", 400
                )
            if share.code_length != code_length:
                share.code_length = code_length
                changed.append("code_length")
        if expiry_seconds is not None:
            if expiry_seconds not in allowed_expiry_seconds(member):
                raise ServiceError("invalid_expiry", "Choose a valid expiry time for your plan.", 400)
            if share.expiry_seconds != expiry_seconds:
                share.expiry_seconds = expiry_seconds
                changed.append("expiry_seconds")
        if changed:
            changed.append("updated_at")
            share.save(update_fields=changed)
        return share


def abandon_draft_share(share_id, *, draft_token: str | None, user) -> dict:
    now = timezone.now()
    with transaction.atomic():
        share = _lock_pending_share(share_id, draft_token, user, now)
        share_id = share.pk
    result = abandon_pending_share(share_id)
    return {"abandoned": True, "cleaned": result.get("cleaned", False)}


# ---------------------------------------------------------------------------
# Text and code items
# ---------------------------------------------------------------------------
def add_text_item(
    share_id, *, draft_token: str | None, user, item_type: str, content
) -> ShareItem:
    if item_type not in (ShareItem.ItemType.TEXT, ShareItem.ItemType.CODE):
        raise ServiceError("invalid_item_type", "Choose text or code.", 400)
    if not isinstance(content, str):
        raise ServiceError("invalid_content", "The content must be text.", 400)
    try:
        encoded = content.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ServiceError("invalid_content", "The content contains invalid characters.", 400) from exc
    size = len(encoded)
    if size == 0:
        raise ServiceError("empty_content", "Add some content before adding this item.", 400)

    now = timezone.now()
    with transaction.atomic():
        share = _lock_pending_share(share_id, draft_token, user, now)
        limits = share.limits
        max_item = limits["max_text_bytes"] if item_type == ShareItem.ItemType.TEXT else limits["max_code_bytes"]
        if size > max_item:
            raise ServiceError(
                "item_too_large",
                f"{'Text' if item_type == 'text' else 'Code'} items can be up to {format_bytes(max_item)}.",
                413,
                {"max_bytes": max_item, "size_bytes": size},
            )
        committed = _items_total(share)
        reserved, _count = _active_sessions_summary(share, now)
        if committed + reserved + size > limits["max_total_bytes"]:
            raise ServiceError(
                "combined_size_exceeded",
                f"This share would exceed the {format_bytes(limits['max_total_bytes'])} total limit for your plan.",
                413,
                {"max_total_bytes": limits["max_total_bytes"], "used_bytes": committed},
            )
        max_order = share.items.aggregate(m=Max("display_order"))["m"] or 0
        item = ShareItem.objects.create(
            share=share,
            item_type=item_type,
            original_filename="",
            mime_type="text/plain",
            size_bytes=size,
            storage_path="",
            content=content,
            display_order=max_order + 1,
        )
        _sync_share_totals(share)
        return item


def remove_item(share_id, *, draft_token: str | None, user, item_id) -> dict:
    now = timezone.now()
    with transaction.atomic():
        share = _lock_pending_share(share_id, draft_token, user, now)
        item = share.items.filter(pk=item_id).first()
        if item is None:
            raise ServiceError("not_found", "This item was not found.", 404)
        storage_path = item.storage_path

    if storage_path:
        deleted, failed = _delete_objects_best_effort([storage_path])
        if failed or not deleted:
            raise ServiceError(
                "storage_unavailable",
                "The file could not be removed right now. Please try again.",
                503,
            )

    with transaction.atomic():
        share = _lock_pending_share(share_id, draft_token, user, now)
        item = share.items.filter(pk=item_id).first()
        if item is not None:
            session_ids = list(
                UploadSession.objects.filter(item_id=item.pk).values_list("id", flat=True)
            )
            item.delete()
            if session_ids:
                UploadSession.objects.filter(pk__in=session_ids).delete()
            _sync_share_totals(share)
    return {"removed": True}


# ---------------------------------------------------------------------------
# File uploads: authorize -> browser PUT -> verify -> complete
# ---------------------------------------------------------------------------
def authorize_upload(
    share_id,
    *,
    draft_token: str | None,
    user,
    filename,
    size,
    declared_mime: str = "",
) -> dict:
    if not isinstance(filename, str) or not filename.strip():
        raise ServiceError("invalid_filename", "Choose a file to upload.", 400)
    if isinstance(size, bool) or not isinstance(size, int):
        raise ServiceError("invalid_size", "The file size could not be read.", 400)
    if size <= 0:
        raise ServiceError("file_empty", "Empty files cannot be shared.", 400)
    if not isinstance(declared_mime, str):
        declared_mime = ""
    ft = classify_file(filename)
    if ft is None:
        raise ServiceError(
            "unsupported_file_type",
            "This file type is not supported. Executable files are never accepted.",
            400,
        )
    if not mime_hint_matches(ft, declared_mime):
        raise ServiceError("mime_mismatch", "The file type does not match its contents.", 400)
    safe_name = sanitize_filename(filename, ft.ext)

    now = timezone.now()
    with transaction.atomic():
        share = _lock_pending_share(share_id, draft_token, user, now)
        limits = share.limits
        if size > limits["max_file_bytes"]:
            raise ServiceError(
                "file_too_large",
                f"Each file can be up to {format_bytes(limits['max_file_bytes'])} on your plan.",
                413,
                {"max_file_bytes": limits["max_file_bytes"]},
            )
        committed, file_items = _items_summary(share)
        reserved, reserved_count = _active_sessions_summary(share, now)
        if file_items + reserved_count + 1 > limits["max_files"]:
            raise ServiceError(
                "too_many_files",
                f"You can add up to {limits['max_files']} files to one share on your plan.",
                400,
                {"max_files": limits["max_files"]},
            )
        if committed + reserved + size > limits["max_total_bytes"]:
            raise ServiceError(
                "combined_size_exceeded",
                f"This share would exceed the {format_bytes(limits['max_total_bytes'])} total limit for your plan.",
                413,
                {
                    "max_total_bytes": limits["max_total_bytes"],
                    "used_bytes": committed,
                },
            )
        object_path = f"shares/{share.id.hex}/{secrets.token_hex(16)}.{ft.ext}"
        session = UploadSession.objects.create(
            share=share,
            object_path=object_path,
            original_filename=safe_name,
            claimed_mime=declared_mime[:120],
            expected_size=size,
            status=UploadSession.Status.AUTHORIZED,
            verification_status=UploadSession.VerificationStatus.UNVERIFIED,
            expires_at=now + timedelta(seconds=settings.UPLOAD_SESSION_TTL),
        )
        session_id = session.pk

    try:
        signed = _storage().create_signed_upload_url(object_path)
    except StorageError as exc:
        logger.error("Could not authorize upload: %s", exc.__class__.__name__)
        UploadSession.objects.filter(pk=session_id).update(
            status=UploadSession.Status.FAILED,
            verification_status=UploadSession.VerificationStatus.FAILED,
            updated_at=timezone.now(),
        )
        raise ServiceError(
            "storage_unavailable",
            "File storage is temporarily unavailable. Please try again.",
            503,
        ) from exc

    return {
        "session": session,
        "upload_url": signed["upload_url"],
        "upload_content_type": ft.content_type,
        "file_type": ft,
        "share_id": str(share.id),
    }


def complete_upload(upload_id, *, draft_token: str | None, user) -> UploadSession:
    now = timezone.now()
    session = UploadSession.objects.select_related("share").filter(pk=upload_id).first()
    if session is None:
        raise ServiceError("not_found", "This upload was not found.", 404)
    _check_owner(session.share, draft_token, user)

    if session.status == UploadSession.Status.COMPLETED and session.item_id:
        return session
    if session.status in (UploadSession.Status.ABORTED, UploadSession.Status.FAILED):
        raise ServiceError(
            "upload_failed", "This upload is no longer active. Please upload the file again.", 409
        )
    if session.status == UploadSession.Status.EXPIRED or session.expires_at <= now:
        UploadSession.objects.filter(pk=session.pk, item__isnull=True).update(
            status=UploadSession.Status.EXPIRED, updated_at=now
        )
        _delete_objects_best_effort([session.object_path])
        raise ServiceError(
            "upload_expired",
            "This upload took too long and expired. Please upload the file again.",
            410,
        )

    share = session.share
    if share.status != Share.Status.PENDING:
        raise ServiceError("invalid_state", "This share is no longer editable.", 409)
    ft = session.file_type
    if ft is None:
        _fail_session(session, now)
        raise ServiceError("unsupported_file_type", "This file type is not supported.", 400)
    limits = share.limits
    if session.expected_size > limits["max_file_bytes"]:
        _fail_session(session, now)
        raise ServiceError(
            "file_too_large",
            f"Each file can be up to {format_bytes(limits['max_file_bytes'])} on your plan.",
            413,
        )

    # --- Verify the uploaded object directly against Supabase --------------
    storage = _storage()
    failure: ServiceError | None = None
    try:
        info = storage.head_object(session.object_path)
        if info is None:
            raise ServiceError(
                "upload_incomplete",
                "The file was not fully uploaded. Please retry the upload.",
                409,
            )
        actual_size = int(info["size"])
        if actual_size != session.expected_size:
            failure = ServiceError(
                "upload_size_mismatch",
                "The uploaded file size did not match. Please upload the file again.",
                400,
            )
        stored_type = (info.get("content_type") or "").split(";")[0].strip().lower()
        expected_type = ft.content_type.split(";")[0].strip().lower()
        if failure is None and stored_type and stored_type != expected_type:
            failure = ServiceError(
                "invalid_file_content",
                "The file contents do not match its file type.",
                400,
            )
        if failure is None:
            head = storage.fetch_prefix(session.object_path, 4096)
            if len(head) > actual_size:
                head = head[:actual_size]
            if not verify_signature(ft.signature, head):
                failure = ServiceError(
                    "invalid_file_content",
                    "The file contents do not match its file type.",
                    400,
                )
    except StorageUnavailable as exc:
        # Leave the session authorized so the client can retry verification.
        raise ServiceError(
            "storage_unavailable",
            "File storage is temporarily unavailable. Please try again.",
            503,
        ) from exc
    except StorageNotFound as exc:
        raise ServiceError(
            "upload_incomplete",
            "The file was not fully uploaded. Please retry the upload.",
            409,
        ) from exc

    if failure is not None:
        _fail_session(session, now)
        raise failure

    actual_size = session.expected_size
    failed_error: ServiceError | None = None
    with transaction.atomic():
        share_locked = Share.objects.select_for_update().filter(pk=share.pk).first()
        # Lock only the upload session row. Do not join the nullable item
        # relation here: PostgreSQL rejects FOR UPDATE on the nullable side of
        # an outer join. The item is loaded separately only when needed.
        session_locked = (
            UploadSession.objects.select_for_update()
            .filter(pk=session.pk)
            .first()
        )
        if share_locked is None or session_locked is None:
            raise ServiceError("not_found", "This upload was not found.", 404)
        if session_locked.status == UploadSession.Status.COMPLETED and session_locked.item_id:
            return session_locked
        if share_locked.status != Share.Status.PENDING:
            failed_error = ServiceError("invalid_state", "This share is no longer editable.", 409)
        elif session_locked.status != UploadSession.Status.AUTHORIZED:
            failed_error = ServiceError(
                "upload_failed",
                "This upload is no longer active. Please upload the file again.",
                409,
            )
        else:
            limits = share_locked.limits
            committed, file_items = _items_summary(share_locked)
            others_total, others_count = _active_sessions_summary(
                share_locked, now, exclude_id=session_locked.pk
            )
            if file_items + others_count + 1 > limits["max_files"]:
                failed_error = ServiceError(
                    "too_many_files",
                    f"You can add up to {limits['max_files']} files to one share on your plan.",
                    400,
                )
            elif committed + others_total + actual_size > limits["max_total_bytes"]:
                failed_error = ServiceError(
                    "combined_size_exceeded",
                    f"This share would exceed the {format_bytes(limits['max_total_bytes'])} total limit for your plan.",
                    413,
                )
            else:
                max_order = share_locked.items.aggregate(m=Max("display_order"))["m"] or 0
                item = ShareItem.objects.create(
                    share=share_locked,
                    item_type=(
                        ShareItem.ItemType.IMAGE
                        if ft.kind == "image"
                        else ShareItem.ItemType.FILE
                    ),
                    original_filename=session_locked.original_filename,
                    mime_type=ft.mime,
                    size_bytes=actual_size,
                    storage_path=session_locked.object_path,
                    display_order=max_order + 1,
                )
                session_locked.status = UploadSession.Status.COMPLETED
                session_locked.verification_status = UploadSession.VerificationStatus.VERIFIED
                session_locked.verified_size = actual_size
                session_locked.validated_mime = ft.mime
                session_locked.item = item
                session_locked.completed_at = now
                session_locked.save(
                    update_fields=[
                        "status",
                        "verification_status",
                        "verified_size",
                        "validated_mime",
                        "item",
                        "completed_at",
                        "updated_at",
                    ]
                )
                _sync_share_totals(share_locked)
                return session_locked
        # Persist the failure state before leaving the transaction.
        session_locked.status = UploadSession.Status.FAILED
        session_locked.verification_status = UploadSession.VerificationStatus.FAILED
        session_locked.save(update_fields=["status", "verification_status", "updated_at"])

    if failed_error is not None:
        deleted, failed = _delete_objects_best_effort([session.object_path])
        if deleted and not failed:
            UploadSession.objects.filter(pk=session.pk).update(object_cleaned_at=timezone.now())
        raise failed_error
    raise ServiceError("upload_failed", "The upload could not be completed. Please try again.", 409)


def abort_upload(upload_id, *, draft_token: str | None, user) -> dict:
    now = timezone.now()
    with transaction.atomic():
        # Lock the share before the upload session, the same order used by
        # complete_upload(), so concurrent complete and abort calls cannot
        # deadlock on PostgreSQL.
        share_id = (
            UploadSession.objects.filter(pk=upload_id)
            .values_list("share_id", flat=True)
            .first()
        )
        if share_id is None:
            raise ServiceError("not_found", "This upload was not found.", 404)
        share = Share.objects.select_for_update().filter(pk=share_id).first()
        if share is None:
            raise ServiceError("not_found", "This upload was not found.", 404)
        session = UploadSession.objects.select_for_update().filter(pk=upload_id).first()
        if session is None:
            raise ServiceError("not_found", "This upload was not found.", 404)
        _check_owner(share, draft_token, user)
        if share.status != Share.Status.PENDING:
            raise ServiceError("invalid_state", "This share is no longer editable.", 409)
        if session.status == UploadSession.Status.COMPLETED:
            raise ServiceError(
                "invalid_state",
                "This file was already uploaded. Remove it from the share instead.",
                409,
            )
        if session.status in (
            UploadSession.Status.AUTHORIZED,
            UploadSession.Status.EXPIRED,
            UploadSession.Status.FAILED,
        ):
            session.status = UploadSession.Status.ABORTED
            session.save(update_fields=["status", "updated_at"])
        session_pk = session.pk
        path = session.object_path

    if not session.object_cleaned_at:
        deleted, failed = _delete_objects_best_effort([path])
        if deleted and not failed:
            UploadSession.objects.filter(pk=session_pk, item__isnull=True).update(
                object_cleaned_at=now
            )
    return {"aborted": True}


# ---------------------------------------------------------------------------
# Finalize: generate the code atomically and activate the share
# ---------------------------------------------------------------------------
def finalize_share(
    share_id,
    *,
    draft_token: str | None,
    user,
    include_link: bool = True,
    request=None,
) -> dict:
    now = timezone.now()
    with transaction.atomic():
        share = _lock_pending_share(share_id, draft_token, user, now)
        limits = share.limits
        # Content can be up to 1 MB per item and is not part of this response.
        items = list(share.items.only("id", "size_bytes", "item_type"))
        if not items:
            raise ServiceError(
                "empty_share", "Add at least one item before generating an access code.", 400
            )
        total = sum(item.size_bytes for item in items)
        file_count = sum(1 for item in items if item.is_file_like)
        if file_count > limits["max_files"]:
            raise ServiceError(
                "too_many_files",
                f"You can add up to {limits['max_files']} files to one share on your plan.",
                400,
            )
        if total > limits["max_total_bytes"]:
            raise ServiceError(
                "combined_size_exceeded",
                f"This share exceeds the {format_bytes(limits['max_total_bytes'])} total limit for your plan.",
                413,
            )

        length = share.code_length
        if length not in CODE_LENGTHS:
            raise ServiceError("invalid_code_length", "Choose a 4-digit or 6-digit access code.", 400)

        if length == 4:
            active_four = Share.objects.filter(
                code_length=4, status=Share.Status.ACTIVE
            ).count()
            if active_four >= CODE_SPACE_SIZE[4]:
                raise ServiceError(
                    "code_space_exhausted",
                    "All 4-digit codes are in use right now. Choose a 6-digit code instead.",
                    409,
                )

        activated = False
        code = ""
        link_token = ""
        management_token = ""
        for _attempt in range(MAX_CODE_GENERATION_ATTEMPTS):
            candidate_code = codes.generate_numeric_code(length)
            candidate_digest = codes.digest_access_code(candidate_code, length)
            if Share.objects.filter(
                code_length=length,
                code_digest=candidate_digest,
                status=Share.Status.ACTIVE,
            ).exists():
                continue
            candidate_link = codes.generate_token() if include_link else ""
            candidate_link_digest = (
                codes.digest_token(candidate_link, "link") if candidate_link else ""
            )
            if candidate_link_digest and Share.objects.filter(
                link_token_digest=candidate_link_digest, status=Share.Status.ACTIVE
            ).exists():
                continue
            candidate_management = codes.generate_token()
            candidate_management_digest = codes.digest_token(candidate_management, "management")
            try:
                with transaction.atomic():
                    share.code_digest = candidate_digest
                    share.link_token_digest = candidate_link_digest
                    share.management_token_digest = candidate_management_digest
                    share.draft_token_digest = ""
                    share.status = Share.Status.ACTIVE
                    share.is_complete = True
                    share.activated_at = now
                    share.expires_at = now + timedelta(seconds=share.expiry_seconds)
                    share.total_size = total
                    share.file_count = file_count
                    share.item_count = len(items)
                    share.save(
                        update_fields=[
                            "code_digest",
                            "link_token_digest",
                            "management_token_digest",
                            "draft_token_digest",
                            "status",
                            "is_complete",
                            "activated_at",
                            "expires_at",
                            "total_size",
                            "file_count",
                            "item_count",
                            "updated_at",
                        ]
                    )
                code = candidate_code
                link_token = candidate_link
                management_token = candidate_management
                activated = True
                break
            except IntegrityError:
                # Concurrent finalize took this code or link token; try another.
                continue

        if not activated:
            raise ServiceError(
                "code_generation_failed",
                "We could not generate a unique access code right now. Please try again.",
                503,
            )

        # Leftover in-flight sessions are no longer part of the share.
        share.upload_sessions.filter(status=UploadSession.Status.AUTHORIZED).update(
            status=UploadSession.Status.ABORTED, expires_at=now, updated_at=now
        )
        share.upload_sessions.filter(status=UploadSession.Status.COMPLETED).delete()

        get_absolute = request.build_absolute_uri if request is not None else (lambda p: p)
        share_url = get_absolute(f"/s/{link_token}/") if link_token else ""
        manage_url = get_absolute(f"/manage/{management_token}/")

    qr_data_url = make_qr_data_url(share_url) if share_url else ""
    return {
        "id": str(share.id),
        "code": code,
        "code_length": length,
        "share_url": share_url,
        "manage_url": manage_url,
        "qr_data_url": qr_data_url,
        "expires_at": share.expires_at.isoformat(),
        "expiry_seconds": share.expiry_seconds,
        "expiry_label": expiry_label(share.expiry_seconds),
        "total_size": total,
        "file_count": file_count,
        "item_count": len(items),
    }


def make_qr_data_url(data: str) -> str:
    """Generate a QR code SVG data URL that encodes exactly the given link."""
    import qrcode
    import qrcode.image.svg

    qr = qrcode.QRCode(
        error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=10, border=2
    )
    qr.add_data(data)
    qr.make(fit=True)
    image = qr.make_image(image_factory=qrcode.image.svg.SvgPathImage)
    buffer = io.BytesIO()
    image.save(buffer)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded}"


# ---------------------------------------------------------------------------
# Retrieval and throttling
# ---------------------------------------------------------------------------
def _rate_limit_error(seconds: int) -> ServiceError:
    minutes = max(1, math.ceil(seconds / 60))
    return ServiceError(
        "rate_limited",
        f"Too many attempts. Try again in {minutes} minute{'s' if minutes != 1 else ''}.",
        429,
        {"retry_after": int(seconds)},
    )


def _retrieval_lock_seconds(entry, now) -> int:
    if entry and entry.locked_until and entry.locked_until > now:
        return max(1, int((entry.locked_until - now).total_seconds()))
    return 0


def _record_retrieval_failure(key: str, now) -> int:
    # Two simultaneous first failures can both try to create the row. The loser
    # retries once against the row the winner created instead of failing with
    # an IntegrityError.
    for attempt in range(2):
        try:
            with transaction.atomic():
                entry = RateLimitEntry.objects.select_for_update().filter(key=key).first()
                if entry is None:
                    RateLimitEntry.objects.create(
                        key=key, failures=1, window_started_at=now, locked_until=None
                    )
                    return 0
                if entry.locked_until:
                    if entry.locked_until > now:
                        return max(1, int((entry.locked_until - now).total_seconds()))
                    # Cooldown finished: start a fresh window.
                    entry.locked_until = None
                    entry.failures = 0
                    entry.window_started_at = now
                if now - entry.window_started_at > timedelta(seconds=settings.RATE_LIMIT_WINDOW):
                    entry.failures = 0
                    entry.window_started_at = now
                entry.failures += 1
                if entry.failures >= settings.RATE_LIMIT_MAX_FAILURES:
                    entry.locked_until = now + timedelta(seconds=settings.RATE_LIMIT_LOCK_SECONDS)
                entry.save(
                    update_fields=["failures", "window_started_at", "locked_until", "updated_at"]
                )
                if entry.locked_until and entry.locked_until > now:
                    return max(1, int((entry.locked_until - now).total_seconds()))
                return 0
        except IntegrityError:
            if attempt == 1:
                raise
    return 0


def _reset_retrieval_failures(key: str) -> None:
    RateLimitEntry.objects.filter(key=key).delete()


def _generic_retrieval_error() -> ServiceError:
    return ServiceError(
        "retrieval_failed",
        "The access code is invalid or the share has expired.",
        404,
    )


def issue_retrieval_token(share: Share) -> str:
    return signing.dumps(
        {"sid": str(share.id)},
        key=settings.CLIPNETIC_HMAC_KEY,
        salt=RETRIEVAL_SALT,
        compress=False,
    )


def validate_retrieval_token(share_id, token) -> bool:
    if not token or not isinstance(token, str) or len(token) > 2048:
        return False
    try:
        payload = signing.loads(
            token,
            key=settings.CLIPNETIC_HMAC_KEY,
            salt=RETRIEVAL_SALT,
            max_age=settings.RETRIEVAL_TOKEN_MAX_AGE,
        )
    except (signing.BadSignature, signing.SignatureExpired, ValueError, TypeError):
        return False
    return isinstance(payload, dict) and hmac.compare_digest(
        str(payload.get("sid", "")), str(share_id)
    )


def _item_payload(item: ShareItem, share: Share, retrieval_token: str) -> dict:
    data = {
        "id": str(item.id),
        "type": item.item_type,
        "kind": item.kind,
        "name": item.original_filename if item.is_file_like else "",
        "size_bytes": item.size_bytes,
        "mime_type": item.mime_type,
        "preview": item.preview_kind,
        "open_url": None,
        "download_url": None,
    }
    if item.is_textual:
        data["content"] = item.content
    else:
        base = reverse(
            "share_content_file",
            kwargs={"share_id": share.id, "item_id": item.id},
        )
        data["open_url"] = f"{base}?{urlencode({'mode': 'open', 't': retrieval_token})}"
        data["download_url"] = f"{base}?{urlencode({'mode': 'download', 't': retrieval_token})}"
        data["extension"] = item.extension
    return data


def _build_retrieval_payload(share: Share, now) -> dict:
    token = issue_retrieval_token(share)
    items = list(
        share.items.only(
            "id", "item_type", "original_filename", "mime_type", "size_bytes", "content"
        )
    )
    zip_url = (
        f"{reverse('share_content_zip', kwargs={'share_id': share.id})}?"
        f"{urlencode({'t': token})}"
        if items
        else None
    )
    remaining = 0
    if share.expires_at:
        remaining = max(0, int((share.expires_at - now).total_seconds()))
    return {
        "retrieval_token": token,
        "share": {
            "id": str(share.id),
            "item_count": len(items),
            "total_size": sum(item.size_bytes for item in items),
            "expires_at": share.expires_at.isoformat() if share.expires_at else None,
            "remaining_seconds": remaining,
        },
        "items": [_item_payload(item, share, token) for item in items],
        "zip_url": zip_url,
    }


def retrieve_by_code(code, *, ip: str = "") -> dict:
    if not isinstance(code, str):
        raise ServiceError("invalid_code", "Enter a 4-digit or 6-digit access code.", 400)
    candidate = code.strip()
    if (
        len(candidate) not in CODE_LENGTHS
        or not candidate.isascii()
        or not candidate.isdigit()
    ):
        raise ServiceError("invalid_code", "Enter a 4-digit or 6-digit access code.", 400)

    now = timezone.now()
    key = f"retrieve:{codes.ip_bucket(ip)}"
    entry = RateLimitEntry.objects.filter(key=key).first()
    locked = _retrieval_lock_seconds(entry, now)
    if locked:
        raise _rate_limit_error(locked)

    digest = codes.digest_access_code(candidate, len(candidate))
    share = Share.objects.filter(
        code_length=len(candidate), code_digest=digest, status=Share.Status.ACTIVE
    ).first()
    if share is None:
        locked = _record_retrieval_failure(key, now)
        if locked:
            raise _rate_limit_error(locked)
        raise _generic_retrieval_error()

    if not share.is_accessible(now):
        expire_share(share.pk)
        locked = _record_retrieval_failure(key, now)
        if locked:
            raise _rate_limit_error(locked)
        raise _generic_retrieval_error()

    # Only write when a failure record exists; successful codes usually have none.
    if entry is not None:
        _reset_retrieval_failures(key)
    return _build_retrieval_payload(share, now)


def _generic_link_error() -> ServiceError:
    return ServiceError("link_failed", "This sharing link is invalid or has expired.", 404)


def retrieve_by_link(token) -> dict:
    if not isinstance(token, str) or not CODE_TOKEN_RE.match(token):
        raise _generic_link_error()
    now = timezone.now()
    digest = codes.digest_token(token, "link")
    share = Share.objects.filter(link_token_digest=digest).first()
    if share is None:
        raise _generic_link_error()
    if not share.is_accessible(now):
        if share.is_expired(now):
            expire_share(share.pk)
        raise _generic_link_error()
    return _build_retrieval_payload(share, now)


def _check_content_access(share_id, token, now) -> Share:
    if not validate_retrieval_token(share_id, token):
        raise ServiceError("content_unavailable", "This content is no longer available.", 410)
    share = Share.objects.filter(pk=share_id).first()
    if share is None:
        raise ServiceError("content_unavailable", "This content is no longer available.", 410)
    if not share.is_accessible(now):
        if share.is_expired(now):
            expire_share(share.pk)
        raise ServiceError(
            "content_expired",
            "This share has expired and its content is no longer available.",
            410,
        )
    return share


def load_content_target(share_id, item_id, token) -> tuple[Share, ShareItem]:
    share = _check_content_access(share_id, token, timezone.now())
    item = share.items.filter(pk=item_id).first()
    if item is None or not item.storage_path:
        raise ServiceError("content_unavailable", "This content is no longer available.", 404)
    return share, item


def load_share_for_zip(share_id, token) -> Share:
    return _check_content_access(share_id, token, timezone.now())


# ---------------------------------------------------------------------------
# Management
# ---------------------------------------------------------------------------
def _find_by_management_token(token) -> Share:
    if not isinstance(token, str) or not CODE_TOKEN_RE.match(token):
        raise ServiceError("not_found", "This management link is invalid.", 404)
    digest = codes.digest_token(token, "management")
    share = Share.objects.filter(management_token_digest=digest).first()
    if share is None:
        raise ServiceError("not_found", "This management link is invalid.", 404)
    return share


def _management_payload(share: Share, now) -> dict:
    items = []
    total = 0
    file_count = 0
    for item in share.items.defer("content"):
        total += item.size_bytes
        if item.is_file_like:
            file_count += 1
            label = item.original_filename or "File"
        elif item.item_type == ShareItem.ItemType.TEXT:
            label = "Text note"
        else:
            label = "Code snippet"
        items.append(
            {
                "id": str(item.id),
                "type": item.item_type,
                "kind": item.kind,
                "name": label,
                "size_bytes": item.size_bytes,
            }
        )
    remaining = 0
    if share.status == Share.Status.ACTIVE and share.expires_at:
        remaining = max(0, int((share.expires_at - now).total_seconds()))
    return {
        "id": str(share.id),
        "status": share.status,
        "is_accessible": share.is_accessible(now),
        "created_at": share.created_at.isoformat(),
        "activated_at": share.activated_at.isoformat() if share.activated_at else None,
        "expires_at": share.expires_at.isoformat() if share.expires_at else None,
        "remaining_seconds": remaining,
        "code_length": share.code_length,
        "total_size": total,
        "file_count": file_count,
        "item_count": len(items),
        "items": items,
        "can_revoke": share.status == Share.Status.ACTIVE,
        "storage_cleaned": share.storage_cleaned_at is not None,
    }


def get_management_info(token) -> dict:
    share = _find_by_management_token(token)
    now = timezone.now()
    if share.is_expired(now):
        expire_share(share.pk)
        share = Share.objects.filter(pk=share.pk).first()
        if share is None:
            raise ServiceError("not_found", "This management link is invalid.", 404)
    return _management_payload(share, now)


def revoke_share_by_token(token) -> dict:
    share = _find_by_management_token(token)
    if share.status == Share.Status.PENDING:
        invalidate_share(share.pk, Share.Status.ABORTED)
    elif share.status in (Share.Status.ACTIVE, Share.Status.EXPIRED):
        invalidate_share(share.pk, Share.Status.REVOKED)
    result = purge_share(share.pk)
    return {
        "status": "revoked",
        "cleaned": bool(result.get("cleaned")),
        "files_deleted": bool(result.get("cleaned")),
        "objects_deleted": result.get("objects_deleted", 0),
    }


def delete_share_by_token(token) -> dict:
    share = _find_by_management_token(token)
    share_pk = share.pk
    if share.status == Share.Status.PENDING:
        invalidate_share(share_pk, Share.Status.ABORTED)
    elif share.status in (Share.Status.ACTIVE, Share.Status.EXPIRED):
        invalidate_share(share_pk, Share.Status.REVOKED)
    result = purge_share(share_pk)
    if result.get("cleaned"):
        Share.objects.filter(pk=share_pk).delete()
        return {"status": "deleted", "deleted": True, "cleaned": True}
    return {
        "status": "revoked",
        "deleted": False,
        "cleaned": False,
        "message": "The share is now inaccessible, but file deletion could not be confirmed. Cleanup will retry automatically.",
    }


def list_owned_shares(user) -> list[dict]:
    now = timezone.now()
    shares = list(
        Share.objects.filter(user=user)
        .only("id", "status", "created_at", "expires_at", "total_size", "item_count", "file_count")
        .order_by("-created_at")[:20]
    )
    output = []
    for share in shares:
        if share.is_expired(now):
            # Make the share unusable immediately. Storage deletion is left to
            # the cleanup job so opening the account page never waits on the
            # storage provider for every expired share.
            invalidate_share(share.pk, Share.Status.EXPIRED, require_expired=True)
            share.status = Share.Status.EXPIRED
            share.code_digest = ""
            share.link_token_digest = ""
            share.draft_token_digest = ""
            share.is_complete = False
        output.append(
            {
                "id": str(share.id),
                "status": share.status,
                "created_at": share.created_at.isoformat(),
                "expires_at": share.expires_at.isoformat() if share.expires_at else None,
                "remaining_seconds": (
                    max(0, int((share.expires_at - now).total_seconds()))
                    if share.status == Share.Status.ACTIVE and share.expires_at
                    else 0
                ),
                "total_size": share.total_size,
                "item_count": share.item_count,
                "file_count": share.file_count,
                "can_revoke": share.status == Share.Status.ACTIVE,
            }
        )
    return output


def revoke_owned_share(user, share_id) -> dict:
    share = Share.objects.filter(pk=share_id, user=user).first()
    if share is None:
        raise ServiceError("not_found", "This share was not found.", 404)
    if share.status == Share.Status.PENDING:
        invalidate_share(share.pk, Share.Status.ABORTED)
    elif share.status == Share.Status.ACTIVE:
        invalidate_share(share.pk, Share.Status.REVOKED)
    result = purge_share(share.pk)
    return {
        "status": "revoked" if share.status != Share.Status.PENDING else "aborted",
        "cleaned": bool(result.get("cleaned")),
    }


def delete_account(user) -> dict:
    """Revoke and delete every share owned by the user, then delete the account.

    Fails safely: if storage deletion cannot be confirmed for any share, the
    account is kept so cleanup can be retried and files are never orphaned.
    """
    shares = list(Share.objects.filter(user=user).only("id", "status"))
    failed = 0
    for share in shares:
        status = (
            Share.Status.ABORTED if share.status == Share.Status.PENDING else Share.Status.REVOKED
        )
        invalidate_share(share.pk, status)
        result = purge_share(share.pk)
        if not result.get("cleaned"):
            failed += 1
    if failed:
        raise ServiceError(
            "storage_unavailable",
            "Your account could not be deleted because some files could not be removed right now. Please try again in a few minutes.",
            503,
        )
    user_id = user.pk
    user.delete()
    return {"deleted": True, "user_id": user_id}
