import json
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt
from fastapi import HTTPException, status
from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import (
    create_access_token,
    generate_pkce_pair,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from app.models import OAuthAccount, RefreshToken, User
from app.services.audit import write_audit_log

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_ISSUERS = ("https://accounts.google.com", "accounts.google.com")
OAUTH_STATE_TTL_SECONDS = 600


async def _issue_session_tokens(
    db: AsyncSession,
    user: User,
    *,
    ip_address: str | None,
    user_agent: str | None,
    family_id: uuid.UUID | None = None,
    parent_token_id: uuid.UUID | None = None,
) -> tuple[str, str, RefreshToken]:
    settings = get_settings()
    access_token = create_access_token(user_id=str(user.id), role=user.role, email=user.email)
    raw_refresh = generate_refresh_token()
    refresh_hash = hash_refresh_token(raw_refresh)

    refresh_row = RefreshToken(
        user_id=user.id,
        token_hash=refresh_hash,
        family_id=family_id or uuid.uuid4(),
        parent_token_id=parent_token_id,
        expires_at=datetime.now(UTC) + timedelta(days=settings.refresh_token_expire_days),
        ip_address=ip_address,
        user_agent=user_agent[:512] if user_agent else None,
    )
    db.add(refresh_row)
    return access_token, raw_refresh, refresh_row


async def signup_user(
    db: AsyncSession,
    *,
    email: str,
    password: str,
    name: str,
    ip_address: str | None,
    user_agent: str | None,
) -> tuple[User, str, str]:
    existing = await db.scalar(select(User).where(User.email == email))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        )

    user = User(
        email=email,
        password_hash=hash_password(password),
        name=name,
        role="fan",  # Server-enforced; never accept role from client
        email_verified=False,
        is_active=True,
    )
    db.add(user)
    await db.flush()

    access_token, raw_refresh, _ = await _issue_session_tokens(
        db, user, ip_address=ip_address, user_agent=user_agent
    )
    await write_audit_log(
        db,
        action="auth.signup",
        resource_type="user",
        actor_user_id=user.id,
        resource_id=str(user.id),
        ip_address=ip_address,
    )
    await db.commit()
    await db.refresh(user)
    return user, access_token, raw_refresh


async def login_user(
    db: AsyncSession,
    *,
    email: str,
    password: str,
    ip_address: str | None,
    user_agent: str | None,
) -> tuple[User, str, str]:
    user = await db.scalar(select(User).where(User.email == email))
    if user is None or not user.password_hash or not verify_password(password, user.password_hash):
        await write_audit_log(
            db,
            action="auth.login_failed",
            resource_type="user",
            actor_user_id=user.id if user else None,
            ip_address=ip_address,
            metadata={"email": email},
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is disabled",
        )

    access_token, raw_refresh, _ = await _issue_session_tokens(
        db, user, ip_address=ip_address, user_agent=user_agent
    )
    await write_audit_log(
        db,
        action="auth.login",
        resource_type="user",
        actor_user_id=user.id,
        resource_id=str(user.id),
        ip_address=ip_address,
    )
    await db.commit()
    await db.refresh(user)
    return user, access_token, raw_refresh


async def rotate_refresh_token(
    db: AsyncSession,
    *,
    raw_token: str | None,
    ip_address: str | None,
    user_agent: str | None,
) -> tuple[User, str, str]:
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing refresh token",
        )

    token_hash = hash_refresh_token(raw_token)
    token_row = await db.scalar(select(RefreshToken).where(RefreshToken.token_hash == token_hash))
    if token_row is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token",
        )

    now = datetime.now(UTC)

    # Reuse detection: revoked token re-presented => revoke the whole token family
    if token_row.revoked_at is not None:
        await db.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == token_row.family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        await write_audit_log(
            db,
            action="auth.refresh_reuse_detected",
            resource_type="refresh_token",
            actor_user_id=token_row.user_id,
            resource_id=str(token_row.family_id),
            ip_address=ip_address,
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token reuse detected; session revoked",
        )

    expires_at = token_row.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if expires_at <= now:
        token_row.revoked_at = now
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token expired",
        )

    user = await db.get(User, token_row.user_id)
    if user is None or not user.is_active:
        token_row.revoked_at = now
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive",
        )

    access_token, new_raw_refresh, new_row = await _issue_session_tokens(
        db,
        user,
        ip_address=ip_address,
        user_agent=user_agent,
        family_id=token_row.family_id,
        parent_token_id=token_row.id,
    )
    token_row.revoked_at = now
    token_row.replaced_by_hash = new_row.token_hash

    await write_audit_log(
        db,
        action="auth.refresh",
        resource_type="user",
        actor_user_id=user.id,
        resource_id=str(user.id),
        ip_address=ip_address,
    )
    await db.commit()
    return user, access_token, new_raw_refresh


async def logout_session(
    db: AsyncSession,
    *,
    raw_token: str | None,
    ip_address: str | None,
) -> None:
    if not raw_token:
        return

    token_hash = hash_refresh_token(raw_token)
    token_row = await db.scalar(select(RefreshToken).where(RefreshToken.token_hash == token_hash))
    if token_row is None:
        return

    now = datetime.now(UTC)
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == token_row.family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    await write_audit_log(
        db,
        action="auth.logout",
        resource_type="user",
        actor_user_id=token_row.user_id,
        resource_id=str(token_row.family_id),
        ip_address=ip_address,
    )
    await db.commit()


