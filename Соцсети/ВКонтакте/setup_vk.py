"""Локальная настройка VK. Только запросы чтения, без публикаций."""

import getpass
import json
from pathlib import Path
import urllib.error
import urllib.parse
import urllib.request

from dotenv import dotenv_values, set_key

ROOT = Path(__file__).resolve().parents[2]
ENV = ROOT / "Бот" / ".env"


def read_vk(method, token, **params):
    body = urllib.parse.urlencode({**params, "access_token": token, "v": "5.199"}).encode()
    request = urllib.request.Request("https://api.vk.com/method/" + method, data=body)
    with urllib.request.urlopen(request, timeout=25) as response:
        data = json.load(response)
    if "error" in data:
        raise ValueError(f"VK отклонил проверку {method}, код {data['error'].get('error_code', '?')}")
    return data["response"]


def main():
    print("Настройка VK для МедРОСА. Публикаций во время проверки не будет.")
    mode = input("1 — ключ сообщества (текст через MCP), 2 — пользовательский ключ (текст и видео): ").strip()
    if mode not in {"1", "2"}:
        raise ValueError("Выбери 1 или 2.")
    token = getpass.getpass("Вставь ключ VK (ввод скрыт): ").strip()
    if not token:
        raise ValueError("Ключ пустой.")
    if mode == "1":
        permissions = read_vk("groups.getTokenPermissions", token)
        if not int(permissions.get("mask", 0)) & 8192:
            raise ValueError("У ключа сообщества не найдено право wall.")
    else:
        permissions = int(read_vk("account.getAppPermissions", token))
        if permissions & (8192 | 16) != (8192 | 16):
            raise ValueError("У пользовательского ключа нужны права wall и video.")
    group = input("Короткое имя сообщества [medrosavk]: ").strip().removeprefix("@") or "medrosavk"
    if not all(c.isalnum() or c in "_." for c in group):
        raise ValueError("Введи короткое имя или числовой ID без ссылки.")
    result = read_vk("groups.getById", token, group_id=group)
    groups = result.get("groups", []) if isinstance(result, dict) else result
    if not groups or not int(groups[0].get("id", 0)):
        raise ValueError("Сообщество не найдено.")
    target = groups[0]
    if mode == "2" and not target.get("is_admin"):
        raise ValueError("VK не подтвердил права администратора этого сообщества.")
    print("Сообщество:", target.get("name"), "ID:", target["id"])
    print("Для ключа сообщества проверь, что создал его именно в этом сообществе.")
    if input("Сохранить настройки? да/нет: ").strip().lower() != "да":
        print("Настройки не изменены.")
        return
    if not ENV.is_file():
        raise ValueError("Файл Бот/.env не найден.")
    values = {"VK_GROUP_ID": str(target["id"]), "VK_PUBLISH_ENABLED": "true",
              "VK_COMMUNITY_TOKEN" if mode == "1" else "VK_USER_TOKEN": token}
    old_group = dotenv_values(ENV).get("VK_GROUP_ID")
    if old_group and old_group != str(target["id"]):
        values["VK_USER_TOKEN" if mode == "1" else "VK_COMMUNITY_TOKEN"] = ""
    for key, value in values.items():
        set_key(str(ENV), key, value, quote_mode="always")
    print("Настройки сохранены. Перезапусти бота или попроси Codex сделать это.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError) as exc:
        print("Настройка остановлена:", str(exc))
        raise SystemExit(1) from None
    except (OSError, urllib.error.URLError, TimeoutError):
        print("Не удалось связаться с VK. Настройки не сохранены.")
        raise SystemExit(1) from None
