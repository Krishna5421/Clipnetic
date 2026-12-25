"""Clipnetic page views and safe file content endpoints."""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor

import zipstream
from django.conf import settings
from django.http import HttpResponse, StreamingHttpResponse
from django.shortcuts import render
from django.template.loader import render_to_string
from django.views.decorators.http import require_GET

from apps.core.context_processors import asset_version
from apps.storage import client as storage_client
from apps.storage.exceptions import StorageError, StorageUnavailable

from . import services
from .constants import (
    GUEST_LIMITS,
    MEMBER_LIMITS,
    expiry_options_for_member,
    format_bytes,
    limits_for_member,
)
from .filetypes import ALLOWED_EXTENSIONS, sanitize_filename
from .models import ShareItem
from .services import ServiceError

logger = logging.getLogger("clipnetic.shares")


def _html_error(message: str, status: int) -> HttpResponse:
    template = "errors/410.html" if status in (404, 410) else "errors/503.html"
    html = render_to_string(template, {"message": message, "ASSET_VERSION": asset_version()})
    return HttpResponse(html, status=status, content_type="text/html; charset=utf-8")


@require_GET
def send_page(request):
    member = bool(request.user.is_authenticated)
    limits = limits_for_member(member)
    context = {
        "is_member": member,
        "limits": limits,
        "expiry_options": expiry_options_for_member(member),
        "default_code_length": 6,
        "allowed_extensions_csv": ",".join(ALLOWED_EXTENSIONS),
        "guest_limits": GUEST_LIMITS,
        "member_limits": MEMBER_LIMITS,
        "supabase_origin": settings.SUPABASE_ORIGIN,
    }
    return render(request, "pages/send.html", context)


@require_GET
def access_page(request):
    return render(request, "pages/access.html")


def _private_page(request, template_name, token):
    response = render(request, template_name, {"token": token})
    response["Cache-Control"] = "private, no-store"
    response["Referrer-Policy"] = "no-referrer"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


@require_GET
def link_share_page(request, token):
    return _private_page(request, "pages/link_share.html", token)


@require_GET
def manage_page(request, token):
    return _private_page(request, "pages/manage.html", token)


# ---------------------------------------------------------------------------
# File open / download (redirect to short-lived signed Supabase URL)
# ---------------------------------------------------------------------------
INLINE_PREVIEW_KINDS = {"image", "pdf", "audio", "video", "text"}


@require_GET
def share_content_file(request, share_id, item_id):
    token = request.GET.get("t", "")
    mode = request.GET.get("mode", "download")
    try:
        _share, item = services.load_content_target(share_id, item_id, token)
    except ServiceError as exc:
        status_code = exc.status if exc.status in (404, 410) else 410
        return _html_error(exc.message, status_code)

    ft = item.file_type
    inline_allowed = (
        mode == "open"
        and ft is not None
        and ft.preview in INLINE_PREVIEW_KINDS
        and ft.content_type.split(";")[0] != "text/html"
    )
    download_name = None
    if not inline_allowed:
        download_name = item.original_filename or f"file.{item.extension or 'bin'}"

    try:
        url = storage_client.get_storage().create_signed_download_url(
            item.storage_path, expires_in=300, download_name=download_name
        )
    except StorageError:
        logger.warning("Could not sign download URL for item %s", item.pk)
        return _html_error(
            "File storage is temporarily unavailable. Please try again.", 503
        )

    response = HttpResponse(status=302)
    response["Location"] = url
    response["Cache-Control"] = "private, no-store"
    response["Referrer-Policy"] = "no-referrer"
    return response


# ---------------------------------------------------------------------------
# Download All (streaming ZIP built from the actual stored content)
# ---------------------------------------------------------------------------
def _unique_arcname(raw_name: str, seen: set[str]) -> str:
    name = sanitize_filename(raw_name or "file.bin", "bin")
    name = name.replace("\\", "_").replace("/", "_")
    if "." in name:
        stem, ext = name.rsplit(".", 1)
    else:
        stem, ext = name, ""
    candidate = f"{stem}.{ext}" if ext else stem
    counter = 2
    while candidate.lower() in seen:
        candidate = f"{stem} ({counter}).{ext}" if ext else f"{stem} ({counter})"
        counter += 1
    seen.add(candidate.lower())
    return candidate


def _stream_stored_object(storage, object_path: str):
    response = storage.open_object_stream(object_path)
    try:
        while True:
            chunk = response.read(64 * 1024)
            if not chunk:
                break
            yield chunk
    finally:
        response.close()


@require_GET
def share_content_zip(request, share_id):
    token = request.GET.get("t", "")
    try:
        share = services.load_share_for_zip(share_id, token)
    except ServiceError as exc:
        status_code = exc.status if exc.status in (404, 410) else 410
        return _html_error(exc.message, status_code)

    items = list(share.items.all())
    if not items:
        return _html_error("This share has no content to download.", 404)
    file_items = [item for item in items if item.is_file_like]

    storage = storage_client.get_storage()
    # Preflight every stored object before the response begins. This prevents
    # silently returning a ZIP that is missing files. The checks are
    # independent, so run them together to avoid one storage round trip per file.
    if len(file_items) > 1:
        workers = min(8, len(file_items))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(storage.head_object, item.storage_path) for item in file_items]
            try:
                for future in futures:
                    if future.result() is None:
                        return _html_error(
                            "Some files in this share are no longer available.", 502
                        )
            except StorageUnavailable:
                return _html_error(
                    "File storage is temporarily unavailable. Please try again.", 503
                )
            except StorageError:
                return _html_error("Some files in this share are no longer available.", 502)
    elif file_items:
        try:
            if storage.head_object(file_items[0].storage_path) is None:
                return _html_error("Some files in this share are no longer available.", 502)
        except StorageUnavailable:
            return _html_error(
                "File storage is temporarily unavailable. Please try again.", 503
            )
        except StorageError:
            return _html_error("Some files in this share are no longer available.", 502)

    archive = zipstream.ZipStream(compress_type=zipstream.ZIP_DEFLATED)
    seen: set[str] = set()
    text_index = 0
    code_index = 0
    for item in items:
        if item.is_file_like:
            arcname = _unique_arcname(
                item.original_filename or f"file.{item.extension or 'bin'}", seen
            )
            # Already-compressed media and archives are stored without recompression.
            compress = (
                zipstream.ZIP_STORED
                if item.kind in {"image", "audio", "video", "archive"}
                else zipstream.ZIP_DEFLATED
            )
            archive.add(
                _stream_stored_object(storage, item.storage_path),
                arcname=arcname,
                size=item.size_bytes,
                compress_type=compress,
            )
        elif item.item_type == ShareItem.ItemType.TEXT:
            text_index += 1
            arcname = _unique_arcname(f"text-{text_index}.txt", seen)
            archive.add(item.content.encode("utf-8"), arcname=arcname)
        else:
            code_index += 1
            arcname = _unique_arcname(f"code-{code_index}.txt", seen)
            archive.add(item.content.encode("utf-8"), arcname=arcname)

    response = StreamingHttpResponse(archive, content_type="application/zip")
    filename = f"clipnetic-{str(share.id)[:8]}.zip"
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


__all__ = [
    "access_page",
    "format_bytes",
    "link_share_page",
    "manage_page",
    "send_page",
    "share_content_file",
    "share_content_zip",
]
