"""Regression tests for production failures.

1. Upload completion used SELECT ... FOR UPDATE together with an outer join to
   the nullable UploadSession.item relation. PostgreSQL rejects that query, so
   every file upload failed with NotSupportedError in production.

2. Google sign-in failed because PyJWT and cryptography were missing from the
   production dependency file. django-allauth 65 declares them only in its
   "socialaccount" extra.
"""
from __future__ import annotations

import contextlib
import json
import re
import time
import uuid
from datetime import datetime, timedelta, timezone as dt_timezone
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, quote, urlparse

import jwt as pyjwt
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase

from allauth.socialaccount.internal import jwtkit
from allauth.socialaccount.models import SocialAccount
from allauth.socialaccount.providers.google import views as google_views
from allauth.socialaccount.providers.oauth2.client import OAuth2Error
from apps.shares import services
from apps.shares.models import Share, ShareItem, UploadSession

from .base import PNG_BYTES, ClipneticTestCase

User = get_user_model()


# ---------------------------------------------------------------------------
# Upload completion (PostgreSQL locking regression)
# ---------------------------------------------------------------------------
class UploadCompletionTests(ClipneticTestCase):
    def _authorize_and_store(self, *, client=None, filename="photo.png", data=PNG_BYTES, content_type="image/png"):
        client = client or self.client
        draft = self.start_share(client=client)
        auth = self.authorize_upload(
            draft["share_id"], draft["draft_token"], filename, data, content_type, client=client
        )
        self.assertEqual(auth.status_code, 201, auth.content)
        body = auth.json()
        self.storage.simulate_upload(body["upload_url"], data, body["content_type"])
        return draft, body

    def _complete(self, upload_id, token, client=None):
        client = client or self.client
        return client.post(f"/api/uploads/{upload_id}/complete/", HTTP_X_SHARE_TOKEN=token)

    def test_guest_image_upload_completion_creates_one_item(self):
        draft, body = self._authorize_and_store()
        res = self._complete(body["upload_id"], draft["draft_token"])
        self.assertEqual(res.status_code, 200, res.content)
        payload = res.json()
        self.assertEqual(payload["item"]["type"], "image")
        self.assertEqual(payload["item"]["name"], "photo.png")
        self.assertEqual(payload["item"]["size_bytes"], len(PNG_BYTES))

        session = UploadSession.objects.get(pk=body["upload_id"])
        self.assertEqual(session.status, UploadSession.Status.COMPLETED)
        self.assertEqual(session.verification_status, UploadSession.VerificationStatus.VERIFIED)
        self.assertEqual(session.verified_size, len(PNG_BYTES))
        self.assertIsNotNone(session.item_id)
        self.assertEqual(session.item.storage_path, session.object_path)

        share = Share.objects.get(pk=draft["share_id"])
        self.assertEqual(share.file_count, 1)
        self.assertEqual(share.item_count, 1)
        self.assertEqual(share.total_size, len(PNG_BYTES))

    def test_completion_locks_only_upload_session_without_outer_join(self):
        draft, body = self._authorize_and_store()
        features = connection.features
        old = (features.has_select_for_update, features.supports_select_for_update_with_limit)
        lock_queries: list[str] = []

        def capture_lock_sql(execute, sql, params, many, context):
            # Make SQLite compile the lock SQL, record it, then remove the
            # PostgreSQL-only clause so SQLite can run the query. PostgreSQL
            # rejects FOR UPDATE together with an OUTER JOIN.
            if "FOR UPDATE" in sql.upper():
                lock_queries.append(sql)
                sql = re.sub(
                    r"\s+FOR\s+UPDATE(?:\s+OF\s+\S+)?", "", sql, flags=re.IGNORECASE
                )
            return execute(sql, params, many, context)

        try:
            features.has_select_for_update = True
            features.supports_select_for_update_with_limit = True
            with connection.execute_wrapper(capture_lock_sql):
                res = self._complete(body["upload_id"], draft["draft_token"])
            self.assertEqual(res.status_code, 200, res.content)
        finally:
            features.has_select_for_update, features.supports_select_for_update_with_limit = old

        session_locks = [sql for sql in lock_queries if '"shares_uploadsession"' in sql]
        self.assertTrue(session_locks, lock_queries)
        for sql in lock_queries:
            self.assertNotIn("OUTER JOIN", sql.upper(), sql)
        for sql in session_locks:
            self.assertNotIn("shares_shareitem", sql, sql)

    def test_double_completion_returns_the_same_item(self):
        draft, body = self._authorize_and_store()
        first = self._complete(body["upload_id"], draft["draft_token"])
        second = self._complete(body["upload_id"], draft["draft_token"])
        self.assertEqual(first.status_code, 200, first.content)
        self.assertEqual(second.status_code, 200, second.content)
        self.assertEqual(first.json()["item"]["id"], second.json()["item"]["id"])
        self.assertEqual(ShareItem.objects.filter(share_id=draft["share_id"]).count(), 1)
        self.assertEqual(UploadSession.objects.filter(share_id=draft["share_id"]).count(), 1)
        share = Share.objects.get(pk=draft["share_id"])
        self.assertEqual(share.item_count, 1)

    def test_invalid_upload_id_returns_not_found(self):
        draft = self.start_share()
        res = self._complete(uuid.uuid4(), draft["draft_token"])
        self.assertEqual(res.status_code, 404)
        self.assertEqual(res.json()["error"]["code"], "not_found")

    def test_invalid_draft_token_forbidden(self):
        _draft, body = self._authorize_and_store()
        res = self._complete(body["upload_id"], "x" * 43)
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.json()["error"]["code"], "forbidden")
        session = UploadSession.objects.get(pk=body["upload_id"])
        self.assertEqual(session.status, UploadSession.Status.AUTHORIZED)

    def test_expired_upload_session_rejected_and_object_removed(self):
        draft, body = self._authorize_and_store()
        session = UploadSession.objects.get(pk=body["upload_id"])
        UploadSession.objects.filter(pk=session.pk).update(
            expires_at=session.expires_at - timedelta(hours=2)
        )
        res = self._complete(body["upload_id"], draft["draft_token"])
        self.assertEqual(res.status_code, 410)
        self.assertEqual(res.json()["error"]["code"], "upload_expired")
        session.refresh_from_db()
        self.assertEqual(session.status, UploadSession.Status.EXPIRED)
        self.assertNotIn(session.object_path, self.storage.objects)

    def test_authenticated_upload_completion_without_draft_token(self):
        user = User.objects.create_user(username="uploader", email="u@example.com", password="x")
        client = self.client_class()
        client.force_login(user)
        draft, body = self._authorize_and_store(client=client)
        res = client.post(f"/api/uploads/{body['upload_id']}/complete/")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(Share.objects.get(pk=draft["share_id"]).user_id, user.id)
        session = UploadSession.objects.get(pk=body["upload_id"])
        self.assertEqual(session.status, UploadSession.Status.COMPLETED)

    def test_other_user_cannot_complete_member_upload(self):
        owner = User.objects.create_user(username="owner", email="o@example.com", password="x")
        other = User.objects.create_user(username="other", email="x@example.com", password="x")
        owner_client = self.client_class()
        owner_client.force_login(owner)
        draft, body = self._authorize_and_store(client=owner_client)
        other_client = self.client_class()
        other_client.force_login(other)
        res = other_client.post(f"/api/uploads/{body['upload_id']}/complete/")
        self.assertEqual(res.status_code, 403)
        self.assertEqual(UploadSession.objects.get(pk=body["upload_id"]).status, UploadSession.Status.AUTHORIZED)

    def test_abort_upload_still_works_and_cleans_object(self):
        draft, body = self._authorize_and_store()
        session = UploadSession.objects.get(pk=body["upload_id"])
        res = self.client.delete(
            f"/api/uploads/{body['upload_id']}/", HTTP_X_SHARE_TOKEN=draft["draft_token"]
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json(), {"aborted": True})
        session.refresh_from_db()
        self.assertEqual(session.status, UploadSession.Status.ABORTED)
        self.assertNotIn(session.object_path, self.storage.objects)
        # The upload cannot be completed after it was aborted.
        after = self._complete(body["upload_id"], draft["draft_token"])
        self.assertEqual(after.status_code, 409)


