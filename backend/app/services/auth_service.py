import hashlib
import logging
import secrets
from typing import Any, Dict, Optional

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.oauth import OAuthUserInfo
from app.core.security import get_password_hash, verify_password
from app.models.enums import AuthProvider, SystemRole
from app.models.user import User
from app.repositories.user_repository import UserRepository
from app.schemas.user import LoginRequest, ResetPasswordRequest, UserCreate
from app.services.cache_service import BaseCache, get_default_cache
from app.services.email_service import EmailService

logger = logging.getLogger(__name__)

PASSWORD_RESET_TTL_SECONDS = 900  # 15 phút
EMAIL_VERIFY_TTL_SECONDS = 900  # 15 phút
OTP_RESEND_COOLDOWN_SECONDS = 60  # 60 giây chống spam gửi lại mã
OTP_MAX_ATTEMPTS = 5

PASSWORD_RESET_KEY_PREFIX = "pwd_reset"
PASSWORD_RESET_OTP_KEY_PREFIX = "pwd_reset_otp"
PASSWORD_RESET_USER_EMAIL_PREFIX = "pwd_reset_user_email"
EMAIL_VERIFY_OTP_KEY_PREFIX = "email_verify_otp"
EMAIL_VERIFY_COOLDOWN_KEY_PREFIX = "email_verify_cooldown"


def _hash_secret_code(raw_value: str) -> str:
    return hashlib.sha256(raw_value.encode("utf-8")).hexdigest()


# Backward-compatible alias
_hash_reset_token = _hash_secret_code


