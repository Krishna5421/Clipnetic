"""Code generation, digesting, limits and model helpers."""
from __future__ import annotations

from datetime import timedelta
from unittest import mock

from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from apps.shares import codes
from apps.shares.constants import (
    GUEST_LIMITS,
    MEMBER_LIMITS,
    allowed_expiry_seconds,
    expiry_label,
    expiry_options_for_member,
    format_bytes,
    limits_for_member,
)
from apps.shares.models import Share


class AccessCodeGenerationTests(SimpleTestCase):
    def test_four_digit_codes_keep_leading_zeros(self):
        with mock.patch("apps.shares.codes.secrets.randbelow", return_value=42):
            self.assertEqual(codes.generate_numeric_code(4), "0042")

    def test_six_digit_codes_keep_leading_zeros(self):
        with mock.patch("apps.shares.codes.secrets.randbelow", return_value=7):
            self.assertEqual(codes.generate_numeric_code(6), "000007")

    def test_codes_are_numeric_and_correct_length(self):
        for length in (4, 6):
            for _ in range(50):
                code = codes.generate_numeric_code(length)
                self.assertEqual(len(code), length)
                self.assertTrue(code.isdigit())

    def test_unsupported_length_rejected(self):
        with self.assertRaises(ValueError):
            codes.generate_numeric_code(5)

    def test_digest_is_keyed_and_not_the_raw_code(self):
        digest = codes.digest_access_code("0042", 4)
        self.assertEqual(len(digest), 64)
        self.assertNotIn("0042", digest)
        self.assertEqual(digest, codes.digest_access_code("0042", 4))
        self.assertNotEqual(digest, codes.digest_access_code("0042", 6))

    def test_tokens_are_high_entropy_and_domain_separated(self):
        token = codes.generate_token()
        self.assertGreaterEqual(len(token), 40)
        self.assertNotEqual(codes.digest_token(token, "link"), codes.digest_token(token, "management"))
        self.assertNotIn(token, codes.digest_token(token, "link"))

    def test_ip_bucket_does_not_reveal_the_address(self):
        bucket = codes.ip_bucket("203.0.113.9")
        self.assertNotIn("203.0.113.9", bucket)
        self.assertEqual(bucket, codes.ip_bucket("203.0.113.9"))
        self.assertNotEqual(bucket, codes.ip_bucket("203.0.113.10"))


class LimitsAndExpiryTests(SimpleTestCase):
    def test_guest_and_member_limits_match_the_spec(self):
        MB = 1024 * 1024
        self.assertEqual(GUEST_LIMITS["max_total_bytes"], 10 * MB)
        self.assertEqual(GUEST_LIMITS["max_file_bytes"], 10 * MB)
        self.assertEqual(GUEST_LIMITS["max_files"], 5)
        self.assertEqual(GUEST_LIMITS["max_text_bytes"], 1 * MB)
        self.assertEqual(GUEST_LIMITS["max_code_bytes"], 1 * MB)
        self.assertEqual(GUEST_LIMITS["default_expiry"], 3600)
        self.assertEqual(GUEST_LIMITS["max_expiry"], 24 * 3600)

        self.assertEqual(MEMBER_LIMITS["max_total_bytes"], 50 * MB)
        self.assertEqual(MEMBER_LIMITS["max_file_bytes"], 25 * MB)
        self.assertEqual(MEMBER_LIMITS["max_files"], 10)
        self.assertEqual(MEMBER_LIMITS["max_text_bytes"], 1 * MB)
        self.assertEqual(MEMBER_LIMITS["max_code_bytes"], 1 * MB)
        self.assertEqual(MEMBER_LIMITS["default_expiry"], 3600)
        self.assertEqual(MEMBER_LIMITS["max_expiry"], 48 * 3600)

    def test_guest_expiry_options_exclude_48_hours(self):
        guest = [option["seconds"] for option in expiry_options_for_member(False)]
        self.assertEqual(guest, [300, 900, 1800, 3600, 6 * 3600, 12 * 3600, 24 * 3600])
        member = [option["seconds"] for option in expiry_options_for_member(True)]
        self.assertEqual(member, guest + [48 * 3600])
        self.assertNotIn(48 * 3600, allowed_expiry_seconds(False))
        self.assertIn(48 * 3600, allowed_expiry_seconds(True))

    def test_default_expiry_is_one_hour_for_both_plans(self):
        self.assertEqual(GUEST_LIMITS["default_expiry"], 3600)
        self.assertEqual(MEMBER_LIMITS["default_expiry"], 3600)
        self.assertEqual(expiry_label(3600), "1 Hour")
        self.assertEqual(limits_for_member(False), GUEST_LIMITS)
        self.assertEqual(limits_for_member(True), MEMBER_LIMITS)

    def test_format_bytes(self):
        self.assertEqual(format_bytes(0), "0 B")
        self.assertEqual(format_bytes(512), "512 B")
        self.assertEqual(format_bytes(1024), "1.0 KB")
        self.assertEqual(format_bytes(10 * 1024 * 1024), "10.0 MB")
        self.assertEqual(format_bytes(50 * 1024 * 1024), "50.0 MB")


class ShareModelTests(TestCase):
    def _share(self, **kwargs):
        defaults = {"code_length": 6, "expiry_seconds": 3600}
        defaults.update(kwargs)
        return Share.objects.create(**defaults)

    def test_new_share_is_a_pending_draft(self):
        share = self._share()
        self.assertEqual(share.status, Share.Status.PENDING)
        self.assertFalse(share.is_accessible())
        self.assertFalse(share.is_expired())

    def test_active_share_accessible_only_until_expiry(self):
        now = timezone.now()
        share = self._share(
            status=Share.Status.ACTIVE,
            is_complete=True,
            activated_at=now,
            expires_at=now + timedelta(minutes=5),
        )
        self.assertTrue(share.is_accessible(now))
        self.assertFalse(share.is_expired(now))
        later = now + timedelta(minutes=6)
        self.assertFalse(share.is_accessible(later))
        self.assertTrue(share.is_expired(later))

    def test_draft_goes_stale_after_ttl(self):
        share = self._share()
        now = timezone.now()
        self.assertFalse(share.is_draft_stale(now))
        self.assertTrue(share.is_draft_stale(now + timedelta(hours=2)))

    def test_incomplete_active_share_is_not_accessible(self):
        now = timezone.now()
        share = self._share(
            status=Share.Status.ACTIVE,
            is_complete=False,
            expires_at=now + timedelta(minutes=5),
        )
        self.assertFalse(share.is_accessible(now))
