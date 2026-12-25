import json
from typing import Optional
from urllib.parse import urlencode
from fastapi import APIRouter, Depends, HTTPException, Query, status, Response, Cookie
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import get_current_user_id
from app.core.oauth import exchange_facebook_code, verify_facebook_oauth, verify_google_oauth
from app.core.config import settings
from app.core.database import get_db
from app.core.rate_limit import auth_rate_limit
from app.core.security import create_access_token, create_refresh_token, decode_token
from app.models.user import User
from app.schemas.user import (
    ChangePasswordRequest,
    LoginRequest,
    ResendEmailOtpRequest,
    TokenResponse,
    UserCreate,
    UserResponse,
    ForgotPasswordRequest,
    GoogleLoginRequest,
    ResetPasswordRequest,
    FacebookLoginRequest,
    VerifyEmailOtpRequest,
    VerifyResetOtpRequest,
    VerifyResetOtpResponse,
)
from app.services.auth_service import AuthService
from app.repositories.user_repository import UserRepository

router = APIRouter(
    prefix="/auth",
    tags=["auth"],
    dependencies=[Depends(auth_rate_limit)],
)


def _issue_token_response(user: User, response: Response) -> TokenResponse:
    """Tạo cặp JWT Access/Refresh và gắn Refresh Token vào httpOnly cookie."""
    access_token = create_access_token(user.id)
    refresh_token = create_refresh_token(user.id)
    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        httponly=True,
        secure=settings.ENVIRONMENT != "development",
        samesite="lax",
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400,
    )
    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
    )


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Đăng kí tài khoản người dùng",
)
async def register(user_in: UserCreate, db: AsyncSession = Depends(get_db)):
    service = AuthService(db)
    new_user = await service.register(user_in)
    return new_user


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Đăng nhập tài khoản và nhận JWT token",
)
async def login(
    login_data: LoginRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    # Login và trả về access_token, tự động set refresh_token vào httpOnly
    service = AuthService(db)
    user = await service.authenticate_user(login_data)
    return _issue_token_response(user, response)


@router.post(
    "/refresh-token",
    response_model=TokenResponse,
    summary="Xoay vòng JWT Token qua httpOnly Cookie",
)
async def refresh_token(
    response: Response,
    refresh_token: str | None = Cookie(default=None),
    db: AsyncSession = Depends(get_db),
):
    if not refresh_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Không tìm thấy Refresh Token trong cookie",
        )

    payload = decode_token(refresh_token)
    user_id = payload.get("sub")
    if payload.get("type") != "refresh" or not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token không phải Refresh Token hợp lệ",
        )

    user_repo = UserRepository(db)
    user = await user_repo.get_by_id(user_id)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Người dùng không tồn tại",
        )

    return _issue_token_response(user, response)


