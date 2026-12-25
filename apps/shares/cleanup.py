"""Expiry, revocation and cleanup of shares and storage objects.

Deletion is reported as complete only after Supabase Storage confirms that the
objects are gone. If confirmation fails, the share stays inaccessible and the
cleanup job retries later.
"""
from __future__ import annotations

import logging
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.storage import client as storage_client
from apps.storage.exceptions import StorageError

from .models import Share, UploadSession

logger = logging.getLogger("clipnetic.cleanup")


def _delete_objects_best_effort(paths: list[str]) -> tuple[list[str], list[str]]:
    unique = [p for p in dict.fromkeys(paths) if p]
    if not unique:
        return [], []
    try:
        return storage_client.get_storage().delete_objects(unique)
    except StorageError as exc:
        logger.warning("Storage delete failed: %s", exc.__class__.__name__)
        return [], unique


def invalidate_share(share_id, new_status: str, *, require_expired: bool = False) -> bool:
    """Immediately invalidate code, link and draft access for a share."""
    now = timezone.now()
    with transaction.atomic():
        share = Share.objects.select_for_update().filter(pk=share_id).first()
        if share is None:
            return False
        if require_expired:
            if share.status != Share.Status.ACTIVE:
                return False
            if share.expires_at is not None and share.expires_at > now:
                return False
        share.status = new_status
        share.code_digest = ""
        share.link_token_digest = ""
        share.draft_token_digest = ""
        share.is_complete = False
        share.save(
            update_fields=[
                "status",
                "code_digest",
                "link_token_digest",
                "draft_token_digest",
                "is_complete",
                "updated_at",
            ]
        )
        return True


def purge_share(share_id) -> dict:
    """Delete stored objects and database content for an inactive share.

    The share must already be expired, revoked or aborted. Deletion is only
    marked complete when every storage object is confirmed absent.
    """
    now = timezone.now()
    share = Share.objects.filter(pk=share_id).first()
    if share is None:
        return {"cleaned": True, "objects_deleted": 0, "objects_failed": 0}
    if share.status not in (Share.Status.EXPIRED, Share.Status.REVOKED, Share.Status.ABORTED):
        return {"cleaned": False, "objects_deleted": 0, "objects_failed": 0}
    if share.storage_cleaned_at is not None:
        return {"cleaned": True, "objects_deleted": 0, "objects_failed": 0}

    item_paths = list(
        share.items.exclude(storage_path="").values_list("storage_path", flat=True)
    )
    session_paths = list(
        share.upload_sessions.filter(
            item__isnull=True, object_cleaned_at__isnull=True
        ).values_list("object_path", flat=True)
    )
    # Only delete objects under this share's own namespace. This guards
    # against deleting files that belong to another share even if a stored
    # path were ever corrupted.
    prefix = f"shares/{share.id.hex}/"
    paths = []
    for path in dict.fromkeys(item_paths + session_paths):
        if not path:
            continue
        if not path.startswith(prefix):
            logger.error("Skipping storage path outside the namespace of share %s", share_id)
            continue
        paths.append(path)
    deleted, failed = _delete_objects_best_effort(paths)
    if failed:
        logger.warning("Cleanup pending for share %s: %s objects not confirmed", share_id, len(failed))
        return {"cleaned": False, "objects_deleted": len(deleted), "objects_failed": len(failed)}

    with transaction.atomic():
        locked = Share.objects.select_for_update().filter(pk=share_id).first()
        if locked is None:
            return {"cleaned": True, "objects_deleted": len(deleted), "objects_failed": 0}
        if locked.status not in (
            Share.Status.EXPIRED,
            Share.Status.REVOKED,
            Share.Status.ABORTED,
        ):
            return {"cleaned": False, "objects_deleted": len(deleted), "objects_failed": 0}
        locked.items.all().delete()
        locked.upload_sessions.all().delete()
        if locked.status == Share.Status.ABORTED:
            locked.delete()
            return {
                "cleaned": True,
                "objects_deleted": len(deleted),
                "objects_failed": 0,
                "record_deleted": True,
            }
        locked.total_size = 0
        locked.file_count = 0
        locked.item_count = 0
        locked.storage_cleaned_at = now
        locked.save(
            update_fields=[
                "total_size",
                "file_count",
                "item_count",
                "storage_cleaned_at",
                "updated_at",
            ]
        )
    return {"cleaned": True, "objects_deleted": len(deleted), "objects_failed": 0}


def expire_share(share_id) -> dict:
    """Expire a share whose expiry time has passed, then clean it up."""
    changed = invalidate_share(share_id, Share.Status.EXPIRED, require_expired=True)
    result = purge_share(share_id)
    result["expired"] = changed
    return result


def abandon_pending_share(share_id) -> dict:
    """Abort a pending draft share and clean up its partial uploads."""
    invalidate_share(share_id, Share.Status.ABORTED)
    return purge_share(share_id)


