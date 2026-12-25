"""Clipnetic JSON API."""
from __future__ import annotations

import hmac
import logging

from django.conf import settings
from django.contrib.auth import logout as django_logout
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.shares import services
from apps.shares.cleanup import cleanup_expired
from apps.shares.constants import (
    GUEST_LIMITS,
    MEMBER_LIMITS,
    expiry_label,
    format_bytes,
)
from apps.shares.services import ServiceError
from apps.storage.exceptions import StorageError

from .authentication import CsrfSessionAuthentication
from .serializers import (
    FinalizeSerializer,
    RetrieveSerializer,
    ShareInitSerializer,
    ShareUpdateSerializer,
    TextItemSerializer,
    UploadAuthorizeSerializer,
)

logger = logging.getLogger("clipnetic.api")


def _authenticated_user(request):
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        return user
    return None


def require_user(request):
    user = _authenticated_user(request)
    if user is None:
        raise ServiceError("unauthorized", "Sign in with Google to continue.", 401)
    return user


def _draft_token(request) -> str | None:
    token = request.headers.get("X-Share-Token", "")
    token = token.strip() if isinstance(token, str) else ""
    return token or None


class BaseAPIView(APIView):
    authentication_classes = [CsrfSessionAuthentication]
    permission_classes = [AllowAny]

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        if not request.path.startswith("/api/cron/"):
            response["Cache-Control"] = "private, no-store"
        return response


# ---------------------------------------------------------------------------
# Share drafts and items
# ---------------------------------------------------------------------------
class ShareInitView(BaseAPIView):
    def post(self, request):
        serializer = ShareInitSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        share, draft_token = services.create_draft_share(
            user=_authenticated_user(request),
            code_length=serializer.validated_data["code_length"],
            expiry_seconds=serializer.validated_data["expiry_seconds"],
        )
        limits = share.limits
        return Response(
            {
                "share_id": str(share.id),
                "draft_token": draft_token,
                "limits": {
                    "max_total_bytes": limits["max_total_bytes"],
                    "max_total_label": format_bytes(limits["max_total_bytes"]),
                    "max_file_bytes": limits["max_file_bytes"],
                    "max_file_label": format_bytes(limits["max_file_bytes"]),
                    "max_files": limits["max_files"],
                    "max_text_bytes": limits["max_text_bytes"],
                    "max_code_bytes": limits["max_code_bytes"],
                },
            },
            status=status.HTTP_201_CREATED,
        )


class ShareDetailView(BaseAPIView):
    def patch(self, request, share_id):
        serializer = ShareUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        share = services.update_draft_share(
            share_id,
            draft_token=_draft_token(request),
            user=_authenticated_user(request),
            code_length=serializer.validated_data.get("code_length"),
            expiry_seconds=serializer.validated_data.get("expiry_seconds"),
        )
        return Response(
            {
                "share_id": str(share.id),
                "code_length": share.code_length,
                "expiry_seconds": share.expiry_seconds,
            }
        )

    def delete(self, request, share_id):
        result = services.abandon_draft_share(
            share_id,
            draft_token=_draft_token(request),
            user=_authenticated_user(request),
        )
        return Response(result)


class ShareTextItemView(BaseAPIView):
    def post(self, request, share_id):
        serializer = TextItemSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        item = services.add_text_item(
            share_id,
            draft_token=_draft_token(request),
            user=_authenticated_user(request),
            item_type=serializer.validated_data["item_type"],
            content=serializer.validated_data["content"],
        )
        return Response(
            {
                "item": {
                    "id": str(item.id),
                    "type": item.item_type,
                    "kind": item.kind,
                    "size_bytes": item.size_bytes,
                }
            },
            status=status.HTTP_201_CREATED,
        )


class ShareItemDetailView(BaseAPIView):
    def delete(self, request, share_id, item_id):
        result = services.remove_item(
            share_id,
            draft_token=_draft_token(request),
            user=_authenticated_user(request),
            item_id=item_id,
        )
        return Response(result)


# ---------------------------------------------------------------------------
# Uploads
# ---------------------------------------------------------------------------
class UploadAuthorizeView(BaseAPIView):
    def post(self, request):
        serializer = UploadAuthorizeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        share_id = request.data.get("share_id")
        if not isinstance(share_id, str) or not share_id:
            raise ServiceError("invalid_request", "The share reference is missing.", 400)
        result = services.authorize_upload(
            share_id,
            draft_token=_draft_token(request),
            user=_authenticated_user(request),
            filename=data["filename"],
            size=data["size"],
            declared_mime=data.get("content_type", ""),
        )
        session = result["session"]
        ft = result["file_type"]
        return Response(
            {
                "upload_id": str(session.id),
                "upload_url": result["upload_url"],
                "content_type": result["upload_content_type"],
                "filename": session.original_filename,
                "kind": ft.kind,
                "expires_at": session.expires_at.isoformat(),
            },
            status=status.HTTP_201_CREATED,
        )


