from fastapi import APIRouter, Depends, HTTPException, status, Response, Cookie
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.oauth import verify_facebook_oauth, verify_google_oauth
from app.core.config import settings
from app.core.database import get_db
from app.core.rate_limit import auth_rate_limit
from app.core.security import create_access_token, create_refresh_token, decode_token
from app.models.user import User
from app.schemas.user import (
    LoginRequest,
    TokenResponse,
    UserCreate,
    UserResponse,
    ForgotPasswordRequest,
    GoogleLoginRequest,
    ResetPasswordRequest,
    FacebookLoginRequest,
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


@router.post("/forgot-password", summary="Gửi email token đặt lại mật khẩu (tồn tại trong 15 phút)")
async def forgot_password(
    payload: ForgotPasswordRequest,
    db: AsyncSession = Depends(get_db),
):
    message = await AuthService(db).request_password_reset(payload.email)
    return {"message": message}


@router.post("/reset-password", summary="Đặt lại mật khẩu mới bằng token 1 lần")
async def reset_password(
    payload: ResetPasswordRequest,
    db: AsyncSession = Depends(get_db),
):
    await AuthService(db).reset_password(payload)
    return {"message": "Đặt lại mật khẩu thành công"}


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


@router.post("/logout", summary="Đăng xuất và xóa Refresh Token cookie")
async def logout(response: Response):
    response.delete_cookie(
        key="refresh_token",
        httponly=True,
        secure=settings.ENVIRONMENT != "development",
        samesite="lax",
    )
    return {"message": "Đăng xuất thành công"}
