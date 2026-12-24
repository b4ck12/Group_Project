import hashlib
import logging
import secrets
from typing import Any, Dict, Optional

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings

from app.models.user import User
from app.models.enums import AuthProvider, SystemRole
from app.schemas.user import UserCreate, LoginRequest, ResetPasswordRequest
from app.core.security import get_password_hash, verify_password
from app.repositories.user_repository import UserRepository
from app.services.cache_service import BaseCache, get_default_cache
from app.services.email_service import EmailService
from app.core.oauth import OAuthUserInfo

PASSWORD_RESET_TTL_SECONDS = 900  # 15 phút
PASSWORD_RESET_KEY_PREFIX = "pwd_reset"

def _hash_reset_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

def _normalize_email(email: str) -> str:
    return email.strip().lower()

class AuthService:
    def __init__(
    self, 
    db: AsyncSession,
    cache: Optional[BaseCache] = None,
    email_service: Optional[EmailService] = None,
    ):
        self.user_repo = UserRepository(db)
        self.cache = cache or get_default_cache()
        self.email_service = email_service or EmailService()

    async def register(self, user_in: UserCreate) -> User:
        normalized_email = _normalize_email(user_in.email)
        existing_user = await self.user_repo.get_by_email(normalized_email)
        if existing_user is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Email đã được đăng kí",
            )

        new_user = User(
            email=normalized_email,
            password_hash=get_password_hash(user_in.password),
            full_name=user_in.full_name,
            avatar_url=user_in.avatar_url,
            dietary_preferences=user_in.dietary_preferences,
            provider=AuthProvider.LOCAL,
            role=SystemRole.USER,
        )
        return await self.user_repo.create(new_user)
    
    async def authenticate_user(self, login_data: LoginRequest) -> User:
        """Xác thực login (tìm user theo email , so password thô với hash)"""
        normalized_email = _normalize_email(login_data.email)
        user = await self.user_repo.get_by_email(normalized_email)

        if not user or not user.password_hash or not verify_password(login_data.password, user.password_hash):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Email hoặc mật khẩu không đúng",
            )
        return user

    async def request_password_reset(self, email: str) -> Dict[str, Any]:
        generic_msg = "Nếu email tồn tại trong hệ thống, liên kết đã được gửi."
        normalized_email = _normalize_email(email)
        user = await self.user_repo.get_by_email(normalized_email)
        if not user or user.provider != AuthProvider.LOCAL:
            return {"message": generic_msg}

        raw_token = secrets.token_urlsafe(32)
        cache_key = f"{PASSWORD_RESET_KEY_PREFIX}:{_hash_reset_token(raw_token)}"
        saved = await self.cache.set(cache_key, user.id, ttl=PASSWORD_RESET_TTL_SECONDS)
        if not saved:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Dịch vụ đặt lại mật khẩu tạm thời không khả dụng, vui lòng thử lại sau.",
            )
        email_sent = await self.email_service.send_password_reset_email(user.email, raw_token)
        if not email_sent and settings.ENVIRONMENT != "production":
            reset_url = f"{settings.FRONTEND_URL.rstrip('/')}/reset-password?token={raw_token}"
            logging.getLogger(__name__).info(
                "[DEV PASSWORD RESET] %s -> %s", user.email, reset_url
            )
            return {
                "message": "Máy chủ chưa cấu hình SMTP — bạn có thể đặt lại mật khẩu trực tiếp qua liên kết bên dưới.",
                "dev_reset_token": raw_token,
                "dev_reset_url": reset_url,
            }
        return {"message": generic_msg}

    async def reset_password(self, payload: ResetPasswordRequest) -> None:
        cache_key = f"{PASSWORD_RESET_KEY_PREFIX}:{_hash_reset_token(payload.token)}"
        user_id = await self.cache.get(cache_key)
        if not user_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Token đặt lại mật khẩu không hợp lệ hoặc đã hết hạn",
            )

        consumed = await self.cache.delete(cache_key)
        if not consumed:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Token đặt lại mật khẩu không hợp lệ hoặc đã hết hạn",
            )

        user = await self.user_repo.get_by_id(str(user_id))
        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Không tìm thấy user",
            )

        new_hash = get_password_hash(payload.new_password)
        await self.user_repo.update(user, {"password_hash": new_hash})

    async def change_password(
        self, user_id: str, current_password: str, new_password: str
    ) -> None:
        user = await self.user_repo.get_by_id(user_id)
        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Không tìm thấy tài khoản.",
            )
        if user.provider != AuthProvider.LOCAL or not user.password_hash:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Tài khoản đăng nhập qua Google/Facebook không sử dụng mật khẩu cục bộ.",
            )
        if not verify_password(current_password, user.password_hash):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Mật khẩu hiện tại không đúng.",
            )
        if current_password == new_password:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Mật khẩu mới không được trùng với mật khẩu hiện tại.",
            )
        await self.user_repo.update(user, {"password_hash": get_password_hash(new_password)})

    async def authenticate_oauth(self, oauth_info: OAuthUserInfo) -> User:
        normalized_email = _normalize_email(oauth_info.email)
        user = await self.user_repo.get_by_email(normalized_email)
        if user is not None:
            if user.provider != oauth_info.provider:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Email này đã được đăng ký bằng phương thức đăng nhập khác.",
                )
            if not user.avatar_url and oauth_info.avatar_url:
                return await self.user_repo.update(user, {"avatar_url": oauth_info.avatar_url})
            return user

        new_user = User(
            email=normalized_email,
            password_hash=None,
            full_name=oauth_info.full_name,
            avatar_url=oauth_info.avatar_url,
            provider=oauth_info.provider,
            role=SystemRole.USER,
        )
        return await self.user_repo.create(new_user)