class UploadCompleteView(BaseAPIView):
    def post(self, request, upload_id):
        session = services.complete_upload(
            upload_id,
            draft_token=_draft_token(request),
            user=_authenticated_user(request),
        )
        item = session.item
        return Response(
            {
                "upload_id": str(session.id),
                "item": {
                    "id": str(item.id) if item else None,
                    "type": item.item_type if item else None,
                    "kind": item.kind if item else None,
                    "name": item.original_filename if item else "",
                    "size_bytes": item.size_bytes if item else session.verified_size,
                    "mime_type": item.mime_type if item else "",
                },
            }
        )


class UploadAbortView(BaseAPIView):
    def delete(self, request, upload_id):
        result = services.abort_upload(
            upload_id,
            draft_token=_draft_token(request),
            user=_authenticated_user(request),
        )
        return Response(result)


class ShareFinalizeView(BaseAPIView):
    def post(self, request, share_id):
        serializer = FinalizeSerializer(data=request.data if request.data else {})
        serializer.is_valid(raise_exception=True)
        result = services.finalize_share(
            share_id,
            draft_token=_draft_token(request),
            user=_authenticated_user(request),
            include_link=serializer.validated_data.get("include_link", True),
            request=request,
        )
        return Response(result)


# ---------------------------------------------------------------------------
# Retrieval
# ---------------------------------------------------------------------------
class RetrieveView(BaseAPIView):
    def post(self, request):
        serializer = RetrieveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            payload = services.retrieve_by_code(
                serializer.validated_data["code"], ip=services.client_ip(request)
            )
        except ServiceError as exc:
            response = Response({"error": exc.to_dict()}, status=exc.status)
            if exc.status == 429 and exc.extra.get("retry_after"):
                response["Retry-After"] = str(exc.extra["retry_after"])
            return response
        return Response(payload)


class LinkRetrieveView(BaseAPIView):
    def get(self, request, token):
        payload = services.retrieve_by_link(token)
        return Response(payload)


# ---------------------------------------------------------------------------
# Sender management
# ---------------------------------------------------------------------------
class ManagementInfoView(BaseAPIView):
    def get(self, request, token):
        return Response(services.get_management_info(token))

    def delete(self, request, token):
        return Response(services.delete_share_by_token(token))


class ManagementRevokeView(BaseAPIView):
    def post(self, request, token):
        return Response(services.revoke_share_by_token(token))


# ---------------------------------------------------------------------------
# Signed-in account
# ---------------------------------------------------------------------------
class AccountView(BaseAPIView):
    def get(self, request):
        user = require_user(request)
        full_name = user.get_full_name() or user.first_name or ""
        return Response(
            {
                "user": {
                    "name": full_name,
                    "email": user.email,
                },
                "shares": services.list_owned_shares(user),
                "limits": {
                    "max_total_label": format_bytes(MEMBER_LIMITS["max_total_bytes"]),
                    "max_file_label": format_bytes(MEMBER_LIMITS["max_file_bytes"]),
                    "max_files": MEMBER_LIMITS["max_files"],
                    "max_expiry_label": expiry_label(MEMBER_LIMITS["max_expiry"]),
                },
            }
        )

    def delete(self, request):
        user = require_user(request)
        result = services.delete_account(user)
        django_logout(request._request)
        return Response({"deleted": True, "user_id": result["user_id"]})


class AccountShareRevokeView(BaseAPIView):
    def delete(self, request, share_id):
        user = require_user(request)
        return Response(services.revoke_owned_share(user, share_id))


# ---------------------------------------------------------------------------
# Cron cleanup (protected by CRON_SECRET)
# ---------------------------------------------------------------------------
class CronCleanupView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        secret = getattr(settings, "CRON_SECRET", "") or ""
        if not secret:
            return Response(
                {"error": {"code": "not_configured", "message": "Cleanup is not configured."}},
                status=503,
            )
        header = request.headers.get("Authorization", "")
        expected = f"Bearer {secret}"
        if not hmac.compare_digest(header.encode("utf-8"), expected.encode("utf-8")):
            return Response(
                {"error": {"code": "unauthorized", "message": "Unauthorized."}},
                status=401,
            )
        try:
            summary = cleanup_expired()
        except Exception:  # noqa: BLE001 - cron must answer with a safe error
            logger.exception("Cleanup job failed")
            return Response(
                {"error": {"code": "cleanup_failed", "message": "Cleanup failed."}},
                status=500,
            )
        return Response({"status": "ok", "result": summary})


__all__ = [
    "AccountShareRevokeView",
    "AccountView",
    "CronCleanupView",
    "GUEST_LIMITS",
    "LinkRetrieveView",
    "ManagementInfoView",
    "ManagementRevokeView",
    "RetrieveView",
    "ShareDetailView",
    "ShareFinalizeView",
    "ShareInitView",
    "ShareItemDetailView",
    "ShareTextItemView",
    "StorageError",
    "UploadAbortView",
    "UploadAuthorizeView",
    "UploadCompleteView",
    "require_user",
]
