"""Relational models for shares, items, upload sessions and retrieval throttling."""
from __future__ import annotations

import uuid
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

from .codes import digest_access_code, digest_token, generate_token
from .constants import (
    DEFAULT_CODE_LENGTH,
    GUEST_LIMITS,
    MEMBER_LIMITS,
    SUPPORTED_FORMAT_GROUPS,
)
from .filetypes import FILE_TYPES, classify_file, extension_of


class Share(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACTIVE = "active", "Active"
        EXPIRED = "expired", "Expired"
        REVOKED = "revoked", "Revoked"
        ABORTED = "aborted", "Aborted"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="shares",
    )
    # Ownership reference for guest shares (keyed digest of the draft token).
    guest_ref = models.CharField(max_length=64, blank=True)
    code_length = models.PositiveSmallIntegerField(default=DEFAULT_CODE_LENGTH)
    code_digest = models.CharField(max_length=64, blank=True)
    link_token_digest = models.CharField(max_length=64, blank=True, db_index=True)
    management_token_digest = models.CharField(max_length=64, blank=True, db_index=True)
    draft_token_digest = models.CharField(max_length=64, blank=True)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    expiry_seconds = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)
    activated_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    total_size = models.BigIntegerField(default=0)
    file_count = models.PositiveSmallIntegerField(default=0)
    item_count = models.PositiveSmallIntegerField(default=0)
    is_complete = models.BooleanField(default=False)
    storage_cleaned_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(code_length__in=[4, 6]),
                name="share_code_length_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(expiry_seconds__gt=0),
                name="share_expiry_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(total_size__gte=0),
                name="share_total_size_non_negative",
            ),
            # Codes are unique among active shares of the same length. Expired or
            # revoked shares release their code so the space can be reused.
            models.UniqueConstraint(
                fields=["code_length", "code_digest"],
                condition=models.Q(status="active") & ~models.Q(code_digest=""),
                name="uniq_active_share_code",
            ),
            models.UniqueConstraint(
                fields=["link_token_digest"],
                condition=models.Q(status="active") & ~models.Q(link_token_digest=""),
                name="uniq_active_link_token",
            ),
        ]
        indexes = [
            models.Index(fields=["status", "expires_at"], name="share_status_expires_idx"),
            models.Index(fields=["user", "status"], name="share_user_status_idx"),
            models.Index(fields=["management_token_digest"], name="share_manage_digest_idx"),
        ]

    def __str__(self) -> str:
        return f"Share {self.id} ({self.status})"

    @property
    def is_member_share(self) -> bool:
        return self.user_id is not None

    @property
    def limits(self) -> dict:
        return MEMBER_LIMITS if self.is_member_share else GUEST_LIMITS

    def is_expired(self, now=None) -> bool:
        now = now or timezone.now()
        return self.status == self.Status.ACTIVE and self.expires_at is not None and self.expires_at <= now

    def is_accessible(self, now=None) -> bool:
        now = now or timezone.now()
        return (
            self.status == self.Status.ACTIVE
            and self.is_complete
            and self.expires_at is not None
            and self.expires_at > now
        )

    def is_draft_stale(self, now=None) -> bool:
        now = now or timezone.now()
        if self.status != self.Status.PENDING:
            return False
        return self.created_at <= now - timedelta(seconds=settings.DRAFT_SHARE_TTL)


class ShareItem(models.Model):
    class ItemType(models.TextChoices):
        FILE = "file", "File"
        IMAGE = "image", "Image"
        TEXT = "text", "Text"
        CODE = "code", "Code"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    share = models.ForeignKey(Share, on_delete=models.CASCADE, related_name="items")
    item_type = models.CharField(max_length=10, choices=ItemType.choices)
    original_filename = models.CharField(max_length=180, blank=True)
    mime_type = models.CharField(max_length=120, blank=True)
    size_bytes = models.BigIntegerField()
    storage_path = models.CharField(max_length=512, blank=True)
    content = models.TextField(blank=True)
    display_order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["display_order", "created_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(size_bytes__gte=0),
                name="share_item_size_non_negative",
            ),
            # File/image items must point at a stored object; pasted text/code
            # items must not have a storage path.
            models.CheckConstraint(
                condition=(
                    (models.Q(item_type__in=["file", "image"]) & ~models.Q(storage_path=""))
                    | (models.Q(item_type__in=["text", "code"]) & models.Q(storage_path=""))
                ),
                name="share_item_storage_path_matches_type",
            ),
        ]
        indexes = [
            models.Index(fields=["share", "display_order"], name="share_item_order_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.item_type} item of share {self.share_id}"

    @property
    def is_textual(self) -> bool:
        return self.item_type in (self.ItemType.TEXT, self.ItemType.CODE)

    @property
    def is_file_like(self) -> bool:
        return self.item_type in (self.ItemType.FILE, self.ItemType.IMAGE)

    @property
    def extension(self) -> str:
        return extension_of(self.original_filename)

    @property
    def file_type(self):
        return classify_file(self.original_filename)

    @property
    def kind(self) -> str:
        if self.item_type in (self.ItemType.TEXT, self.ItemType.CODE):
            return self.item_type
        ft = self.file_type
        return ft.kind if ft else "file"

    @property
    def preview_kind(self) -> str | None:
        if self.item_type in (self.ItemType.TEXT, self.ItemType.CODE):
            return self.item_type
        ft = self.file_type
        return ft.preview if ft else None


class UploadSession(models.Model):
    class Status(models.TextChoices):
        AUTHORIZED = "authorized", "Authorized"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"
        ABORTED = "aborted", "Aborted"
        EXPIRED = "expired", "Expired"

    class VerificationStatus(models.TextChoices):
        UNVERIFIED = "unverified", "Unverified"
        VERIFIED = "verified", "Verified"
        FAILED = "failed", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    share = models.ForeignKey(Share, on_delete=models.CASCADE, related_name="upload_sessions")
    item = models.OneToOneField(
        ShareItem,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="upload_session",
    )
    object_path = models.CharField(max_length=512, unique=True)
    original_filename = models.CharField(max_length=180)
    claimed_mime = models.CharField(max_length=120, blank=True)
    validated_mime = models.CharField(max_length=120, blank=True)
    expected_size = models.BigIntegerField()
    verified_size = models.BigIntegerField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.AUTHORIZED)
    verification_status = models.CharField(
        max_length=16,
        choices=VerificationStatus.choices,
        default=VerificationStatus.UNVERIFIED,
    )
    expires_at = models.DateTimeField()
    object_cleaned_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(expected_size__gt=0),
                name="upload_expected_size_positive",
            ),
        ]
        indexes = [
            models.Index(fields=["share", "status"], name="upload_share_status_idx"),
            models.Index(fields=["status", "expires_at"], name="upload_status_expires_idx"),
        ]

    def __str__(self) -> str:
        return f"Upload {self.id} ({self.status})"

    @property
    def file_type(self):
        return classify_file(self.original_filename)


class RateLimitEntry(models.Model):
    """Database-backed counter (works across serverless instances)."""

    key = models.CharField(max_length=120, unique=True)
    failures = models.PositiveIntegerField(default=0)
    window_started_at = models.DateTimeField()
    locked_until = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return self.key


__all__ = [
    "FILE_TYPES",
    "GUEST_LIMITS",
    "MEMBER_LIMITS",
    "RateLimitEntry",
    "SUPPORTED_FORMAT_GROUPS",
    "Share",
    "ShareItem",
    "UploadSession",
    "digest_access_code",
    "digest_token",
    "generate_token",
]
