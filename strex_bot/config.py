"""Application configuration loaded from environment variables / .env file."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration. All values come from env vars or a `.env` file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    bot_token: str = Field(..., min_length=10, description="Telegram bot token from BotFather.")
    fernet_key: str = Field(
        ...,
        min_length=44,
        description="Fernet encryption key used to encrypt Strex credentials at rest.",
    )

    database_path: Path = Field(default=Path("data/strex_bot.db"))
    admin_ids: list[int] = Field(default_factory=list)

    auto_poll_otps: bool = Field(
        default=False,
        description=(
            "If true, a background task polls Strex every poll_interval_seconds "
            "and auto-pushes new OTPs to users. If false (default), users tap "
            "the 🔄 Check OTP button on demand."
        ),
    )
    poll_interval_seconds: float = Field(default=5.0, gt=0.5, le=60.0)
    token_refresh_lead_seconds: int = Field(default=600, ge=60, le=3600)
    number_active_ttl_seconds: int = Field(default=1200, ge=60, le=7200)

    strex_base_url: str = Field(default="https://stexsms.com")
    log_level: str = Field(default="INFO")

    @field_validator("admin_ids", mode="before")
    @classmethod
    def _split_admins(cls, v: object) -> object:
        if isinstance(v, str):
            if not v.strip():
                return []
            return [int(x.strip()) for x in v.split(",") if x.strip()]
        return v

    @field_validator("strex_base_url")
    @classmethod
    def _strip_slash(cls, v: str) -> str:
        return v.rstrip("/")


def load_settings() -> Settings:
    """Load settings; raises a friendly error if required vars are missing."""
    return Settings()  # type: ignore[call-arg]
