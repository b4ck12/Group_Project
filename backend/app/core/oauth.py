from dataclasses import dataclass
import logging
import time
from typing import Any, Dict, Optional

from fastapi import HTTPException, status
import httpx

from app.core.config import settings
from app.core.http_client import get_http_client
from app.models.enums import AuthProvider

logger = logging.getLogger(__name__)

GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_TOKENINFO_URL = "https://oauth2.googleapis.com/tokeninfo"
GOOGLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v3/userinfo"
GOOGLE_VALID_ISSUERS = {"accounts.google.com", "https://accounts.google.com"}
FACEBOOK_TOKEN_URL = "https://graph.facebook.com/v21.0/oauth/access_token"
FACEBOOK_DEBUG_TOKEN_URL = "https://graph.facebook.com/debug_token"
FACEBOOK_ME_URL = "https://graph.facebook.com/me"
OAUTH_TIMEOUT_SECONDS = 8.0

@dataclass(frozen=True)
class OAuthUserInfo:
    email: str
    full_name: str
    avatar_url: Optional[str]
    provider: AuthProvider

def _require_google_client_id() -> str:
    if not settings.GOOGLE_CLIENT_ID:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google OAuth2 chưa được cấu hình trên hệ thống.",
        )
    return settings.GOOGLE_CLIENT_ID


async def _exchange_google_code(client: httpx.AsyncClient, code: str) -> str:
    client_id = _require_google_client_id()
    if not settings.GOOGLE_CLIENT_SECRET or not settings.GOOGLE_CALLBACK_URL:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google OAuth2 chưa cấu hình đủ client_secret hoặc callback URL.",
        )

    resp = await client.post(
        GOOGLE_TOKEN_URL,
        data={
            "code": code,
            "client_id": client_id,
            "client_secret": settings.GOOGLE_CLIENT_SECRET,
            "redirect_uri": settings.GOOGLE_CALLBACK_URL,
            "grant_type": "authorization_code",
        },
        timeout=OAUTH_TIMEOUT_SECONDS
    )
    if resp.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Mã không hợp lệ hoặc hết hạn."
        )
    access_token = resp.json().get("access_token")
    if not access_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Không nhận được access_token từ Google.",
        )
    return str(access_token)

async def _verify_google_id_token(client: httpx.AsyncClient, id_token: str) -> Dict[str, Any]:
    client_id = _require_google_client_id()
    resp = await client.get(
        GOOGLE_TOKENINFO_URL,
        params={"id_token": id_token},
        timeout=OAUTH_TIMEOUT_SECONDS,
    )
    if resp.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Google id_token không hợp lệ.",
        )
    
    data = resp.json()
    if  data.get("aud") != client_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Google id_token không khớp client_id hệ thống.",            
        )
    if data.get("iss") not in GOOGLE_VALID_ISSUERS:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Google id_token có issuer không hợp lệ.",
        )
    try:
        exp = int(data.get("exp", 0))
    except (TypeError, ValueError):
        exp = 0
    if exp <= int(time.time()):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Google id_token đã hết hạn.",
        )
    return data

async def _fetch_google_userinfo(client: httpx.AsyncClient, code: str) -> Dict[str, Any]:
    access_token = await _exchange_google_code(client, code)
    resp = await client.get(
        GOOGLE_USERINFO_URL,
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=OAUTH_TIMEOUT_SECONDS,
    )
    if resp.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Không lấy được thông tin tài khoản từ Google.",
        )
    return resp.json()

async def verify_google_oauth(
    code: Optional[str] = None,
    id_token: Optional[str] = None,
) -> OAuthUserInfo:
    clean_id_token = id_token.strip() if id_token else ""
    clean_code = code.strip() if code else ""
    if not clean_id_token and not clean_code:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Thiếu code hoặc id_token để xác thực Google.",
        )

    client = get_http_client()    
    try:
        if clean_id_token:
            data = await _verify_google_id_token(client, clean_id_token)
        else:
            data = await _fetch_google_userinfo(client, clean_code)
    except httpx.HTTPError as exc:
        logger.warning("Google OAuth2 request failed: %s", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Lỗi kết nối Google OAuth2, vui lòng thử lại sau.",
        ) from None

    email = str(data.get("email") or "").strip()
    verified = data.get("email_verified") in (True, "true", "True")
    if not email or not verified:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Tài khoản Google chưa xác minh email.",
        )

    full_name = str(data.get("name") or"").strip() or email.split("@")[0]
    return OAuthUserInfo(
        email=email,
        full_name=full_name,
        avatar_url=data.get("picture"),
        provider=AuthProvider.GOOGLE,
    )

