"""File type policy: extensions, MIME types, signatures and safe usage.

The browser-provided MIME type is only a hint. The server derives the canonical
MIME type from the extension and verifies the file signature bytes after
upload. Executable formats are rejected.
"""
from __future__ import annotations

from dataclasses import dataclass

TEXT_SAFE_CONTENT_TYPE = "text/plain; charset=utf-8"

# Extensions that are always rejected, even if a browser reports a harmless type.
FORBIDDEN_EXTENSIONS = frozenset(
    {
        "exe", "bat", "cmd", "com", "msi", "msp", "scr", "ps1", "psm1", "psd1",
        "sh", "bash", "zsh", "csh", "dll", "so", "dylib", "jar", "vbs", "vbe",
        "wsf", "wsh", "cpl", "msc", "reg", "lnk", "apk", "app", "dmg", "pif",
        "hta", "jse", "paf", "gadget", "application", "xll", "sys", "drv",
    }
)


@dataclass(frozen=True)
class FileType:
    ext: str
    mime: str
    content_type: str  # Content-Type sent to Storage; safe for inline previews
    kind: str  # image, document, text, code, archive, audio, video
    preview: str | None  # image, pdf, audio, video, text, or None
    signature: str
    client_mimes: tuple[str, ...] = ()


def _ft(ext, mime, content_type, kind, preview, signature, client_mimes=()):
    return FileType(ext, mime, content_type, kind, preview, signature, tuple(client_mimes))


