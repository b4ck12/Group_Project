import re
from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator, field_validator
from typing import Any, Dict, List, Optional
from datetime import datetime
from app.models.enums import SystemRole, AuthProvider

_OTP_6_DIGIT_RE = re.compile(r"^\d{6}$")


def _validate_otp_code(value: str) -> str:
    cleaned = re.sub(r"\s+", "", value or "")
    if not _OTP_6_DIGIT_RE.match(cleaned):
        raise ValueError("Mã xác minh phải gồm đúng 6 chữ số.")
    return cleaned

class UserBase(BaseModel):
    email: EmailStr
    full_name: str
    avatar_url: Optional[str] = None
    dietary_preferences: Optional[Dict[str, Any]] = None
    role: SystemRole = SystemRole.USER

class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128, description="Password must be 8-128 characters")
    full_name: str = Field(...,min_length=1, max_length=255)
    avatar_url: Optional[str] = None
    dietary_preferences: Optional[Dict[str, Any]] = None

    model_config = ConfigDict(extra="forbid")

class LoginRequest(BaseModel):
    email: EmailStr
    password: str

    model_config = ConfigDict(extra="forbid")

class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str = ""
    token_type: str = "bearer"

class ForgotPasswordRequest(BaseModel):
    email: EmailStr

    model_config = ConfigDict(extra="forbid")


class VerifyEmailOtpRequest(BaseModel):
    email: EmailStr
    otp_code: str = Field(..., min_length=6, max_length=12, description="6-digit email verification OTP")

    model_config = ConfigDict(extra="forbid")

    @field_validator("otp_code")
    @classmethod
    def validate_otp(cls, value: str) -> str:
        return _validate_otp_code(value)


class ResendEmailOtpRequest(BaseModel):
    email: EmailStr

    model_config = ConfigDict(extra="forbid")


class VerifyResetOtpRequest(BaseModel):
    email: EmailStr
    otp_code: str = Field(..., min_length=6, max_length=12, description="6-digit password reset OTP")

    model_config = ConfigDict(extra="forbid")

    @field_validator("otp_code")
    @classmethod
    def validate_otp(cls, value: str) -> str:
        return _validate_otp_code(value)


class VerifyResetOtpResponse(BaseModel):
    valid: bool = True
    reset_token: str
    message: str


class ResetPasswordRequest(BaseModel):
    token: str = Field(...,min_length=1, description="One-time password reset token")
    new_password: str = Field(..., min_length=8, max_length=128, description="New password must be 8-128 characters")

    model_config = ConfigDict(extra="forbid")

    @field_validator("token")
    @classmethod
    def validate_token_not_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Token must not be blank")
        return cleaned

class GoogleLoginRequest(BaseModel):
    code: Optional[str] = None
    id_token: Optional[str] = None

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def validate_credential_present(self) -> "GoogleLoginRequest":
        has_code = bool(self.code and self.code.strip())
        has_id_token = bool(self.id_token and self.id_token.strip())
        if not has_code and not has_id_token:
            raise ValueError("Provide either 'code' or 'id_token' for google login.")
        return self

class FacebookLoginRequest(BaseModel):
    access_token: str = Field(...,min_length=1)

    model_config = ConfigDict(extra="forbid")
    @field_validator("access_token")
    @classmethod
    def validate_access_token_not_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Facebook access_token must not be blank")
        return cleaned

class UserProfileUpdate(BaseModel):
    full_name: Optional[str] = None
    avatar_url: Optional[str] = None
    dietary_preferences: Optional[Dict[str, Any]] = None
    app_settings: Optional[Dict[str, Any]] = None
    bio: Optional[str] = Field(None, max_length=600)
    quote: Optional[str] = Field(None, max_length=220)
    cover_url: Optional[str] = None
    interests: Optional[List[str]] = None
    photos: Optional[List[str]] = None

    model_config = ConfigDict(extra="forbid")


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=8, max_length=128)

    model_config = ConfigDict(extra="forbid")


class UserPostCreate(BaseModel):
    content: str = Field(..., min_length=1, max_length=2000)
    image_url: Optional[str] = None
    location: Optional[str] = Field(None, max_length=200)

    model_config = ConfigDict(extra="forbid")


class UserPostResponse(BaseModel):
    id: str
    user_id: str
    author_name: str
    author_avatar: Optional[str] = None
    content: str
    image_url: Optional[str] = None
    location: Optional[str] = None
    likes: List[str] = Field(default_factory=list)
    created_at: datetime


class UserResponse(BaseModel):
    id: str
    email: EmailStr
    full_name: str
    avatar_url: Optional[str] = None
    dietary_preferences: Optional[Dict[str, Any]] = None
    app_settings: Optional[Dict[str, Any]] = None
    bio: Optional[str] = None
    quote: Optional[str] = None
    cover_url: Optional[str] = None
    interests: List[str] = Field(default_factory=list)
    photos: List[str] = Field(default_factory=list)
    role: SystemRole
    provider: AuthProvider = AuthProvider.LOCAL
    is_email_verified: bool = True
    created_at: datetime
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)

    @model_validator(mode="before")
    @classmethod
    def extract_profile_bucket(cls, data: Any) -> Any:
        if hasattr(data, "dietary_preferences"):
            prefs = data.dietary_preferences if isinstance(data.dietary_preferences, dict) else {}
            raw_verified = getattr(data, "is_email_verified", None)
            return {
                "id": data.id,
                "email": data.email,
                "full_name": data.full_name,
                "avatar_url": data.avatar_url,
                "dietary_preferences": data.dietary_preferences,
                "app_settings": data.app_settings,
                "bio": prefs.get("bio"),
                "quote": prefs.get("quote"),
                "cover_url": prefs.get("cover_url"),
                "interests": list(prefs.get("interests") or []),
                "photos": list(prefs.get("photos") or []),
                "role": data.role,
                "provider": data.provider,
                "is_email_verified": True if raw_verified is None else bool(raw_verified),
                "created_at": data.created_at,
                "updated_at": data.updated_at,
            }
        return data


class PublicUserProfileResponse(BaseModel):
    id: str
    friend_code: str
    full_name: str
    email: str
    avatar_url: Optional[str] = None
    cover_url: Optional[str] = None
    bio: Optional[str] = None
    quote: Optional[str] = None
    interests: List[str] = Field(default_factory=list)
    dietary_tags: List[str] = Field(default_factory=list)
    photos: List[str] = Field(default_factory=list)
    posts: List[UserPostResponse] = Field(default_factory=list)
    friendship_status: str = "none"
    friend_count: int = 0
    trips_count: int = 0
