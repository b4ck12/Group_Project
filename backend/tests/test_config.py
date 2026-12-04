from app.core.config import Settings


def test_redis_settings_default():
    settings = Settings()
    assert settings.REDIS_URL.startswith("redis://") or settings.REDIS_URL.startswith("rediss://")
    assert settings.HTTP_CLIENT_TIMEOUT == 10.0
    assert settings.CACHE_DEFAULT_TTL == 86400


def test_places_and_circuit_breaker_settings_default():
    s = Settings()
    assert s.PLACES_API_TIMEOUT == 2.5
    assert s.CIRCUIT_BREAKER_FAIL_MAX == 3
    assert s.CIRCUIT_BREAKER_RESET_TIMEOUT == 60
    assert s.GOOGLE_PLACES_BASE_URL == "https://places.googleapis.com/v1"


def test_weather_settings_default():
    s = Settings()
    assert s.OPENWEATHER_BASE_URL == "https://api.openweathermap.org/data/2.5"
    assert s.OPEN_METEO_BASE_URL == "https://api.open-meteo.com/v1"
    assert s.WEATHER_API_TIMEOUT == 3.0
    assert s.WEATHER_CACHE_TTL == 10800


def test_currency_settings_default():
    s = Settings()
    assert s.EXCHANGE_RATE_API_BASE_URL == "https://v6.exchangerate-api.com/v6"
    assert s.EXCHANGE_RATE_OPEN_BASE_URL == "https://open.er-api.com/v6"
    assert s.CURRENCY_API_TIMEOUT == 3.0
    assert s.CURRENCY_CACHE_TTL == 43200


def test_ai_provider_settings_default():
    s = Settings(_env_file=None)
    assert s.DEEPSEEK_BASE_URL == "https://api.deepseek.com/v1"
    assert s.GEMINI_BASE_URL == "https://generativelanguage.googleapis.com/v1beta/openai/"
    assert s.OPENAI_MODEL_FALLBACK == "gpt-4o"
    assert s.GEMINI_MODEL_FALLBACK == "gemini-1.5-pro"
    assert s.AI_MAX_STEPS_PER_SESSION == 15
    assert s.AI_REQUEST_TIMEOUT == 30.0


def test_gmaps_web_settings_default():
    s = Settings(_env_file=None)
    assert s.GMAPS_WEB_ENABLED is True
    assert s.GMAPS_WEB_HL == "vi"
    assert s.GMAPS_WEB_GL == "vn"
    assert s.GMAPS_WEB_TIMEOUT == 8.0
    assert s.GMAPS_GOOGLE_COOKIES == ""
    assert s.ROUTES_CACHE_TTL == 1800
    assert s.REVIEWS_CACHE_TTL == 21600


def test_osm_settings_default():
    s = Settings(_env_file=None)
    assert s.OSM_NOMINATIM_BASE_URL == "https://nominatim.openstreetmap.org"
    assert s.OSM_API_TIMEOUT == 2.5
    assert s.OSM_USER_AGENT == "TripMateAI/1.0"
