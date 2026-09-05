"""Environment driven configuration for the SG Car Parking Telegram bot."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent

load_dotenv(BASE_DIR / ".env")


class ConfigError(RuntimeError):
    """Raised when a required environment variable is missing or unusable."""


def _require(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ConfigError(
            f"{name} is not set. Copy .env.example to .env and fill it in."
        )
    return value


def _optional(name: str, default: str) -> str:
    value = os.getenv(name, "").strip()
    return value or default


@dataclass(frozen=True)
class Config:
    api_id: int
    api_hash: str
    bot_token: str
    bot_username: str
    supabase_url: str
    supabase_service_key: str
    donation_url: str
    lta_account_key: str
    webapp_url: str
    database_path: Path
    session_path: Path
    nominatim_user_agent: str
    log_level: str

    @property
    def start_link_base(self) -> str:
        return f"https://t.me/{self.bot_username}?start="


def load_config() -> Config:
    try:
        api_id = int(_require("TELEGRAM_API_ID"))
    except ValueError as exc:
        raise ConfigError("TELEGRAM_API_ID must be the numeric id from my.telegram.org") from exc

    data_dir = Path(_optional("DATA_DIR", str(BASE_DIR / "data")))
    data_dir.mkdir(parents=True, exist_ok=True)

    return Config(
        api_id=api_id,
        api_hash=_require("TELEGRAM_API_HASH"),
        bot_token=_require("TELEGRAM_BOT_TOKEN"),
        bot_username=_optional("BOT_USERNAME", "uwusgcarpark_bot").lstrip("@"),
        supabase_url=_require("SUPABASE_URL").rstrip("/"),
        supabase_service_key=_require("SUPABASE_SERVICE_KEY"),
        donation_url=_require("DONATION_URL"),
        lta_account_key=_require("LTA_ACCOUNT_KEY"),
        webapp_url=_optional("WEBAPP_URL", "https://sgcars.uwuapps.org").rstrip("/"),
        database_path=Path(_optional("DATABASE_PATH", str(data_dir / "bot.sqlite3"))),
        session_path=Path(_optional("SESSION_PATH", str(data_dir / "bot-session"))),
        nominatim_user_agent=_optional(
            "NOMINATIM_USER_AGENT", "SGCarParkingBot/1.0 (sgcars.uwuapps.org)"
        ),
        log_level=_optional("LOG_LEVEL", "INFO").upper(),
    )
