from fastapi import APIRouter, Depends, HTTPException, Request, Response
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_client_ip, get_current_user, rate_limit
from app.core.config import get_settings
from app.core.database import get_db
from app.core.redis import get_redis
from app.models import User
from app.schemas.auth import (
    AuthResponse,
    GoogleCallbackRequest,
    GoogleIdTokenRequest,
    GoogleUrlResponse,
    LoginRequest,
    SignupRequest,
    UserOut,
)
from app.schemas.common import MessageResponse
from app.services import auth_service

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _set_refresh_cookie(response: Response, raw_refresh: str) -> None:
    settings = get_settings()
    response.set_cookie(
        key=settings.refresh_cookie_name,
        value=raw_refresh,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        max_age=settings.refresh_token_expire_days * 86400,
        path="/api/auth",
    )


def _clear_refresh_cookie(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(
        key=settings.refresh_cookie_name,
        path="/api/auth",
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
    )


@router.post(
    "/signup",
    response_model=AuthResponse,
    status_code=201,
    dependencies=[Depends(rate_limit(scope="auth:signup", limit=10, window_seconds=60))],
)
async def signup(
    payload: SignupRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> AuthResponse:
    user, access_token, raw_refresh = await auth_service.signup_user(
        db,
        email=payload.email,
        password=payload.password,
        name=payload.name,
        ip_address=get_client_ip(request),
        user_agent=request.headers.get("User-Agent"),
    )
    _set_refresh_cookie(response, raw_refresh)
    return AuthResponse(token=access_token, user=UserOut.model_validate(user))


@router.post(
    "/login",
    response_model=AuthResponse,
    dependencies=[Depends(rate_limit(scope="auth:login", limit=10, window_seconds=60))],
)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> AuthResponse:
    user, access_token, raw_refresh = await auth_service.login_user(
        db,
        email=payload.email,
        password=payload.password,
        ip_address=get_client_ip(request),
        user_agent=request.headers.get("User-Agent"),
    )
    _set_refresh_cookie(response, raw_refresh)
    return AuthResponse(token=access_token, user=UserOut.model_validate(user))


@router.get(
    "/google/url",
    response_model=GoogleUrlResponse,
    dependencies=[Depends(rate_limit(scope="auth:google_url", limit=20, window_seconds=60))],
)
async def google_auth_url(
    redis: Redis = Depends(get_redis),
) -> GoogleUrlResponse:
    url, state = await auth_service.build_google_auth_url(redis)
    return GoogleUrlResponse(url=url, state=state)


@router.post(
    "/google/callback",
    response_model=AuthResponse,
    dependencies=[Depends(rate_limit(scope="auth:google_cb", limit=15, window_seconds=60))],
)
async def google_callback(
    payload: GoogleCallbackRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_redis),
) -> AuthResponse:
    user, access_token, raw_refresh = await auth_service.complete_google_callback(
        db,
        redis,
        code=payload.code,
        state=payload.state,
        ip_address=get_client_ip(request),
        user_agent=request.headers.get("User-Agent"),
    )
    _set_refresh_cookie(response, raw_refresh)
    return AuthResponse(token=access_token, user=UserOut.model_validate(user))


@router.post(
    "/google",
    response_model=AuthResponse,
    dependencies=[Depends(rate_limit(scope="auth:google_token", limit=15, window_seconds=60))],
)
async def google_id_token_login(
    payload: GoogleIdTokenRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> AuthResponse:
    user, access_token, raw_refresh = await auth_service.authenticate_google_id_token(
        db,
        id_token=payload.id_token,
        ip_address=get_client_ip(request),
        user_agent=request.headers.get("User-Agent"),
    )
    _set_refresh_cookie(response, raw_refresh)
    return AuthResponse(token=access_token, user=UserOut.model_validate(user))


@router.post(
    "/refresh",
    response_model=AuthResponse,
    dependencies=[Depends(rate_limit(scope="auth:refresh", limit=30, window_seconds=60))],
)
async def refresh_session(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> AuthResponse:
    settings = get_settings()
    raw_refresh = request.cookies.get(settings.refresh_cookie_name)
    try:
        user, access_token, new_raw_refresh = await auth_service.rotate_refresh_token(
            db,
            raw_token=raw_refresh,
            ip_address=get_client_ip(request),
            user_agent=request.headers.get("User-Agent"),
        )
    except HTTPException:
        _clear_refresh_cookie(response)
        raise

    _set_refresh_cookie(response, new_raw_refresh)
    return AuthResponse(token=access_token, user=UserOut.model_validate(user))


@router.post("/logout", response_model=MessageResponse)
async def logout(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    settings = get_settings()
    raw_refresh = request.cookies.get(settings.refresh_cookie_name)
    await auth_service.logout_session(
        db,
        raw_token=raw_refresh,
        ip_address=get_client_ip(request),
    )
    _clear_refresh_cookie(response)
    return MessageResponse(message="Logged out")


@router.get("/me", response_model=UserOut)
async def get_me(current_user: User = Depends(get_current_user)) -> UserOut:
    return UserOut.model_validate(current_user)
