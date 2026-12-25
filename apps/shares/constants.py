"""Single source of truth for Clipnetic limits, expiry options and formats."""
from __future__ import annotations

KB = 1024
MB = 1024 * 1024

GUEST_LIMITS = {
    "max_total_bytes": 10 * MB,
    "max_file_bytes": 10 * MB,
    "max_files": 5,
    "max_text_bytes": 1 * MB,
    "max_code_bytes": 1 * MB,
    "default_expiry": 60 * 60,
    "max_expiry": 24 * 60 * 60,
    "label": "Guest",
}

MEMBER_LIMITS = {
    "max_total_bytes": 50 * MB,
    "max_file_bytes": 25 * MB,
    "max_files": 10,
    "max_text_bytes": 1 * MB,
    "max_code_bytes": 1 * MB,
    "default_expiry": 60 * 60,
    "max_expiry": 48 * 60 * 60,
    "label": "Signed in",
}

# (seconds, label, members_only)
EXPIRY_OPTIONS = [
    (5 * 60, "5 Minutes", False),
    (15 * 60, "15 Minutes", False),
    (30 * 60, "30 Minutes", False),
    (60 * 60, "1 Hour", False),
    (6 * 60 * 60, "6 Hours", False),
    (12 * 60 * 60, "12 Hours", False),
    (24 * 60 * 60, "24 Hours", False),
    (48 * 60 * 60, "48 Hours", True),
]

CODE_LENGTHS = (4, 6)
DEFAULT_CODE_LENGTH = 6

# 4-digit code space: 0000-9999
CODE_SPACE_SIZE = {4: 10_000, 6: 1_000_000}


def is_member(user) -> bool:
    return bool(user is not None and getattr(user, "is_authenticated", False))


def limits_for_member(member: bool) -> dict:
    return MEMBER_LIMITS if member else GUEST_LIMITS


def expiry_options_for_member(member: bool) -> list[dict]:
    options = []
    for seconds, label, members_only in EXPIRY_OPTIONS:
        if members_only and not member:
            continue
        options.append({"seconds": seconds, "label": label})
    return options


def allowed_expiry_seconds(member: bool) -> set[int]:
    return {item["seconds"] for item in expiry_options_for_member(member)}


def expiry_label(seconds: int) -> str:
    for option_seconds, label, _members_only in EXPIRY_OPTIONS:
        if option_seconds == seconds:
            return label
    return f"{seconds} seconds"


def format_bytes(value) -> str:
    try:
        amount = float(value or 0)
    except (TypeError, ValueError):
        amount = 0.0
    if amount < KB:
        return f"{int(amount)} B"
    if amount < MB:
        return f"{amount / KB:.0f} KB" if amount >= 10 * KB else f"{amount / KB:.1f} KB"
    return f"{amount / MB:.2f} MB" if amount < 10 * MB else f"{amount / MB:.1f} MB"


SUPPORTED_FORMAT_GROUPS = [
    {
        "name": "Images",
        "extensions": ["JPG", "JPEG", "PNG", "WEBP", "GIF"],
        "note": "Open in the browser image viewer.",
        "tone": "image",
    },
    {
        "name": "Documents",
        "extensions": ["PDF", "DOC", "DOCX", "XLS", "XLSX", "PPT", "PPTX"],
        "note": "PDF opens in the browser. Office files download safely.",
        "tone": "doc",
    },
    {
        "name": "Text",
        "extensions": ["TXT", "CSV", "MD"],
        "note": "Read in a plain text viewer.",
        "tone": "text",
    },
    {
        "name": "Code",
        "extensions": ["PY", "JS", "HTML", "CSS", "JAVA", "C", "CPP", "PHP", "SQL", "JSON"],
        "note": "Shown as plain text. Never executed.",
        "tone": "code",
    },
    {
        "name": "Archives",
        "extensions": ["ZIP", "RAR", "7Z"],
        "note": "Download to your device.",
        "tone": "archive",
    },
    {
        "name": "Audio",
        "extensions": ["MP3", "WAV", "OGG"],
        "note": "Play with the browser audio player.",
        "tone": "audio",
    },
    {
        "name": "Video",
        "extensions": ["MP4", "WEBM", "MOV"],
        "note": "Play with the browser video player.",
        "tone": "video",
    },
]
