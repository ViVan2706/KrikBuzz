import json
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from httpx import AsyncClient

from app.core.config import get_settings
from app.services import auth_service


def _generate_rsa_keypair_and_jwk(kid: str = "test-google-kid"):
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key()))
    public_jwk["kid"] = kid
    public_jwk["use"] = "sig"
    public_jwk["alg"] = "RS256"
    return private_key, {"keys": [public_jwk]}


@pytest.mark.asyncio
async def test_google_pkce_flow_and_verified_account_linking(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "google_client_id", "test-google-client-id")
    monkeypatch.setattr(settings, "google_client_secret", "test-google-client-secret")

    private_key, jwks = _generate_rsa_keypair_and_jwk()

    url_resp = await client.get("/api/auth/google/url")
    assert url_resp.status_code == 200
    payload = url_resp.json()
    parsed = urlparse(payload["url"])
    qs = parse_qs(parsed.query)
    state = payload["state"]
    nonce = qs["nonce"][0]
    assert qs["code_challenge_method"] == ["S256"]

    now = datetime.now(UTC)
    id_token = jwt.encode(
        {
            "iss": "https://accounts.google.com",
            "aud": "test-google-client-id",
            "sub": "google-sub-12345",
            "email": settings.seed_fan_email,
            "email_verified": True,
            "name": "Demo Fan",
            "nonce": nonce,
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=10)).timestamp()),
        },
        private_key,
        algorithm="RS256",
        headers={"kid": "test-google-kid"},
    )

    async def _fake_exchange(*, code: str, code_verifier: str):
        assert code == "auth-code-abc"
        assert len(code_verifier) > 20
        return {"id_token": id_token}

    async def _fake_jwks(_url: str):
        return jwks

    monkeypatch.setattr(auth_service, "exchange_google_code", _fake_exchange)
    monkeypatch.setattr(auth_service, "fetch_google_jwks", _fake_jwks)

    cb_resp = await client.post(
        "/api/auth/google/callback",
        json={"code": "auth-code-abc", "state": state},
    )
    assert cb_resp.status_code == 200
    body = cb_resp.json()
    assert body["user"]["email"] == settings.seed_fan_email
    assert body["user"]["role"] == "fan"
    assert body["token"]

    # State is single-use: replaying same state must fail
    replay_resp = await client.post(
        "/api/auth/google/callback",
        json={"code": "auth-code-abc", "state": state},
    )
    assert replay_resp.status_code == 401


@pytest.mark.asyncio
async def test_google_id_token_rejects_unverified_email(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "google_client_id", "test-google-client-id")
    private_key, jwks = _generate_rsa_keypair_and_jwk()

    now = datetime.now(UTC)
    id_token = jwt.encode(
        {
            "iss": "https://accounts.google.com",
            "aud": "test-google-client-id",
            "sub": "google-sub-unverified",
            "email": "unverified@example.com",
            "email_verified": False,
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=10)).timestamp()),
        },
        private_key,
        algorithm="RS256",
        headers={"kid": "test-google-kid"},
    )

    async def _fake_jwks(_url: str):
        return jwks

    monkeypatch.setattr(auth_service, "fetch_google_jwks", _fake_jwks)

    resp = await client.post("/api/auth/google", json={"id_token": id_token})
    assert resp.status_code == 401
    assert "verified" in resp.json()["detail"].lower()
