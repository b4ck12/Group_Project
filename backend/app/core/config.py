"""
Đọc toàn bộ biến môi trường từ file .env vào 1 object Settings duy nhất.
Dùng pydantic-settings để: (1) tự validate kiểu dữ liệu (VD PORT phải là int),
(2) báo lỗi ngay lúc khởi động nếu thiếu biến bắt buộc, thay vì lỗi ngầm lúc chạy.
"""

from functools import lru_cache
from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent.parent
MIN_JWT_SECRET_LENGTH = 32


class Settings(BaseSettings):
    # --- Server ---
    PROJECT_NAME: str = "Web Len Ke Hoach Nhom AI"
    PORT: int = 8000
    ENVIRONMENT: str = "development"
    API_V1_STR: str = "/api/v1"
    FRONTEND_URL: str = "http://localhost:5173"
    CORS_ORIGINS: str = ""  # Danh sách bổ sung phân tách bằng dấu phẩy
    ALLOWED_HOSTS: str = "localhost,127.0.0.1,testserver,test"

    # --- Database ---
    DATABASE_URL: str = ""
    DIRECT_URL: str = ""

    # --- Redis & Cache ---
    REDIS_URL: str = "redis://localhost:6379/0"
    HTTP_CLIENT_TIMEOUT: float = 10.0
    CACHE_DEFAULT_TTL: int = 86400  # 24 giờ cho POIs L2 Cache

    # --- Auth (JWT & OAuth2) ---
    SECRET_KEY: str = ""
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_CALLBACK_URL: str = ""
    FACEBOOK_APP_ID: str = ""
    FACEBOOK_APP_SECRET: str = ""

    # --- AI Agent / LLM Providers (Pure OpenAI SDK `AsyncOpenAI`, ADR-001) ---
    DEEPSEEK_API_KEY: str = ""
    DEEPSEEK_BASE_URL: str = "https://api.deepseek.com/v1"
    AI_MODEL_DEFAULT: str = "deepseek-chat"
    AI_MODEL_REASONING: str = "deepseek-reasoner"
    OPENAI_API_KEY: str = ""
    OPENAI_MODEL_FALLBACK: str = "gpt-4o"
    GOOGLE_API_KEY: str = ""
    GEMINI_BASE_URL: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    GEMINI_MODEL_FALLBACK: str = "gemini-1.5-pro"
    AI_MAX_TOKENS_PER_REQUEST: int = 4096
    AI_MAX_STEPS_PER_SESSION: int = 40
    AI_REQUEST_TIMEOUT: float = 30.0

    # --- External APIs & Circuit Breaker ---
    GOOGLE_PLACES_API_KEY: str = ""
    GOOGLE_PLACES_BASE_URL: str = "https://places.googleapis.com/v1"
    PLACES_API_TIMEOUT: float = 2.5
    GMAPS_WEB_ENABLED: bool = True
    GMAPS_WEB_HL: str = "vi"
    GMAPS_WEB_GL: str = "vn"
    GMAPS_WEB_TIMEOUT: float = 8.0
    GMAPS_GOOGLE_COOKIES: str = ""
    ROUTE_MATRIX_PROVIDER: str = "osrm"  # "osrm" (free default) or pluggable "google_routes"
    ROUTE_MATRIX_TIMEOUT: float = 3.5  # Fast fail-open timeout before Haversine fallback
    ROUTES_CACHE_TTL: int = 1800  # 30 phút cho chỉ đường giao thông thực tế
    REVIEWS_CACHE_TTL: int = 21600  # 6 giờ cho đánh giá địa điểm
    HOTEL_API_ENABLED: bool = True
    HOTEL_API_TIMEOUT: float = 10.0
    HOTEL_API_CACHE_TTL: int = 1200  # 20 phút cho giá & phòng trống khách sạn thực tế
    FLIGHT_API_ENABLED: bool = True
    FLIGHT_API_TIMEOUT: float = 10.0
    FLIGHT_API_CACHE_TTL: int = 1200  # 20 phút cho giá & lịch bay thực tế
    CIRCUIT_BREAKER_FAIL_MAX: int = 3
    CIRCUIT_BREAKER_RESET_TIMEOUT: int = 60
    MAPBOX_ACCESS_TOKEN: str = ""
    OSM_NOMINATIM_BASE_URL: str = "https://nominatim.openstreetmap.org"
    OSM_API_TIMEOUT: float = 2.5
    OSM_USER_AGENT: str = "TripMateAI/1.0"
    OPENWEATHER_API_KEY: str = ""
    OPENWEATHER_BASE_URL: str = "https://api.openweathermap.org/data/2.5"
    OPEN_METEO_BASE_URL: str = "https://api.open-meteo.com/v1"
    WEATHER_API_TIMEOUT: float = 3.0
    WEATHER_CACHE_TTL: int = 10800  # 3 giờ cho Weather L2 Cache (TASK-207)
    EXCHANGE_RATE_API_KEY: str = ""
    EXCHANGE_RATE_API_BASE_URL: str = "https://v6.exchangerate-api.com/v6"
    EXCHANGE_RATE_OPEN_BASE_URL: str = "https://open.er-api.com/v6"
    CURRENCY_API_TIMEOUT: float = 3.0
    CURRENCY_CACHE_TTL: int = 43200  # 12 giờ cho Currency L2 Cache (TASK-208)

    # --- Email & SMTP ---
    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    EMAILS_FROM_EMAIL: str = ""
    EMAILS_FROM_NAME: str = ""

    # --- Rate Limit ---
    RATE_LIMIT_AI_PER_MINUTE: int = 20
    RATE_LIMIT_AUTH_PER_MINUTE: int = 10

    # --- OpenTelemetry Distributed Tracing (TASK-412) ---
    OTEL_ENABLED: bool = True
    OTEL_SERVICE_NAME: str = "tripmate-gateway"
    OTEL_EXPORTER_OTLP_ENDPOINT: str = ""
    OTEL_EXPORTER_TIMEOUT_SECONDS: float = 2.0
    OTEL_CONSOLE_EXPORT: bool = False

    @property
    def cors_origins_list(self) -> list[str]:
        """Gộp FRONTEND_URL và CORS_ORIGINS thành danh sách origin sạch, chặn wildcard '*'."""
        raw_items = [self.FRONTEND_URL, *self.CORS_ORIGINS.split(",")]
        origins: list[str] = []
        for item in raw_items:
            origin = item.strip().rstrip("/")
            if origin and origin != "*" and origin not in origins:
                origins.append(origin)
        return origins

    @property
    def allowed_hosts_list(self) -> list[str]:
        """Danh sách Host hợp lệ cho TrustedHostMiddleware."""
        hosts = [h.strip() for h in self.ALLOWED_HOSTS.split(",") if h.strip()]
        return hosts or ["localhost", "127.0.0.1", "testserver", "test"]

    @model_validator(mode="after")
    def validate_jwt_secret_strength(self) -> "Settings":
        """Kiểm tra SECRET_KEY phải >= 32 ký tự (bắt buộc ở production/staging hoặc khi đã cấu hình)."""
        env_name = self.ENVIRONMENT.lower()
        secret = self.SECRET_KEY.strip()
        if secret and len(secret) < MIN_JWT_SECRET_LENGTH:
            raise ValueError(
                f"SECRET_KEY phải có độ dài tối thiểu {MIN_JWT_SECRET_LENGTH} ký tự "
                f"(hiện tại: {len(secret)})."
            )
        if env_name in {"production", "staging"} and len(secret) < MIN_JWT_SECRET_LENGTH:
            raise ValueError(
                f"Môi trường {env_name} bắt buộc SECRET_KEY tối thiểu "
                f"{MIN_JWT_SECRET_LENGTH} ký tự."
            )
        return self

    # Đọc từ file .env ở thư mục backend hoặc repo root, bỏ qua các biến VITE_* của frontend
    model_config = SettingsConfigDict(
        env_file=[str(BASE_DIR / ".env"), str(BASE_DIR.parent / ".env")],
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    """
    Cache lại 1 instance duy nhất — tránh đọc lại file .env mỗi lần gọi.
    Dùng: from app.core.config import get_settings; settings = get_settings()
    """
    return Settings()


settings = get_settings()