# ---------------------------------------------------------------------------
# Google sign-in dependency and ID-token verification
# ---------------------------------------------------------------------------
def _make_rsa_key_and_cert():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "clipnetic-test")])
    now = datetime.now(dt_timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(hours=1))
        .sign(key, hashes.SHA256())
    )
    cert_pem = cert.public_bytes(serialization.Encoding.PEM).decode("ascii")
    private_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    return private_pem, cert_pem


class _FakeResponse:
    def __init__(self, payload, status_code=200):
        self.status_code = status_code
        self.headers = {"content-type": "application/json"}
        self.text = json.dumps(payload)
        self.content = self.text.encode("utf-8")
        self._payload = payload

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests

            raise requests.HTTPError(f"HTTP {self.status_code}")


class GoogleIDTokenVerificationTests(TestCase):
    KID = "clipnetic-test-key"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.private_key, cls.cert_pem = _make_rsa_key_and_cert()

    def _claims(self, **overrides):
        now = int(time.time())
        claims = {
            "iss": google_views.ID_TOKEN_ISSUER,
            "aud": settings.GOOGLE_CLIENT_ID,
            "sub": "google-sub-1",
            "email": "person@example.com",
            "email_verified": True,
            "given_name": "Person",
            "family_name": "Example",
            "iat": now,
            "exp": now + 3600,
            "jti": str(uuid.uuid4()),
        }
        claims.update(overrides)
        return claims

    def _sign(self, claims, *, key=None, kid=None):
        return pyjwt.encode(
            claims,
            key if key is not None else self.private_key,
            algorithm="RS256",
            headers={"kid": kid if kid is not None else self.KID},
        )

    def _verify(self, credential, *, certs=None):
        certs = certs if certs is not None else {self.KID: self.cert_pem}

        def fake_request(session_self, method, url, **kwargs):
            return _FakeResponse(certs)

        with patch("requests.sessions.Session.request", autospec=True, side_effect=fake_request):
            return jwtkit.verify_and_decode(
                credential=credential,
                keys_url=google_views.CERTS_URL,
                issuer=google_views.ID_TOKEN_ISSUER,
                audience=settings.GOOGLE_CLIENT_ID,
                lookup_kid=jwtkit.lookup_kid_pem_x509_certificate,
                verify_signature=True,
            )

    def test_pyjwt_and_cryptography_are_installed(self):
        self.assertTrue(hasattr(pyjwt, "PyJWTError"))
        self.assertTrue(hasattr(pyjwt, "decode"))
        self.assertTrue(hasattr(pyjwt, "algorithms"))
        self.assertTrue(hasattr(pyjwt, "__version__"))
        from cryptography.hazmat.primitives.asymmetric import rsa as crypto_rsa

        self.assertIsNotNone(crypto_rsa)

    def test_valid_google_id_token_verifies_signature_and_claims(self):
        claims = self._claims()
        data = self._verify(self._sign(claims))
        self.assertEqual(data["sub"], claims["sub"])
        self.assertEqual(data["email"], claims["email"])
        self.assertEqual(data["aud"], settings.GOOGLE_CLIENT_ID)

    def test_token_signed_with_wrong_key_is_rejected(self):
        other_key, _ = _make_rsa_key_and_cert()
        with self.assertRaises(OAuth2Error):
            self._verify(self._sign(self._claims(), key=other_key))

    def test_tampered_token_is_rejected(self):
        token = self._sign(self._claims())
        header, payload, signature = token.split(".")
        tampered = f"{header}.{payload[:-2]}AA.{signature}"
        with self.assertRaises(OAuth2Error):
            self._verify(tampered)

    def test_wrong_audience_is_rejected(self):
        with self.assertRaises(OAuth2Error):
            self._verify(self._sign(self._claims(aud="someone-else")))

    def test_wrong_issuer_is_rejected(self):
        with self.assertRaises(OAuth2Error):
            self._verify(self._sign(self._claims(iss="https://evil.example.com")))

    def test_expired_token_is_rejected(self):
        now = int(time.time())
        with self.assertRaises(OAuth2Error):
            self._verify(self._sign(self._claims(iat=now - 7200, exp=now - 3600)))

    def test_unknown_key_id_is_rejected(self):
        with self.assertRaises(OAuth2Error):
            self._verify(self._sign(self._claims(), kid="another-key"))