FILE_TYPES: dict[str, FileType] = {
    # Images
    "jpg": _ft("jpg", "image/jpeg", "image/jpeg", "image", "image", "jpeg",
               ("image/jpeg", "image/jpg", "image/pjpeg")),
    "jpeg": _ft("jpeg", "image/jpeg", "image/jpeg", "image", "image", "jpeg",
                ("image/jpeg", "image/jpg", "image/pjpeg")),
    "png": _ft("png", "image/png", "image/png", "image", "image", "png", ("image/png",)),
    "webp": _ft("webp", "image/webp", "image/webp", "image", "image", "webp", ("image/webp",)),
    "gif": _ft("gif", "image/gif", "image/gif", "image", "image", "gif", ("image/gif",)),
    # Documents
    "pdf": _ft("pdf", "application/pdf", "application/pdf", "document", "pdf", "pdf",
               ("application/pdf",)),
    "doc": _ft("doc", "application/msword", "application/octet-stream", "document", None, "ole",
               ("application/msword",)),
    "docx": _ft("docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                "application/octet-stream", "document", None, "zip",
                ("application/vnd.openxmlformats-officedocument.wordprocessingml.document",)),
    "xls": _ft("xls", "application/vnd.ms-excel", "application/octet-stream", "document", None, "ole",
               ("application/vnd.ms-excel",)),
    "xlsx": _ft("xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "application/octet-stream", "document", None, "zip",
                ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",)),
    "ppt": _ft("ppt", "application/vnd.ms-powerpoint", "application/octet-stream", "document", None, "ole",
               ("application/vnd.ms-powerpoint",)),
    "pptx": _ft("pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation",
                "application/octet-stream", "document", None, "zip",
                ("application/vnd.openxmlformats-officedocument.presentationml.presentation",)),
    # Text
    "txt": _ft("txt", "text/plain", TEXT_SAFE_CONTENT_TYPE, "text", "text", "text",
               ("text/plain",)),
    "csv": _ft("csv", "text/csv", TEXT_SAFE_CONTENT_TYPE, "text", "text", "text",
               ("text/csv", "application/csv", "text/plain", "application/vnd.ms-excel")),
    "md": _ft("md", "text/markdown", TEXT_SAFE_CONTENT_TYPE, "text", "text", "text",
              ("text/markdown", "text/x-markdown", "text/plain")),
    # Code (stored as text/plain so it is never executed by a browser)
    "py": _ft("py", "text/x-python", TEXT_SAFE_CONTENT_TYPE, "code", "text", "text",
              ("text/x-python", "application/x-python-code", "text/plain")),
    "js": _ft("js", "text/javascript", TEXT_SAFE_CONTENT_TYPE, "code", "text", "text",
              ("text/javascript", "application/javascript", "application/x-javascript", "text/plain")),
    "html": _ft("html", "text/html", TEXT_SAFE_CONTENT_TYPE, "code", "text", "text",
                ("text/html", "application/xhtml+xml", "text/plain")),
    "css": _ft("css", "text/css", TEXT_SAFE_CONTENT_TYPE, "code", "text", "text",
               ("text/css", "text/plain")),
    "java": _ft("java", "text/x-java-source", TEXT_SAFE_CONTENT_TYPE, "code", "text", "text",
                ("text/x-java-source", "text/plain", "application/java")),
    "c": _ft("c", "text/x-csrc", TEXT_SAFE_CONTENT_TYPE, "code", "text", "text",
             ("text/x-csrc", "text/plain", "text/x-c", "application/x-c")),
    "cpp": _ft("cpp", "text/x-c++src", TEXT_SAFE_CONTENT_TYPE, "code", "text", "text",
               ("text/x-c++src", "text/plain", "text/x-c++", "application/x-c++")),
    "php": _ft("php", "application/x-httpd-php", TEXT_SAFE_CONTENT_TYPE, "code", "text", "text",
               ("application/x-httpd-php", "text/x-php", "text/plain")),
    "sql": _ft("sql", "application/sql", TEXT_SAFE_CONTENT_TYPE, "code", "text", "text",
               ("application/sql", "text/x-sql", "text/plain", "application/x-sql")),
    "json": _ft("json", "application/json", TEXT_SAFE_CONTENT_TYPE, "code", "text", "text",
                ("application/json", "text/json", "text/plain")),
    # Archives
    "zip": _ft("zip", "application/zip", "application/zip", "archive", None, "zip",
               ("application/zip", "application/x-zip-compressed", "multipart/x-zip")),
    "rar": _ft("rar", "application/vnd.rar", "application/octet-stream", "archive", None, "rar",
               ("application/vnd.rar", "application/x-rar-compressed", "application/x-rar")),
    "7z": _ft("7z", "application/x-7z-compressed", "application/octet-stream", "archive", None, "7z",
              ("application/x-7z-compressed",)),
    # Audio
    "mp3": _ft("mp3", "audio/mpeg", "audio/mpeg", "audio", "audio", "mp3",
               ("audio/mpeg", "audio/mp3")),
    "wav": _ft("wav", "audio/wav", "audio/wav", "audio", "audio", "wav",
               ("audio/wav", "audio/x-wav", "audio/wave")),
    "ogg": _ft("ogg", "audio/ogg", "audio/ogg", "audio", "audio", "ogg",
               ("audio/ogg", "application/ogg")),
    # Video
    "mp4": _ft("mp4", "video/mp4", "video/mp4", "video", "video", "mp4", ("video/mp4",)),
    "webm": _ft("webm", "video/webm", "video/webm", "video", "video", "webm", ("video/webm",)),
    "mov": _ft("mov", "video/quicktime", "video/quicktime", "video", "video", "mov",
               ("video/quicktime",)),
}

ALLOWED_EXTENSIONS = tuple(FILE_TYPES.keys())
GENERIC_MIME_HINTS = frozenset({"", "application/octet-stream", "binary/octet-stream"})


def extension_of(filename: str) -> str:
    name = (filename or "").strip()
    if "." not in name:
        return ""
    return name.rsplit(".", 1)[-1].strip().lower()


def sanitize_filename(filename: str, fallback_ext: str = "bin") -> str:
    """Turn any user-provided name into a safe display/download filename."""
    raw = str(filename or "")
    # Strip any path component from either platform.
    parts = raw.replace("\\", "/").split("/")
    name = parts[-1] if parts else ""
    name = "".join(ch for ch in name if ord(ch) >= 32 and ord(ch) != 127).strip()
    name = name.lstrip(".").strip()
    if not name:
        name = f"file.{fallback_ext}"
    if "." not in name:
        name = f"{name}.{fallback_ext}"
    if len(name) > 180:
        stem, _, ext = name.rpartition(".")
        ext = ext[:12]
        stem = stem[: 180 - len(ext) - 1]
        name = f"{stem or 'file'}.{ext}"
    return name


def classify_file(filename: str) -> FileType | None:
    ext = extension_of(filename)
    if not ext or ext in FORBIDDEN_EXTENSIONS:
        return None
    return FILE_TYPES.get(ext)


def mime_hint_matches(file_type: FileType, declared_mime: str | None) -> bool:
    if not declared_mime:
        return True
    hint = str(declared_mime).split(";", 1)[0].strip().lower()
    if hint in GENERIC_MIME_HINTS:
        return True
    return hint == file_type.mime or hint in file_type.client_mimes


def verify_signature(signature: str, head: bytes) -> bool:
    """Check the first bytes of an uploaded object against its declared type."""
    if not head:
        return False
    if signature == "jpeg":
        return head.startswith(b"\xff\xd8\xff")
    if signature == "png":
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if signature == "gif":
        return head[:6] in (b"GIF87a", b"GIF89a")
    if signature == "webp":
        return len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    if signature == "pdf":
        return b"%PDF-" in head[:1024]
    if signature == "zip":
        return head[:4] in (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")
    if signature == "ole":
        return head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")
    if signature == "rar":
        return head.startswith(b"Rar!\x1a\x07\x00") or head.startswith(b"Rar!\x1a\x07\x01\x00")
    if signature == "7z":
        return head.startswith(b"7z\xbc\xaf\x27\x1c")
    if signature == "ogg":
        return head.startswith(b"OggS")
    if signature == "wav":
        return len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WAVE"
    if signature == "mp3":
        if head.startswith(b"ID3"):
            return True
        return len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0 and (head[1] & 0x06) != 0
    if signature in {"mp4", "mov"}:
        return len(head) >= 8 and head[4:8] in (b"ftyp", b"moov", b"wide", b"free", b"mdat")
    if signature == "webm":
        return head.startswith(b"\x1a\x45\xdf\xa3")
    if signature == "text":
        return b"\x00" not in head
    return False
