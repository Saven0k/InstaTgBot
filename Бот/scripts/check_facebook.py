"""Проверка настройки Facebook без публикации."""
import argparse
import asyncio
from pathlib import Path

import aiohttp
from dotenv import load_dotenv
from instatgbot.facebook_publisher import FacebookPublisher


async def check(live):
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    publisher = FacebookPublisher.from_environment()
    if not publisher.enabled:
        print("Заполните FACEBOOK_PAGE_ID, FACEBOOK_PAGE_ACCESS_TOKEN и включите FACEBOOK_PUBLISH_ENABLED=true.")
        return 1
    print("Локальная конфигурация заполнена.")
    if not live:
        print("Для проверки доступа к странице добавьте --live.")
        return 0
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as session:
            url = f"https://graph.facebook.com/{publisher.version}/{publisher.page_id}"
            async with session.get(url, params={"fields": "id,name"},
                                   headers={"Authorization": f"Bearer {publisher._token}"},
                                   allow_redirects=False) as response:
                if response.status != 200:
                    print(f"Facebook вернул HTTP {response.status}. Проверьте токен и доступ к странице.")
                    return 1
                data = await response.json()
                if str(data.get("id")) != publisher.page_id:
                    print("ID страницы не совпал.")
                    return 1
                print("Доступ к странице подтверждён. Право публикации проверяется при публикации.")
                return 0
    except (aiohttp.ClientError, TimeoutError, ValueError):
        print("Не удалось проверить доступ к Facebook.")
        return 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true", help="Проверить доступ к странице через Graph API")
    raise SystemExit(asyncio.run(check(parser.parse_args().live)))
