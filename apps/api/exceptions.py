"""Consistent JSON error responses that never expose internal details."""
from __future__ import annotations

import logging

from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

from apps.shares.services import ServiceError

logger = logging.getLogger("clipnetic.api")


def api_exception_handler(exc, context):
    if isinstance(exc, ServiceError):
        return Response({"error": exc.to_dict()}, status=exc.status)

    response = drf_exception_handler(exc, context)
    if response is not None:
        status_code = response.status_code
        detail = response.data
        message = None
        if isinstance(detail, dict) and isinstance(detail.get("detail"), str):
            message = detail["detail"]
        if status_code == 404:
            code, message = "not_found", "The requested resource was not found."
        elif status_code == 405:
            code, message = "method_not_allowed", "This method is not allowed."
        elif status_code == 403:
            code, message = "forbidden", "You do not have permission to do that."
        elif status_code == 429:
            code, message = "rate_limited", "Too many requests. Please wait and try again."
        elif 400 <= status_code < 500:
            code = "invalid_request"
            message = message or "The request could not be processed."
        else:
            code, message = "server_error", "Something went wrong on our side. Please try again."
        response.data = {"error": {"code": code, "message": message}}
        return response

    logger.exception("Unhandled API error", exc_info=exc)
    return Response(
        {
            "error": {
                "code": "server_error",
                "message": "Something went wrong on our side. Please try again.",
            }
        },
        status=500,
    )
