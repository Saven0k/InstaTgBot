from dataclasses import dataclass
import os
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv


APP_DIR = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    bot_token: str
    allowed_user_ids: frozenset[int]
    timezone: str
    data_dir: Path
    max_video_mb: int
    local_bot_api_url: str | None = None

    @property
    def media_dir(self) -> Path:
        return self.data_dir / "media"

    @property
    def database_path(self) -> Path:
        return self.data_dir / "bot.sqlite3"

    def validate_live(self) -> None:
        if not self.bot_token or self.bot_token == "PASTE_BOT_TOKEN_HERE":
            raise ValueError("Укажите BOT_TOKEN в Бот/.env (получите его у @BotFather).")
        if not self.allowed_user_ids:
            raise ValueError("Укажите свой числовой Telegram ID в ALLOWED_USER_IDS. Доступ по умолчанию закрыт.")


def load_settings() -> Settings:
    load_dotenv(APP_DIR / ".env")
    try:
        owners = frozenset(int(x.strip()) for x in os.getenv("ALLOWED_USER_IDS", "").split(",") if x.strip())
        if any(x <= 0 for x in owners):
            raise ValueError
    except ValueError:
        raise ValueError("ALLOWED_USER_IDS должен содержать положительные числовые ID через запятую.") from None
    timezone = os.getenv("BOT_TIMEZONE", "Europe/Moscow")
    try:
        ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError("Неизвестный BOT_TIMEZONE. Например: Europe/Moscow.") from None
    try:
        max_mb = int(os.getenv("MAX_VIDEO_MB", "500"))
        if not 1 <= max_mb <= 2000:
            raise ValueError
    except ValueError:
        raise ValueError("MAX_VIDEO_MB должен быть целым числом от 1 до 2000.") from None
    data_dir = Path(os.getenv("DATA_DIR", "./data")).expanduser()
    if not data_dir.is_absolute():
        data_dir = APP_DIR / data_dir
    local_url = os.getenv("LOCAL_BOT_API_URL", "").strip().rstrip("/") or None
    if local_url:
        parsed = urlparse(local_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("LOCAL_BOT_API_URL должен быть адресом вашего Bot API без пароля и параметров.")
    return Settings(os.getenv("BOT_TOKEN", "").strip(), owners, timezone, data_dir.resolve(), max_mb, local_url)