async def _verify_facebook_app_token(client: httpx.AsyncClient, access_token: str) -> None:
    if not settings.FACEBOOK_APP_ID or not settings.FACEBOOK_APP_SECRET:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Facebook OAuth2 chưa được cấu hình trên hệ thống.",
        )

    app_access_token = f"{settings.FACEBOOK_APP_ID}|{settings.FACEBOOK_APP_SECRET}"
    resp = await client.get(
        FACEBOOK_DEBUG_TOKEN_URL,
        params={
            "input_token": access_token,
            "access_token": app_access_token,
        },
        timeout=OAUTH_TIMEOUT_SECONDS,
    )
    if resp.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Không thể xác minh Facebook access_token.",
        )

    token_data = resp.json().get("data") or {}
    if not token_data.get("is_valid") or str(token_data.get("app_id")) != settings.FACEBOOK_APP_ID:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Facebook access_token không hợp lệ hoặc không thuộc ứng dụng.",
        )
    
async def exchange_facebook_code(code: str, redirect_uri: str) -> str:
    if not settings.FACEBOOK_APP_ID or not settings.FACEBOOK_APP_SECRET:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Facebook OAuth2 chưa được cấu hình trên hệ thống.",
        )
    client = get_http_client()
    try:
        resp = await client.get(
            FACEBOOK_TOKEN_URL,
            params={
                "client_id": settings.FACEBOOK_APP_ID,
                "client_secret": settings.FACEBOOK_APP_SECRET,
                "redirect_uri": redirect_uri,
                "code": code.strip(),
            },
            timeout=OAUTH_TIMEOUT_SECONDS,
        )
    except httpx.HTTPError as exc:
        logger.warning("Facebook OAuth code exchange failed: %s", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Không thể kết nối Facebook để đổi mã đăng nhập.",
        ) from None

    if resp.status_code != 200:
        err_msg = ((resp.json().get("error") or {}).get("message")) if resp.content else None
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=err_msg or "Mã xác thực Facebook không hợp lệ hoặc đã hết hạn.",
        )
    access_token = resp.json().get("access_token")
    if not access_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Không nhận được access_token từ Facebook.",
        )
    return str(access_token)


async def verify_facebook_oauth(
    access_token: str, *, allow_synthetic_email: bool = False
) -> OAuthUserInfo:
    clean_token = access_token.strip()
    if not clean_token:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Thiếu Facebook access_token.",
        )
    
    client = get_http_client()
    try:
        await _verify_facebook_app_token(client, clean_token)
        resp = await client.get(
            FACEBOOK_ME_URL,
            params={"fields": "id,name,email,picture.type(large)"},
            headers={"Authorization": f"Bearer {clean_token}"},
            timeout=OAUTH_TIMEOUT_SECONDS,
        )
    except httpx.HTTPError as exc:
        logger.warning("Facebook Graph API request failed: %s", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Không thể kết nối dịch vụ xác thực Facebook, vui lòng thử lại sau.",
        ) from None

    if resp.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Facebook access_token không hợp lệ.",
        )

    data = resp.json()
    email = str(data.get("email") or "").strip()
    if not email:
        fb_id = str(data.get("id") or "").strip()
        if allow_synthetic_email and fb_id:
            email = f"fb_{fb_id}@facebook.tripmate.local"
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Tài khoản Facebook không cấp quyền truy cập email.",
            )

    picture_url = ((data.get("picture") or {}).get("data") or {}).get("url")
    return OAuthUserInfo(
        email=str(email),
        full_name = str(data.get("name") or "").strip() or email.split("@")[0],
        avatar_url=picture_url,
        provider=AuthProvider.FACEBOOK,
    )
