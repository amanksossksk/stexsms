"""Application configuration loaded from environment variables / .env file."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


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
    # NoDecode keeps pydantic-settings from JSON-decoding the env value;
    # our `_split_admins` validator parses the raw "1,2,3" string instead.
    admin_ids: Annotated[list[int], NoDecode] = Field(default_factory=list)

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

    # ---------------- Range Alerter ----------------
    range_alerter_enabled: bool = Field(
        default=False,
        description=(
            "If true, the bot logs in as a service account, polls the global "
            "/mapi/v1/mdashboard/console/info feed, and forwards new SMS to "
            "RANGE_ALERTER_CHAT_ID. Independent of per-user OTP forwarding."
        ),
    )
    range_alerter_email: str = Field(default="")
    range_alerter_password: str = Field(default="")
    range_alerter_chat_id: int = Field(default=0)
    range_alerter_interval_seconds: float = Field(default=2.0, ge=1.0, le=600.0)
    range_alerter_max_per_poll: int = Field(default=10, ge=1, le=50)
    # NoDecode: parse the raw "WhatsApp,FACEBOOK" CSV in our validator instead of
    # letting pydantic-settings try (and fail) to JSON-decode it first.
    range_alerter_filter_apps: Annotated[list[str], NoDecode] = Field(default_factory=list)
    range_alerter_filter_countries: Annotated[list[str], NoDecode] = Field(default_factory=list)
    range_alerter_filter_carriers: Annotated[list[str], NoDecode] = Field(default_factory=list)
    range_alerter_state_path: Path = Field(default=Path("data/range_alerter_state.json"))

    # ---------------- Keep-Alive web server ----------------
    keep_alive_enabled: bool = Field(
        default=False,
        description=(
            "If true, the bot also serves a tiny aiohttp HTTP server that "
            "responds 'Alive' on /. Useful for Render / Replit / Fly.io free "
            "tiers that spin down on idle — point UptimeRobot at the public URL."
        ),
    )
    # Render injects PORT into the env at runtime; we honour it by reading
    # PORT in load_settings() if KEEP_ALIVE_PORT isn't explicitly set.
    keep_alive_port: int = Field(default=8080, ge=1, le=65535)
    keep_alive_host: str = Field(default="0.0.0.0")

    @field_validator("admin_ids", mode="before")
    @classmethod
    def _split_admins(cls, v: object) -> object:
        if isinstance(v, str):
            if not v.strip():
                return []
            return [int(x.strip()) for x in v.split(",") if x.strip()]
        return v

    @field_validator(
        "range_alerter_filter_apps",
        "range_alerter_filter_countries",
        "range_alerter_filter_carriers",
        mode="before",
    )
    @classmethod
    def _split_csv(cls, v: object) -> object:
        if isinstance(v, str):
            if not v.strip():
                return []
            return [x.strip() for x in v.split(",") if x.strip()]
        return v

    @field_validator("strex_base_url")
    @classmethod
    def _strip_slash(cls, v: str) -> str:
        return v.rstrip("/")


def load_settings() -> Settings:
    """Load settings; raises a friendly error if required vars are missing.

    Render (and most PaaS platforms) inject ``PORT`` at runtime to tell the
    process which port to bind. If the user hasn't pinned ``KEEP_ALIVE_PORT``
    explicitly, fall back to ``PORT`` so the keep-alive server actually binds
    where the platform expects it.
    """
    import os

    settings = Settings()  # type: ignore[call-arg]
    if (
        "KEEP_ALIVE_PORT" not in os.environ
        and "keep_alive_port" not in os.environ
        and (port := os.environ.get("PORT"))
    ):
        try:
            settings = settings.model_copy(update={"keep_alive_port": int(port)})
        except ValueError:
            pass
    return settings
