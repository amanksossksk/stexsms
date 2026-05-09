"""Tests for Settings parsing — especially CSV env vars that aren't valid JSON.

Regression: pydantic-settings JSON-decodes `list[*]` env values *before* our
field validators get a chance to run, which makes "WhatsApp,FACEBOOK" crash.
We use `NoDecode` to opt those fields out and parse the raw string ourselves.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from strex_bot.config import Settings

# Fields we expect to support both empty and non-JSON CSV values from .env.
_CSV_KEYS = (
    "ADMIN_IDS",
    "RANGE_ALERTER_FILTER_APPS",
    "RANGE_ALERTER_FILTER_COUNTRIES",
    "RANGE_ALERTER_FILTER_CARRIERS",
)


@pytest.fixture
def isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Path]:
    """Move into a clean tmp dir with no .env, and clear potentially-set env vars.

    Several tests below want to provide their own values — we must scrub anything
    inherited from the host shell first, otherwise host-set vars override the test.
    """
    monkeypatch.chdir(tmp_path)
    # Wipe known fields so the test starts from a clean slate.
    for k in (
        "BOT_TOKEN",
        "FERNET_KEY",
        "DATABASE_PATH",
        "AUTO_POLL_OTPS",
        "RANGE_ALERTER_ENABLED",
        "RANGE_ALERTER_EMAIL",
        "RANGE_ALERTER_PASSWORD",
        "RANGE_ALERTER_CHAT_ID",
        *_CSV_KEYS,
    ):
        monkeypatch.delenv(k, raising=False)
    yield tmp_path


def _write_env(tmp: Path, contents: str) -> None:
    (tmp / ".env").write_text(contents, encoding="utf-8")


def test_settings_parses_non_json_csv_filter_apps(isolated_env: Path) -> None:
    """Regression: a comma list (not JSON) must parse cleanly."""
    _write_env(
        isolated_env,
        "BOT_TOKEN=1234567890:test\n"
        "FERNET_KEY=QUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUE=\n"
        "RANGE_ALERTER_FILTER_APPS=WhatsApp,FACEBOOK,Telegram\n",
    )
    s = Settings()  # type: ignore[call-arg]
    assert s.range_alerter_filter_apps == ["WhatsApp", "FACEBOOK", "Telegram"]


def test_settings_handles_blank_csv(isolated_env: Path) -> None:
    """Empty-string CSV values must result in an empty list (not a crash)."""
    _write_env(
        isolated_env,
        "BOT_TOKEN=1234567890:test\n"
        "FERNET_KEY=QUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUE=\n"
        "RANGE_ALERTER_FILTER_APPS=\n"
        "RANGE_ALERTER_FILTER_COUNTRIES=\n"
        "RANGE_ALERTER_FILTER_CARRIERS=\n"
        "ADMIN_IDS=\n",
    )
    s = Settings()  # type: ignore[call-arg]
    assert s.range_alerter_filter_apps == []
    assert s.range_alerter_filter_countries == []
    assert s.range_alerter_filter_carriers == []
    assert s.admin_ids == []


def test_settings_csv_strips_whitespace(isolated_env: Path) -> None:
    """Whitespace around commas must be tolerated."""
    _write_env(
        isolated_env,
        "BOT_TOKEN=1234567890:test\n"
        "FERNET_KEY=QUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUE=\n"
        "RANGE_ALERTER_FILTER_COUNTRIES= Cameroon , Sierra Leone , Nepal \n"
        "ADMIN_IDS= 100 , 200 \n",
    )
    s = Settings()  # type: ignore[call-arg]
    assert s.range_alerter_filter_countries == ["Cameroon", "Sierra Leone", "Nepal"]
    assert s.admin_ids == [100, 200]


def test_settings_full_range_alerter_config(isolated_env: Path) -> None:
    """End-to-end: a realistic .env with all RANGE_ALERTER_* vars set."""
    _write_env(
        isolated_env,
        "BOT_TOKEN=1234567890:test\n"
        "FERNET_KEY=QUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUE=\n"
        "RANGE_ALERTER_ENABLED=true\n"
        "RANGE_ALERTER_EMAIL=svc@example.com\n"
        "RANGE_ALERTER_PASSWORD=secret\n"
        "RANGE_ALERTER_CHAT_ID=-1003930987888\n"
        "RANGE_ALERTER_INTERVAL_SECONDS=2\n"
        "RANGE_ALERTER_MAX_PER_POLL=10\n"
        "RANGE_ALERTER_FILTER_APPS=WhatsApp,FACEBOOK\n",
    )
    s = Settings()  # type: ignore[call-arg]
    assert s.range_alerter_enabled is True
    assert s.range_alerter_email == "svc@example.com"
    assert s.range_alerter_password == "secret"
    assert s.range_alerter_chat_id == -1003930987888
    assert s.range_alerter_interval_seconds == 2.0
    assert s.range_alerter_max_per_poll == 10
    assert s.range_alerter_filter_apps == ["WhatsApp", "FACEBOOK"]


def test_settings_env_var_overrides_dotenv(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Process env vars must take precedence over .env file."""
    _write_env(
        isolated_env,
        "BOT_TOKEN=1234567890:test\n"
        "FERNET_KEY=QUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUE=\n"
        "RANGE_ALERTER_FILTER_APPS=A,B,C\n",
    )
    monkeypatch.setenv("RANGE_ALERTER_FILTER_APPS", "X,Y")
    s = Settings()  # type: ignore[call-arg]
    assert s.range_alerter_filter_apps == ["X", "Y"]
    # tear down
    os.environ.pop("RANGE_ALERTER_FILTER_APPS", None)