async def build_google_auth_url(redis: Redis) -> tuple[str, str]:
    settings = get_settings()
    if not settings.google_client_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google OAuth is not configured",
        )

    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    code_verifier, code_challenge = generate_pkce_pair()

    await redis.set(
        f"oauth:state:{state}",
        json.dumps({"nonce": nonce, "code_verifier": code_verifier}),
        ex=OAUTH_STATE_TTL_SECONDS,
    )

    params = urlencode(
        {
            "client_id": settings.google_client_id,
            "redirect_uri": settings.google_redirect_uri,
            "response_type": "code",
            "scope": "openid email profile",
            "state": state,
            "nonce": nonce,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "access_type": "online",
            "prompt": "select_account",
        }
    )
    return f"{GOOGLE_AUTH_URL}?{params}", state


async def fetch_google_jwks(jwks_url: str) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(jwks_url)
        resp.raise_for_status()
        return resp.json()


async def exchange_google_code(
    *,
    code: str,
    code_verifier: str,
) -> dict[str, Any]:
    settings = get_settings()
    if not settings.google_client_id or not settings.google_client_secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google OAuth client credentials are not configured",
        )
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "redirect_uri": settings.google_redirect_uri,
                "grant_type": "authorization_code",
                "code_verifier": code_verifier,
            },
        )
        if resp.status_code != 200:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Failed to exchange Google authorization code",
            )
        return resp.json()


async def verify_google_id_token(
    id_token: str,
    *,
    expected_nonce: str | None = None,
) -> dict[str, Any]:
    settings = get_settings()
    if not settings.google_client_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google OAuth is not configured",
        )

    try:
        header = jwt.get_unverified_header(id_token)
        kid = header.get("kid")
        jwks = await fetch_google_jwks(settings.google_jwks_url)
        key_data = next((k for k in jwks.get("keys", []) if k.get("kid") == kid), None)
        if key_data is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Unknown Google signing key",
            )
        public_key = jwt.algorithms.RSAAlgorithm.from_jwk(json.dumps(key_data))
        claims = jwt.decode(
            id_token,
            key=public_key,
            algorithms=["RS256"],
            audience=settings.google_client_id,
            options={"require": ["sub", "email", "exp", "iss"]},
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Google ID token",
        ) from exc

    if claims.get("iss") not in GOOGLE_ISSUERS:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Google token issuer",
        )
    if claims.get("email_verified") is not True:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Google email must be verified",
        )
    if expected_nonce is not None and claims.get("nonce") != expected_nonce:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid OIDC nonce",
        )
    return claims


async def _upsert_google_user(
    db: AsyncSession,
    *,
    claims: dict[str, Any],
    ip_address: str | None,
    user_agent: str | None,
) -> tuple[User, str, str]:
    sub = str(claims["sub"])
    email = str(claims["email"]).strip().lower()
    name = str(claims.get("name") or email.split("@")[0]).strip()[:120]

    oauth_row = await db.scalar(
        select(OAuthAccount).where(
            OAuthAccount.provider == "google",
            OAuthAccount.provider_account_id == sub,
        )
    )

    if oauth_row is not None:
        user = await db.get(User, oauth_row.user_id)
        if user is None or not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Account is disabled",
            )
    else:
        # Safe account linking only on verified email
        user = await db.scalar(select(User).where(User.email == email))
        if user is None:
            user = User(
                email=email,
                password_hash=None,
                name=name,
                role="fan",
                email_verified=True,
                is_active=True,
            )
            db.add(user)
            await db.flush()
        else:
            if not user.is_active:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Account is disabled",
                )
            user.email_verified = True

        db.add(
            OAuthAccount(
                user_id=user.id,
                provider="google",
                provider_account_id=sub,
                email=email,
            )
        )

    access_token, raw_refresh, _ = await _issue_session_tokens(
        db, user, ip_address=ip_address, user_agent=user_agent
    )
    await write_audit_log(
        db,
        action="auth.google_login",
        resource_type="user",
        actor_user_id=user.id,
        resource_id=str(user.id),
        ip_address=ip_address,
        metadata={"provider": "google"},
    )
    await db.commit()
    await db.refresh(user)
    return user, access_token, raw_refresh


async def complete_google_callback(
    db: AsyncSession,
    redis: Redis,
    *,
    code: str,
    state: str,
    ip_address: str | None,
    user_agent: str | None,
) -> tuple[User, str, str]:
    state_key = f"oauth:state:{state}"
    raw_state = await redis.get(state_key)
    if raw_state is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired OAuth state",
        )
    # Single-use state consumption
    await redis.delete(state_key)

    state_data = json.loads(raw_state)
    token_payload = await exchange_google_code(
        code=code, code_verifier=state_data["code_verifier"]
    )
    id_token = token_payload.get("id_token")
    if not id_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing id_token in Google response",
        )
    claims = await verify_google_id_token(id_token, expected_nonce=state_data["nonce"])
    return await _upsert_google_user(
        db, claims=claims, ip_address=ip_address, user_agent=user_agent
    )


async def authenticate_google_id_token(
    db: AsyncSession,
    *,
    id_token: str,
    ip_address: str | None,
    user_agent: str | None,
) -> tuple[User, str, str]:
    claims = await verify_google_id_token(id_token, expected_nonce=None)
    return await _upsert_google_user(
        db, claims=claims, ip_address=ip_address, user_agent=user_agent
    )
