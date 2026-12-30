"""Обновляет только настройки YouTube после локального входа."""
from pathlib import Path
import sys
from dotenv import set_key


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in {"true", "false"}:
        raise SystemExit("Укажите true или false.")
    root = Path(__file__).resolve().parents[2]
    env_file = root / "Бот" / ".env"
    entry = root / "Инструменты" / "MCP" / "youtube-source" / "dist" / "index.js"
    home = Path(__file__).resolve().parent / ".private"
    if not env_file.is_file() or not entry.is_file() or not (home / "channels.json").is_file():
        raise SystemExit("Нет файла настроек, MCP или сохранённого канала.")
    values = {
        "YOUTUBE_MCP_ENABLED": "true",
        "YOUTUBE_MCP_ENTRY": entry.as_posix(),
        "YOUTUBE_MCP_HOME": home.as_posix(),
        "YOUTUBE_MADE_FOR_KIDS": sys.argv[1],
    }
    for key, value in values.items():
        set_key(str(env_file), key, value, quote_mode="always")
    print("Настройки YouTube сохранены. Перезапустите бота.")


if __name__ == "__main__":
    main()