class GoogleOAuthFlowTests(TestCase):
    KID = GoogleIDTokenVerificationTests.KID

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.private_key, cls.cert_pem = _make_rsa_key_and_cert()

    def _sign(self, claims):
        return pyjwt.encode(
            claims, self.private_key, algorithm="RS256", headers={"kid": self.KID}
        )

    def _claims(self, *, sub, email, **overrides):
        now = int(time.time())
        claims = {
            "iss": google_views.ID_TOKEN_ISSUER,
            "aud": settings.GOOGLE_CLIENT_ID,
            "sub": sub,
            "email": email,
            "email_verified": True,
            "given_name": "Google",
            "family_name": "Person",
            "name": "Google Person",
            "iat": now,
            "exp": now + 3600,
        }
        claims.update(overrides)
        return claims

    @contextlib.contextmanager
    def _mock_google(self, *, id_token=None, token_status=200, token_payload=None):
        def fake_request(session_self, method, url, **kwargs):
            if url == google_views.CERTS_URL:
                return _FakeResponse({self.KID: self.cert_pem})
            if url == google_views.ACCESS_TOKEN_URL:
                if token_payload is None:
                    payload = {
                        "access_token": "fake-access-token",
                        "id_token": id_token,
                        "expires_in": 3600,
                        "token_type": "Bearer",
                    }
                else:
                    payload = token_payload
                return _FakeResponse(payload, status_code=token_status)
            raise AssertionError(f"Unexpected outbound request: {method} {url}")

        with patch("requests.sessions.Session.request", autospec=True, side_effect=fake_request):
            yield

    def _start_google_login(self, *, next_url=None, client=None):
        client = client or self.client
        url = "/accounts/google/login/?process=login"
        if next_url:
            url += "&next=" + quote(next_url)
        res = client.post(url)
        self.assertEqual(res.status_code, 302, res.content)
        location = res["Location"]
        self.assertTrue(location.startswith(google_views.AUTHORIZE_URL), location)
        params = parse_qs(urlparse(location).query)
        self.assertEqual(params["client_id"][0], settings.GOOGLE_CLIENT_ID)
        self.assertEqual(params["redirect_uri"][0], "http://testserver/accounts/google/login/callback/")
        self.assertIn("code_challenge", params)
        self.assertIn("code_challenge_method", params)
        self.assertIn("state", params)
        return params["state"][0]

    def _callback(self, state, *, code="google-auth-code"):
        return self.client.get(
            "/accounts/google/login/callback/", {"code": code, "state": state}
        )

    def test_new_google_user_sign_in_creates_user_session_and_redirects(self):
        self.assertFalse(User.objects.exists())
        state = self._start_google_login()
        token = self._sign(self._claims(sub="google-new-1", email="new.person@example.com"))
        with self._mock_google(id_token=token):
            res = self._callback(state)
        self.assertEqual(res.status_code, 302, res.content[:400])
        self.assertEqual(res["Location"], settings.LOGIN_REDIRECT_URL)

        user = User.objects.get(email="new.person@example.com")
        self.assertTrue(user.is_active)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        account = SocialAccount.objects.get(provider="google", uid="google-new-1")
        self.assertEqual(account.user_id, user.id)
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.id)

        page = self.client.get("/account/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("new.person@example.com", page.content.decode("utf-8"))

    def test_existing_google_user_sign_in_reuses_account(self):
        state = self._start_google_login()
        token = self._sign(self._claims(sub="google-existing-1", email="existing@example.com"))
        with self._mock_google(id_token=token):
            first = self._callback(state, code="code-1")
        self.assertEqual(first.status_code, 302)
        self.assertEqual(User.objects.count(), 1)
        social_account_id = SocialAccount.objects.get(provider="google", uid="google-existing-1").pk

        self.client.post("/accounts/logout/")
        self.assertNotIn("_auth_user_id", self.client.session)

        state = self._start_google_login()
        with self._mock_google(id_token=token):
            second = self._callback(state, code="code-2")
        self.assertEqual(second.status_code, 302, second.content[:400])
        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(
            SocialAccount.objects.filter(provider="google", uid="google-existing-1").count(), 1
        )
        self.assertEqual(
            SocialAccount.objects.get(provider="google", uid="google-existing-1").pk,
            social_account_id,
        )
        self.assertIn("_auth_user_id", self.client.session)

    def test_login_redirects_to_safe_next_page(self):
        state = self._start_google_login(next_url="/account/")
        token = self._sign(self._claims(sub="google-next-1", email="next@example.com"))
        with self._mock_google(id_token=token):
            res = self._callback(state)
        self.assertEqual(res.status_code, 302, res.content[:400])
        self.assertEqual(res["Location"], "/account/")

    def test_logout_and_relogin_cycle(self):
        state = self._start_google_login()
        token = self._sign(self._claims(sub="google-cycle-1", email="cycle@example.com"))
        with self._mock_google(id_token=token):
            self.assertEqual(self._callback(state).status_code, 302)

        out = self.client.post("/accounts/logout/")
        self.assertEqual(out.status_code, 302)
        self.assertEqual(out["Location"], "/")
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(self.client.get("/account/").status_code, 302)

        state = self._start_google_login()
        with self._mock_google(id_token=token):
            again = self._callback(state, code="code-again")
        self.assertEqual(again.status_code, 302)
        self.assertIn("_auth_user_id", self.client.session)
        self.assertEqual(self.client.get("/account/").status_code, 200)

    def test_cancelled_google_flow_does_not_sign_in(self):
        state = self._start_google_login()
        res = self.client.get(
            "/accounts/google/login/callback/",
            {"error": "access_denied", "state": state},
        )
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertFalse(User.objects.exists())
        # allauth renders its cancellation template or a login failure page.
        self.assertIn(res.status_code, (200, 302, 400, 403))
        self.assertNotEqual(res.status_code // 100, 5)

    def test_invalid_oauth_state_does_not_sign_in(self):
        self._start_google_login()
        res = self.client.get(
            "/accounts/google/login/callback/",
            {"code": "some-code", "state": "tampered-state"},
        )
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertFalse(User.objects.exists())
        self.assertNotEqual(res.status_code // 100, 5)

    def test_invalid_id_token_does_not_sign_in(self):
        state = self._start_google_login()
        with self._mock_google(id_token="not.a.valid.token"):
            res = self._callback(state)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertFalse(User.objects.exists())
        self.assertNotEqual(res.status_code // 100, 5)

    def test_failed_token_exchange_does_not_sign_in(self):
        state = self._start_google_login()
        with self._mock_google(token_payload={"error": "invalid_grant"}, token_status=400):
            res = self._callback(state)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertFalse(User.objects.exists())
        self.assertNotEqual(res.status_code // 100, 5)


# ---------------------------------------------------------------------------
# Production dependency file checks
# ---------------------------------------------------------------------------
class ProductionDependencyTests(TestCase):
    def test_requirements_request_pyjwt_with_crypto_extra(self):
        lines = [
            line.strip()
            for line in (Path(settings.BASE_DIR) / "requirements.txt")
            .read_text(encoding="utf-8")
            .splitlines()
        ]
        specs = [line for line in lines if line and not line.startswith("#")]
        pyjwt_specs = [spec for spec in specs if spec.lower().startswith("pyjwt")]
        self.assertEqual(len(pyjwt_specs), 1, specs)
        spec = pyjwt_specs[0].lower()
        self.assertIn("crypto", spec)
        # The unrelated package named "jwt" must never be requested.
        self.assertFalse(any(spec.lower().startswith("jwt") for spec in specs), specs)
        self.assertIn("django-allauth>=65.23,<66", specs)

    def test_google_id_token_verification_does_not_use_deferred_import_errors(self):
        # Accessing an attribute on allauth's lazy module must load the real
        # modules now that the production dependencies include them.
        self.assertTrue(callable(jwtkit.jwt.decode))
        self.assertTrue(hasattr(jwtkit.cryptography, "x509"))
