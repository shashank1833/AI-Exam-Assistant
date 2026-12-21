"""Centralized application configuration.

All secrets and tunable parameters come from environment variables
(optionally loaded from a ``.env`` file in the backend directory).
Nothing sensitive is hard-coded.
"""
from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    APP_NAME: str = "AI Exam Assistant"
    APP_VERSION: str = "1.0.0"
    API_PREFIX: str = "/api"
    ENVIRONMENT: str = "development"
    LOG_LEVEL: str = "INFO"

    # Database
    DATABASE_URL: str = "sqlite:///./data/exam_assistant.db"

    # Security
    SECRET_KEY: str = "dev-secret-key-change-me-in-production"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440
    SECRETS_DIR: str = "secrets"
    FERNET_KEY: str = ""
    FERNET_KEY_FILE: str = "data/fernet.key"
    CORS_ORIGINS: str = "http://localhost:5173,http://localhost:3000"
    ENABLE_SECURITY_HEADERS: bool = True
    STRICT_TRANSPORT_SECURITY: bool = True
    MAX_REQUEST_BODY_BYTES: int = 25_000_000  # 25 MB

    # Rate limiting
    RATE_LIMIT_ENABLED: bool = True
    TRUST_PROXY_HEADERS: bool = False  # Only trust X-Forwarded-For behind a verified reverse proxy
    RATE_LIMIT_DEFAULT_PER_MINUTE: int = 300
    RATE_LIMIT_LOGIN_PER_MINUTE: int = 5
    RATE_LIMIT_REGISTER_PER_MINUTE: int = 3
    RATE_LIMIT_FRAMES_PER_MINUTE: int = 60
    RATE_LIMIT_ANSWERS_PER_MINUTE: int = 120

    # Bootstrap administrator (created on startup when the users table is empty)
    ADMIN_EMAIL: str = "admin@example.com"
    ADMIN_PASSWORD: str = "admin123"
    ADMIN_NAME: str = "Administrator"

    # AI / NLP
    EMBEDDING_BACKEND: str = "auto"  # auto | sentence-transformers | scikit
    EMBEDDING_MODEL: str = "sentence-transformers/all-MiniLM-L6-v2"
    # For the scikit-learn fallback, embed queries over sentence chunks.
    SBERT_FILE: str = ""  # optional path to a locally cached huggingface model dir

    # Evaluation weights (must sum to ~1.0). Configurable.
    SEMANTIC_WEIGHT: float = 0.60
    CONCEPT_WEIGHT: float = 0.25
    RELEVANCE_WEIGHT: float = 0.15
    RELEVANCE_MIN_ANSWER_CHARS: int = 20
    EVALUATION_CALIBRATION_CURVE: str = "smooth"  # linear | smooth | sigmoid
    EVALUATION_NEGATION_PENALTY: float = 0.50

    # Speech provider: google | mock
    SPEECH_PROVIDER: str = "google"
    SPEECH_LANGUAGE: str = "en-US"
    SPEECH_MAX_RECORD_SECONDS: int = 45
    SPEECH_MAX_UPLOAD_BYTES: int = 20_000_000
    SPEECH_RECORD_DEVICE: str = "default"

    # Monitoring / computer vision
    MONITORING_FPS: int = 2
    MONITORING_NO_FACE_GRACE_SECONDS: int = 10
    MONITORING_MULTI_FACE_GRACE_SECONDS: int = 5
    MONITORING_EVENT_COOLDOWN_SECONDS: int = 15
    FACE_DETECTOR_BACKEND: str = "auto"  # auto | dnn | yunet | haar
    FACE_CASCADE_PATH: str = ""  # empty -> use cv2 default haarcascade_frontalface_default
    FACE_MODEL_PATH: str = ""
    RECORDING_ENABLED: bool = False  # keep raw frames when True (privacy, default off)

    # Result / suspicious thresholds
    SUSPICIOUS_EVENT_THRESHOLD: int = 3  # attempts with >= N events are flagged

    # Limits
    MAX_ANSWER_CHARS: int = 20_000
    MAX_AUDIO_UPLOAD_BYTES: int = 20_000_000

    @field_validator("DATABASE_URL")
    @classmethod
    def normalize_database_url(cls, v: str) -> str:
        if v.startswith("sqlite:///") and "sqlite+pysqlite" not in v:
            return v
        return v

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT.lower() == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()


def reset_settings() -> None:
    """Clear the cached settings (used by tests)."""
    get_settings.cache_clear()