"""Cryptographic helpers for access codes and high-entropy tokens.

Raw access codes and tokens are never stored. Only keyed HMAC-SHA256 digests
are persisted, with a different domain string for each purpose.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from .constants import CODE_LENGTHS


def _key() -> bytes:
    key = getattr(settings, "CLIPNETIC_HMAC_KEY", None)
    if not key:
        raise ImproperlyConfigured("CLIPNETIC_HMAC_KEY is not configured.")
    return str(key).encode("utf-8")


def _digest(purpose: str, value: str) -> str:
    message = f"clipnetic:v1:{purpose}:{value}".encode("utf-8")
    return hmac.new(_key(), message, hashlib.sha256).hexdigest()


def generate_numeric_code(length: int) -> str:
    """Generate a cryptographically secure numeric code, keeping leading zeros."""
    if length not in CODE_LENGTHS:
        raise ValueError("Unsupported access code length.")
    return str(secrets.randbelow(10**length)).zfill(length)


def digest_access_code(code: str, length: int | None = None) -> str:
    actual_length = len(code) if length is None else length
    return _digest(f"access-code:{actual_length}", code)


def generate_token() -> str:
    """High-entropy URL-safe token (256 bits)."""
    return secrets.token_urlsafe(32)


def digest_token(token: str, purpose: str) -> str:
    """Digest for draft, link, management and guest-reference tokens."""
    return _digest(f"token:{purpose}", token)


def ip_bucket(ip: str) -> str:
    """Non-reversible key for rate limit records (raw IPs are not stored)."""
    return _digest("ip", ip or "unknown")[:48]