def _generate_6_digit_otp() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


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

    async def _issue_and_send_email_verification_otp(
        self,
        user: User,
        *,
        respect_cooldown: bool = False,
    ) -> bool:
        normalized_email = _normalize_email(user.email)
        cooldown_key = f"{EMAIL_VERIFY_COOLDOWN_KEY_PREFIX}:{normalized_email}"
        if respect_cooldown and await self.cache.exists(cooldown_key):
            return False

        otp_code = _generate_6_digit_otp()
        otp_key = f"{EMAIL_VERIFY_OTP_KEY_PREFIX}:{normalized_email}"
        saved = await self.cache.set(
            otp_key,
            {
                "user_id": user.id,
                "otp_hash": _hash_secret_code(otp_code),
                "attempts": 0,
            },
            ttl=EMAIL_VERIFY_TTL_SECONDS,
        )
        if not saved:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Dịch vụ xác minh email tạm thời không khả dụng, vui lòng thử lại sau.",
            )
        await self.cache.set(cooldown_key, 1, ttl=OTP_RESEND_COOLDOWN_SECONDS)

        sent = await self.email_service.send_email_verification_code(
            to_email=user.email,
            full_name=user.full_name,
            otp_code=otp_code,
        )
        if not sent and settings.ENVIRONMENT != "production":
            logger.info("[DEV EMAIL VERIFICATION OTP] %s -> %s", user.email, otp_code)
        return sent

    async def register(self, user_in: UserCreate) -> User:
        normalized_email = _normalize_email(user_in.email)
        existing_user = await self.user_repo.get_by_email(normalized_email)
        if existing_user is not None:
            if (
                existing_user.provider == AuthProvider.LOCAL
                and existing_user.is_email_verified is False
            ):
                updated_pending = await self.user_repo.update(
                    existing_user,
                    {
                        "password_hash": get_password_hash(user_in.password),
                        "full_name": user_in.full_name,
                        "avatar_url": user_in.avatar_url,
                        "dietary_preferences": user_in.dietary_preferences,
                    },
                )
                await self._issue_and_send_email_verification_otp(updated_pending)
                return updated_pending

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
            is_email_verified=False,
            provider=AuthProvider.LOCAL,
            role=SystemRole.USER,
        )
        created_user = await self.user_repo.create(new_user)
        await self._issue_and_send_email_verification_otp(created_user)
        return created_user

    async def verify_email_otp(self, email: str, otp_code: str) -> User:
        normalized_email = _normalize_email(email)
        otp_key = f"{EMAIL_VERIFY_OTP_KEY_PREFIX}:{normalized_email}"
        record = await self.cache.get(otp_key)
        if not isinstance(record, dict) or not record.get("otp_hash"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Mã xác minh email không hợp lệ hoặc đã hết hạn.",
            )

        attempts = int(record.get("attempts") or 0)
        expected_hash = str(record["otp_hash"])
        actual_hash = _hash_secret_code(otp_code.strip())

        if not secrets.compare_digest(actual_hash, expected_hash):
            attempts += 1
            if attempts >= OTP_MAX_ATTEMPTS:
                await self.cache.delete(otp_key)
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Bạn đã nhập sai mã xác minh quá 5 lần. Vui lòng bấm Gửi lại mã mới.",
                )
            record["attempts"] = attempts
            await self.cache.set(otp_key, record, ttl=EMAIL_VERIFY_TTL_SECONDS)
            remaining = OTP_MAX_ATTEMPTS - attempts
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Mã xác minh không đúng (còn {remaining} lần thử).",
            )

        await self.cache.delete(otp_key)
        await self.cache.delete(f"{EMAIL_VERIFY_COOLDOWN_KEY_PREFIX}:{normalized_email}")

        user = await self.user_repo.get_by_email(normalized_email)
        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Không tìm thấy tài khoản.",
            )
        if user.is_email_verified is not True:
            user = await self.user_repo.update(user, {"is_email_verified": True})
        return user

    async def resend_verification_otp(self, email: str) -> str:
        generic_msg = "Nếu tài khoản đang chờ xác minh, mã xác minh mới đã được gửi tới email."
        normalized_email = _normalize_email(email)
        user = await self.user_repo.get_by_email(normalized_email)
        if (
            not user
            or user.provider != AuthProvider.LOCAL
            or user.is_email_verified is not False
        ):
            return generic_msg

        cooldown_key = f"{EMAIL_VERIFY_COOLDOWN_KEY_PREFIX}:{normalized_email}"
        if await self.cache.exists(cooldown_key):
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Vui lòng đợi 60 giây trước khi yêu cầu gửi lại mã xác minh.",
            )

        await self._issue_and_send_email_verification_otp(user, respect_cooldown=False)
        return "Đã gửi lại mã xác minh 6 chữ số tới email của bạn."

    async def authenticate_user(self, login_data: LoginRequest) -> User:
        """Xác thực login (tìm user theo email, so password thô với hash, kiểm tra xác minh email)."""
        normalized_email = _normalize_email(login_data.email)
        user = await self.user_repo.get_by_email(normalized_email)

        if (
            not user
            or not user.password_hash
            or not verify_password(login_data.password, user.password_hash)
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Email hoặc mật khẩu không đúng",
            )

        if user.provider == AuthProvider.LOCAL and user.is_email_verified is False:
            await self._issue_and_send_email_verification_otp(user, respect_cooldown=True)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Tài khoản chưa xác minh email. Mã xác minh 6 chữ số đã được gửi tới hộp thư của bạn.",
            )

        return user

    async def request_password_reset(self, email: str) -> str:
        generic_msg = "Nếu email tồn tại trong hệ thống, liên kết đã được gửi."
        normalized_email = _normalize_email(email)
        user = await self.user_repo.get_by_email(normalized_email)
        if not user or user.provider != AuthProvider.LOCAL:
            return generic_msg

        raw_token = secrets.token_urlsafe(32)
        otp_code = _generate_6_digit_otp()
        token_hash = _hash_secret_code(raw_token)
        cache_key = f"{PASSWORD_RESET_KEY_PREFIX}:{token_hash}"

        saved = await self.cache.set(cache_key, user.id, ttl=PASSWORD_RESET_TTL_SECONDS)
        if not saved:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Dịch vụ đặt lại mật khẩu tạm thời không khả dụng, vui lòng thử lại sau.",
            )

        # Xóa token link cũ nếu user bấm gửi lại mã để đảm bảo chỉ mã/link mới nhất có hiệu lực
        otp_key = f"{PASSWORD_RESET_OTP_KEY_PREFIX}:{normalized_email}"
        prev_record = await self.cache.get(otp_key)
        if isinstance(prev_record, dict) and prev_record.get("token_hash"):
            prev_hash = str(prev_record["token_hash"])
            if prev_hash != token_hash:
                await self.cache.delete(f"{PASSWORD_RESET_KEY_PREFIX}:{prev_hash}")

        await self.cache.set(
            otp_key,
            {
                "user_id": user.id,
                "otp_hash": _hash_secret_code(otp_code),
                "token_hash": token_hash,
                "attempts": 0,
            },
            ttl=PASSWORD_RESET_TTL_SECONDS,
        )
        await self.cache.set(
            f"{PASSWORD_RESET_USER_EMAIL_PREFIX}:{user.id}",
            normalized_email,
            ttl=PASSWORD_RESET_TTL_SECONDS,
        )

        email_sent = await self.email_service.send_password_reset_email(
            user.email,
            raw_token,
            otp_code=otp_code,
        )
        if not email_sent and settings.ENVIRONMENT != "production":
            reset_url = f"{settings.FRONTEND_URL.rstrip('/')}/reset-password?token={raw_token}"
            logger.info(
                "[DEV PASSWORD RESET] %s | OTP=%s | URL=%s",
                user.email,
                otp_code,
                reset_url,
            )
        return generic_msg

    async def verify_password_reset_otp(self, email: str, otp_code: str) -> str:
        """Kiểm tra mã OTP khôi phục 6 số (tối đa 5 lần thử) và cấp token 1 lần để đặt mật khẩu mới."""
        normalized_email = _normalize_email(email)
        otp_key = f"{PASSWORD_RESET_OTP_KEY_PREFIX}:{normalized_email}"
        record = await self.cache.get(otp_key)
        if not isinstance(record, dict) or not record.get("otp_hash") or not record.get("user_id"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Mã xác minh không hợp lệ hoặc đã hết hạn.",
            )

        attempts = int(record.get("attempts") or 0)
        expected_hash = str(record["otp_hash"])
        actual_hash = _hash_secret_code(otp_code.strip())

        if not secrets.compare_digest(actual_hash, expected_hash):
            attempts += 1
            if attempts >= OTP_MAX_ATTEMPTS:
                if record.get("token_hash"):
                    await self.cache.delete(f"{PASSWORD_RESET_KEY_PREFIX}:{record['token_hash']}")
                await self.cache.delete(otp_key)
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Bạn đã nhập sai mã quá 5 lần. Vui lòng yêu cầu gửi mã khôi phục mới.",
                )
            record["attempts"] = attempts
            await self.cache.set(otp_key, record, ttl=PASSWORD_RESET_TTL_SECONDS)
            remaining = OTP_MAX_ATTEMPTS - attempts
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Mã xác minh không đúng (còn {remaining} lần thử).",
            )

        # OTP hợp lệ: thu hồi OTP và link token cũ, cấp token 1 lần để bước cuối đặt mật khẩu mới
        user_id = str(record["user_id"])
        if record.get("token_hash"):
            await self.cache.delete(f"{PASSWORD_RESET_KEY_PREFIX}:{record['token_hash']}")
        await self.cache.delete(otp_key)

        verified_token = secrets.token_urlsafe(32)
        verified_key = f"{PASSWORD_RESET_KEY_PREFIX}:{_hash_secret_code(verified_token)}"
        saved = await self.cache.set(verified_key, user_id, ttl=PASSWORD_RESET_TTL_SECONDS)
        if not saved:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Dịch vụ đặt lại mật khẩu tạm thời không khả dụng, vui lòng thử lại sau.",
            )
        return verified_token

    async def reset_password(self, payload: ResetPasswordRequest) -> None:
        cache_key = f"{PASSWORD_RESET_KEY_PREFIX}:{_hash_secret_code(payload.token)}"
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

        # Thu hồi luôn mã OTP song hành (nếu user đi qua link trong email)
        mapped_email = await self.cache.get(f"{PASSWORD_RESET_USER_EMAIL_PREFIX}:{user_id}")
        if isinstance(mapped_email, str) and mapped_email:
            await self.cache.delete(f"{PASSWORD_RESET_OTP_KEY_PREFIX}:{mapped_email}")
            await self.cache.delete(f"{PASSWORD_RESET_USER_EMAIL_PREFIX}:{user_id}")

        user = await self.user_repo.get_by_id(str(user_id))
        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Không tìm thấy user",
            )

        updates: Dict[str, Any] = {"password_hash": get_password_hash(payload.new_password)}
        if getattr(user, "is_email_verified", None) is False:
            updates["is_email_verified"] = True
        await self.user_repo.update(user, updates)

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
            is_email_verified=True,
            provider=oauth_info.provider,
            role=SystemRole.USER,
        )
        return await self.user_repo.create(new_user)
