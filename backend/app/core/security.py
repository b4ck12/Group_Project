from datetime import datetime, timedelta, timezone
from typing import Any, Optional
import jwt
from passlib.context import CryptContext
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import MIN_JWT_SECRET_LENGTH, settings
from app.core.database import get_db
from app.models.user import User
from app.repositories.user_repository import UserRepository

MIN_BCRYPT_ROUNDS = 10
BCRYPT_ROUNDS = 12
ALLOWED_JWT_ALGORITHMS = frozenset({"HS256", "HS384", "HS512"})

if BCRYPT_ROUNDS < MIN_BCRYPT_ROUNDS:
    raise RuntimeError(
        f"BCRYPT_ROUNDS phải >= {MIN_BCRYPT_ROUNDS} theo Security Guidelines (hiện tại: {BCRYPT_ROUNDS})."
    )

# Thiết lập bcrypt với rounds/cost = 12 (>= 10) theo Security Guidelines
pwd_context = CryptContext(
    schemes=["bcrypt"],
    deprecated="auto",
    bcrypt__rounds=BCRYPT_ROUNDS,
)
# OAuth2 đọc token từ Header Authorization: Bearer
oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl=f"{settings.API_V1_STR}/auth/login",
    auto_error=False,
)


def get_bcrypt_cost(hashed_password: str) -> int:
    """Trích xuất cost factor (rounds) từ chuỗi hash bcrypt chuẩn ($2a$/$2b$/$2y$)."""
    parts = hashed_password.split("$")
    if len(parts) < 4 or parts[1] not in {"2a", "2b", "2y"}:
        raise ValueError("Chuỗi hash không đúng định dạng bcrypt hợp lệ.")
    return int(parts[2])


def validate_jwt_secret(secret_key: str) -> str:
    """Đảm bảo JWT secret tồn tại và có độ dài tối thiểu 32 ký tự."""
    secret = (secret_key or "").strip()
    if len(secret) < MIN_JWT_SECRET_LENGTH:
        raise ValueError(f"JWT SECRET_KEY phải có độ dài tối thiểu {MIN_JWT_SECRET_LENGTH} ký tự.")
    return secret


def _get_jwt_algorithm() -> str:
    """Chặn thuật toán JWT không an toàn (VD: 'none')."""
    if settings.ALGORITHM not in ALLOWED_JWT_ALGORITHMS:
        raise ValueError(f"Thuật toán JWT không được hỗ trợ: {settings.ALGORITHM}")
    return settings.ALGORITHM


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Xác thực mật khẩu người dùng đối chiếu với chuỗi băm."""
    return pwd_context.verify(plain_password, hashed_password)


def get_password_hash(password: str) -> str:
    """Tạo hash bcrypt bảo mật từ mật khẩu."""
    return pwd_context.hash(password)


def create_access_token(subject: str | Any, expires_delta: Optional[timedelta] = None) -> str:
    """Tạo JWT Access Token thời hạn 15p"""
    secret = validate_jwt_secret(settings.SECRET_KEY)
    algorithm = _get_jwt_algorithm()
    now = datetime.now(timezone.utc)
    expire = now + (expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES))
    to_encode = {
        "sub": str(subject),
        "iat": now,
        "exp": expire,
        "type": "access",
    }
    return jwt.encode(to_encode, secret, algorithm=algorithm)


def create_refresh_token(subject: str | Any) -> str:
    """Tạo JWT Refresh Token thời hạn 7 ngày"""
    secret = validate_jwt_secret(settings.SECRET_KEY)
    algorithm = _get_jwt_algorithm()
    now = datetime.now(timezone.utc)
    expire = now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
    to_encode = {
        "sub": str(subject),
        "iat": now,
        "exp": expire,
        "type": "refresh",
    }
    return jwt.encode(to_encode, secret, algorithm=algorithm)


def decode_token(token: str) -> dict:
    """Giải mã và kiểm tra hạn sử dụng của JWT Token"""
    secret = validate_jwt_secret(settings.SECRET_KEY)
    algorithm = _get_jwt_algorithm()
    try:
        payload = jwt.decode(token, secret, algorithms=[algorithm])
        return payload
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token đã hết hạn",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except jwt.PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token không hợp lệ",
            headers={"WWW-Authenticate": "Bearer"},
        )


async def get_current_user(
    token: Optional[str] = Depends(oauth2_scheme), db: AsyncSession = Depends(get_db)
) -> User:
    """Dependency xác thực Access Token từ Header Authorization: Bearer <token>"""
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Chưa đăng nhập hoặc thiếu token xác thực",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = decode_token(token)
    user_id: str = payload.get("sub")
    token_type: str = payload.get("type")

    if user_id is None or token_type != "access":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token không hợp lệ",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_repo = UserRepository(db)
    user = await user_repo.get_by_id(user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy người dùng",
        )
    return user
