"""Storage error types (kept separate so services can import them cheaply)."""
from __future__ import annotations


class StorageError(Exception):
    """Base error for storage operations. Messages are safe to log internally."""


class StorageUnavailable(StorageError):
    """Supabase Storage could not be reached or returned a server error."""


class StorageNotFound(StorageError):
    """The requested object does not exist in the bucket."""


__all__ = ["StorageError", "StorageNotFound", "StorageUnavailable"]