def cleanup_upload_sessions(now, batch_size: int) -> dict:
    """Remove objects for expired, failed or aborted uploads that have no item."""
    result = {"uploads_cleaned": 0, "objects_deleted": 0, "failures": 0}
    sessions = list(
        UploadSession.objects.filter(
            status__in=[
                UploadSession.Status.AUTHORIZED,
                UploadSession.Status.FAILED,
                UploadSession.Status.ABORTED,
                UploadSession.Status.EXPIRED,
            ],
            object_cleaned_at__isnull=True,
            expires_at__lte=now,
            item__isnull=True,
        )[:batch_size]
    )
    for session in sessions:
        deleted, failed = _delete_objects_best_effort([session.object_path])
        if failed:
            result["failures"] += 1
            continue
        stamp = timezone.now()
        updates = {"object_cleaned_at": stamp, "updated_at": stamp}
        if session.status == UploadSession.Status.AUTHORIZED:
            updates["status"] = UploadSession.Status.EXPIRED
        UploadSession.objects.filter(pk=session.pk, item__isnull=True).update(**updates)
        result["uploads_cleaned"] += 1
        result["objects_deleted"] += len(deleted)
    return result


def cleanup_abandoned_drafts(now, batch_size: int) -> dict:
    """Abort pending drafts older than the draft TTL."""
    result = {"drafts_aborted": 0, "objects_deleted": 0, "failures": 0}
    cutoff = now - timedelta(seconds=settings.DRAFT_SHARE_TTL)
    ids = list(
        Share.objects.filter(status=Share.Status.PENDING, created_at__lte=cutoff).values_list(
            "id", flat=True
        )[:batch_size]
    )
    for share_id in ids:
        now_inner = timezone.now()
        with transaction.atomic():
            share = Share.objects.select_for_update().filter(pk=share_id).first()
            if share is None or share.status != Share.Status.PENDING:
                continue
            if share.created_at > now_inner - timedelta(seconds=settings.DRAFT_SHARE_TTL):
                continue
            share.status = Share.Status.ABORTED
            share.code_digest = ""
            share.link_token_digest = ""
            share.draft_token_digest = ""
            share.is_complete = False
            share.save(
                update_fields=[
                    "status",
                    "code_digest",
                    "link_token_digest",
                    "draft_token_digest",
                    "is_complete",
                    "updated_at",
                ]
            )
        outcome = purge_share(share_id)
        result["drafts_aborted"] += 1
        result["objects_deleted"] += outcome.get("objects_deleted", 0)
        if not outcome.get("cleaned"):
            result["failures"] += 1
    return result


def cleanup_expired(now=None) -> dict:
    """Full cleanup pass used by the Vercel cron endpoint and management command."""
    now = now or timezone.now()
    batch = settings.CLEANUP_BATCH_SIZE
    summary = {
        "expired_shares": 0,
        "expired_cleaned": 0,
        "drafts_aborted": 0,
        "revoked_cleaned": 0,
        "aborted_cleaned": 0,
        "uploads_cleaned": 0,
        "objects_deleted": 0,
        "failures": 0,
    }

    # 1. Expire active shares whose time has passed.
    expired_ids = list(
        Share.objects.filter(status=Share.Status.ACTIVE, expires_at__lte=now).values_list(
            "id", flat=True
        )[:batch]
    )
    for share_id in expired_ids:
        outcome = expire_share(share_id)
        summary["expired_shares"] += 1
        summary["objects_deleted"] += outcome.get("objects_deleted", 0)
        if outcome.get("cleaned"):
            summary["expired_cleaned"] += 1
        else:
            summary["failures"] += 1

    # 2. Retry cleanup for shares whose storage deletion was not confirmed.
    # ABORTED drafts are included so failed draft and upload cleanups retry too.
    retry_rows = list(
        Share.objects.filter(
            status__in=[Share.Status.EXPIRED, Share.Status.REVOKED, Share.Status.ABORTED],
            storage_cleaned_at__isnull=True,
        )
        .exclude(id__in=expired_ids)
        .values_list("id", "status")[:batch]
    )
    for share_id, share_status in retry_rows:
        outcome = purge_share(share_id)
        if outcome.get("cleaned"):
            key = "aborted_cleaned" if share_status == Share.Status.ABORTED else "revoked_cleaned"
            summary[key] += 1
            summary["objects_deleted"] += outcome.get("objects_deleted", 0)
        else:
            summary["failures"] += 1

    # 3. Abort and clean stale pending drafts.
    drafts = cleanup_abandoned_drafts(now, batch)
    summary["drafts_aborted"] += drafts["drafts_aborted"]
    summary["objects_deleted"] += drafts["objects_deleted"]
    summary["failures"] += drafts["failures"]

    # 4. Clean expired upload sessions that never became items.
    uploads = cleanup_upload_sessions(now, batch)
    summary["uploads_cleaned"] += uploads["uploads_cleaned"]
    summary["objects_deleted"] += uploads["objects_deleted"]
    summary["failures"] += uploads["failures"]

    return summary
