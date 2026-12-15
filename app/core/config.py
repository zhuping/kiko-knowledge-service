from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="KIKO_KNOWLEDGE_", env_file=".env", extra="ignore"
    )

    environment: str = "development"
    database_url: str = "sqlite:///./kiko_knowledge.db"
    local_admin_enabled: bool = True
    admin_username: str = ""
    admin_password: str = ""
    admin_session_max_age_seconds: int = 7 * 24 * 60 * 60
    admin_login_attempt_limit: int = 5
    admin_login_window_seconds: int = 300
    api_hmac_window_seconds: int = 300
    api_rate_limit_per_minute: int = 1000
    api_secret_key: str = ""
    paddleocr_api_base_url: str = "https://paddleocr.aistudio-app.com/api/v2/ocr/jobs"
    paddleocr_access_token: str = Field(
        default="",
        validation_alias=AliasChoices(
            "KIKO_KNOWLEDGE_PADDLEOCR_ACCESS_TOKEN",
            "KIKO_PADDLEOCR_ACCESS_TOKEN",
        ),
    )
    paddleocr_model: str = "PaddleOCR-VL-1.6"
    paddleocr_request_timeout_seconds: int = 30
    paddleocr_poll_timeout_seconds: int = 120
    paddleocr_poll_interval_seconds: float = 3
    ocr_max_image_bytes: int = 10 * 1024 * 1024
    classifier_base_url: str = "https://api.deepseek.com"
    classifier_api_key: str = ""
    classifier_model: str = "deepseek-chat"
    classifier_timeout_seconds: int = 30