@router.post(
    "/verify-email",
    response_model=TokenResponse,
    summary="Xác minh địa chỉ email bằng mã OTP 6 chữ số và tự động đăng nhập",
)
async def verify_email(
    payload: VerifyEmailOtpRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    user = await AuthService(db).verify_email_otp(payload.email, payload.otp_code)
    return _issue_token_response(user, response)


@router.post(
    "/resend-verification",
    summary="Gửi lại mã xác minh email 6 chữ số (cooldown 60 giây)",
)
async def resend_verification(
    payload: ResendEmailOtpRequest,
    db: AsyncSession = Depends(get_db),
):
    msg = await AuthService(db).resend_verification_otp(payload.email)
    return {"message": msg}


@router.post("/forgot-password", summary="Gửi email mã OTP 6 số và liên kết đặt lại mật khẩu (15 phút)")
async def forgot_password(
    payload: ForgotPasswordRequest,
    db: AsyncSession = Depends(get_db),
):
    msg = await AuthService(db).request_password_reset(payload.email)
    return {"message": msg}


@router.post(
    "/verify-reset-otp",
    response_model=VerifyResetOtpResponse,
    summary="Kiểm tra mã OTP 6 chữ số khôi phục mật khẩu và nhận reset_token 1 lần",
)
async def verify_reset_otp(
    payload: VerifyResetOtpRequest,
    db: AsyncSession = Depends(get_db),
):
    token = await AuthService(db).verify_password_reset_otp(payload.email, payload.otp_code)
    return VerifyResetOtpResponse(
        valid=True,
        reset_token=token,
        message="Xác minh mã thành công. Vui lòng nhập mật khẩu mới.",
    )


@router.post("/reset-password", summary="Đặt lại mật khẩu mới bằng token 1 lần")
async def reset_password(
    payload: ResetPasswordRequest,
    db: AsyncSession = Depends(get_db),
):
    await AuthService(db).reset_password(payload)
    return {"message": "Đặt lại mật khẩu thành công"}


@router.post("/change-password", summary="Đổi mật khẩu cho người dùng đang đăng nhập")
async def change_password(
    payload: ChangePasswordRequest,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    await AuthService(db).change_password(
        user_id=user_id,
        current_password=payload.current_password,
        new_password=payload.new_password,
    )
    return {"message": "Đã cập nhật mật khẩu mới thành công."}


@router.post("/login/google", response_model=TokenResponse)
async def login_google(
    payload: GoogleLoginRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    oauth_info = await verify_google_oauth(code=payload.code, id_token=payload.id_token)
    user = await AuthService(db).authenticate_oauth(oauth_info)
    return _issue_token_response(user, response)


@router.post("/login/facebook", response_model=TokenResponse)
async def login_facebook(
    payload: FacebookLoginRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    oauth_info = await verify_facebook_oauth(payload.access_token)
    user = await AuthService(db).authenticate_oauth(oauth_info)
    return _issue_token_response(user, response)


def _facebook_redirect_uri() -> str:
    frontend_origin = (settings.FRONTEND_URL or "http://localhost:5173").rstrip("/")
    return f"{frontend_origin}{settings.API_V1_STR}/auth/facebook/callback"


def _oauth_popup_html(payload: dict) -> str:
    frontend_origin = (settings.FRONTEND_URL or "http://localhost:5173").rstrip("/")
    safe_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><title>TripMate Facebook Sign-In</title></head>
<body style="font-family:system-ui,sans-serif;padding:24px;color:#182230;background:#faf7f2;">
<p>Đang hoàn tất đăng nhập Facebook...</p>
<script>
(function() {{
  var data = {safe_json};
  if (window.opener && !window.opener.closed) {{
    window.opener.postMessage(Object.assign({{ type: 'tripmate:facebook-oauth' }}, data), {json.dumps(frontend_origin)});
    window.close();
  }} else if (data.access_token) {{
    localStorage.setItem('tripmate_access_token', data.access_token);
    window.location.replace({json.dumps(frontend_origin + "/")});
  }} else {{
    document.body.innerHTML = '<p style="color:#b94a2c;">' + (data.error || 'Đăng nhập Facebook thất bại.') + '</p>';
  }}
}})();
</script>
</body></html>"""


@router.get("/facebook/start", summary="Bắt đầu luồng OAuth2 Facebook (hỗ trợ cả localhost HTTP)")
async def facebook_oauth_start():
    if not settings.FACEBOOK_APP_ID:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Facebook OAuth2 chưa được cấu hình trên hệ thống.",
        )
    params = urlencode(
        {
            "client_id": settings.FACEBOOK_APP_ID,
            "redirect_uri": _facebook_redirect_uri(),
            "scope": "public_profile,email",
            "response_type": "code",
        }
    )
    return RedirectResponse(url=f"https://www.facebook.com/v21.0/dialog/oauth?{params}")


@router.get("/facebook/callback", response_class=HTMLResponse, summary="Callback OAuth2 Facebook")
async def facebook_oauth_callback(
    code: Optional[str] = Query(None),
    error: Optional[str] = Query(None),
    error_description: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    if error or not code:
        return HTMLResponse(
            content=_oauth_popup_html(
                {"error": error_description or error or "Đăng nhập Facebook đã bị hủy."}
            )
        )

    try:
        fb_token = await exchange_facebook_code(code, _facebook_redirect_uri())
        oauth_info = await verify_facebook_oauth(fb_token, allow_synthetic_email=True)
        user = await AuthService(db).authenticate_oauth(oauth_info)
        access_token = create_access_token(user.id)
        refresh_token = create_refresh_token(user.id)
        html_resp = HTMLResponse(
            content=_oauth_popup_html(
                {
                    "access_token": access_token,
                    "user": {
                        "id": user.id,
                        "email": user.email,
                        "full_name": user.full_name,
                        "avatar_url": user.avatar_url,
                        "role": user.role.value if hasattr(user.role, "value") else str(user.role),
                    },
                }
            )
        )
        html_resp.set_cookie(
            key="refresh_token",
            value=refresh_token,
            httponly=True,
            secure=settings.ENVIRONMENT != "development",
            samesite="lax",
            max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
        )
        return html_resp
    except HTTPException as exc:
        return HTMLResponse(content=_oauth_popup_html({"error": str(exc.detail)}))
    except Exception:
        return HTMLResponse(
            content=_oauth_popup_html({"error": "Không thể hoàn tất đăng nhập Facebook."})
        )


@router.post("/logout", summary="Đăng xuất và xóa Refresh Token cookie")
async def logout(response: Response):
    response.delete_cookie(
        key="refresh_token",
        httponly=True,
        secure=settings.ENVIRONMENT != "development",
        samesite="lax",
    )
    return {"message": "Đăng xuất thành công"}
