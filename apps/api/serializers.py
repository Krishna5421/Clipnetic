"""Input validation for API endpoints.

Text/code content uses JSONField so DRF never trims or converts it; the
service layer validates the exact value.
"""
from __future__ import annotations

from rest_framework import serializers

from apps.shares.constants import DEFAULT_CODE_LENGTH


class ShareInitSerializer(serializers.Serializer):
    code_length = serializers.IntegerField(required=False, default=DEFAULT_CODE_LENGTH)
    expiry_seconds = serializers.IntegerField()


class ShareUpdateSerializer(serializers.Serializer):
    code_length = serializers.IntegerField(required=False)
    expiry_seconds = serializers.IntegerField(required=False)


class TextItemSerializer(serializers.Serializer):
    item_type = serializers.CharField(max_length=10)
    content = serializers.JSONField()


class UploadAuthorizeSerializer(serializers.Serializer):
    filename = serializers.CharField(max_length=255, trim_whitespace=False)
    size = serializers.IntegerField()
    content_type = serializers.CharField(
        max_length=120, required=False, allow_blank=True, default="", trim_whitespace=False
    )


class FinalizeSerializer(serializers.Serializer):
    include_link = serializers.BooleanField(required=False, default=True)


class RetrieveSerializer(serializers.Serializer):
    code = serializers.JSONField()
