"""Проверка VK Клипа без отправки. Применение статуса требует явного флага."""
import argparse
import asyncio
import re
import sqlite3

from playwright.async_api import async_playwright

from .config import load_settings
from .facebook_publisher import FacebookPublisher, verify_composer
from .storage import Store
from .vk_playwright import GROUP_ID, GROUP_URL, VkClipPublisher
from .facebook_publisher import page_url


async def check_facebook_published(post_id, reel_url, apply=False):
    settings = load_settings()
    if not re.fullmatch(r"https://(?:www\.)?facebook\.com/reel/\d+/?", reel_url):
        raise ValueError("Укажите прямую ссылку на Reel.")
    with sqlite3.connect(settings.database_path.as_uri() + "?mode=ro", uri=True) as db:
        row = db.execute("SELECT caption FROM posts WHERE id=?", (post_id,)).fetchone()
    if not row or not row[0].strip():
        raise ValueError("Описание записи не найдено.")
    publisher = FacebookPublisher.from_environment()
    async with async_playwright() as playwright:
        context = await playwright.chromium.launch_persistent_context(
            user_data_dir=str(publisher.profile), channel="chrome", headless=False)
        try:
            page = context.pages[0] if context.pages else await context.new_page()
            await page.goto(page_url(publisher.slug), wait_until="domcontentloaded", timeout=60000)
            article = page.get_by_text(row[0].strip(), exact=False).first.locator(
                "xpath=ancestor::*[@role='article' or self::article][1]")
            await article.wait_for(state="visible", timeout=30000)
            reel_id = reel_url.rstrip("/").split("/")[-1]
            link = article.locator(f'a[href*="/reel/{reel_id}"]')
            if await link.count() != 1:
                raise ValueError("Reel с таким описанием в профиле не найден.")
            print("Facebook: Reel найден в профиле с совпадающим описанием.")
            print("Для изменения статуса подтвердите визуальное совпадение видео.")
        finally:
            await context.close()
    if apply:
        Store(settings.database_path).reconcile_published_target(post_id, "facebook", reel_url)
        print("Статус Facebook обновлён.")


async def check_facebook(post_id, prepare=False):
    settings = load_settings()
    with sqlite3.connect(settings.database_path.as_uri() + "?mode=ro", uri=True) as db:
        row = db.execute("SELECT media_path,caption FROM posts WHERE id=?", (post_id,)).fetchone()
    if not row:
        raise ValueError("Запись не найдена.")
    publisher = FacebookPublisher.from_environment()
    if not publisher.enabled:
        raise ValueError("Facebook не подключён.")
    async with async_playwright() as playwright:
        context = await playwright.chromium.launch_persistent_context(
            user_data_dir=str(publisher.profile), channel="chrome", headless=False)
        try:
            page = context.pages[0] if context.pages else await context.new_page()
            dialog = await publisher.open_composer(page)
            if prepare:
                # Передача файла в редактор требует явного флага.
                from pathlib import Path
                if row[1]:
                    await dialog.get_by_role("textbox").fill(row[1])
                if row[0]:
                    await dialog.locator('input[type="file"]').set_input_files(str(Path(row[0]).resolve()))
                dialog = await verify_composer(page, publisher.name)
                button = dialog.get_by_role("button", name=re.compile(r"^(Post|Опубликовать)$", re.I))
                await button.wait_for(state="visible", timeout=180000)
                deadline = asyncio.get_running_loop().time() + 180
                while not await button.is_enabled():
                    if asyncio.get_running_loop().time() > deadline:
                        raise TimeoutError("Видео ещё обрабатывается.")
                    await asyncio.sleep(1)
                print("Facebook: видео подготовлено, кнопка доступна. Публикация не нажата.")
            else:
                print("Facebook: вход и редактор подтверждены. Файл не загружался.")
        finally:
            await context.close()


async def check(post_id, clip_url, apply=False):
    settings = load_settings()
    match = re.fullmatch(rf"https://vk\.(?:ru|com)/clip-{GROUP_ID}_(\d+)", clip_url)
    if not match:
        raise ValueError("Укажите прямую ссылку на клип сообщества МедРОСА.")
    with sqlite3.connect(settings.database_path.as_uri() + "?mode=ro", uri=True) as db:
        row = db.execute("SELECT caption FROM posts WHERE id=?", (post_id,)).fetchone()
        target = db.execute("SELECT status FROM targets WHERE post_id=? AND platform='vk'", (post_id,)).fetchone()
    if not row or not target or not row[0].strip():
        raise ValueError("Запись, описание или цель VK не найдены.")
    profile = VkClipPublisher.from_environment().profile
    async with async_playwright() as playwright:
        context = await playwright.chromium.launch_persistent_context(
            user_data_dir=str(profile), channel="chrome", headless=False)
        try:
            page = context.pages[0] if context.pages else await context.new_page()
            await page.goto(GROUP_URL + "#section=short_videos", wait_until="domcontentloaded", timeout=60000)
            link = page.locator(f'a[href*="/clip-{GROUP_ID}_{match.group(1)}"]')
            await link.first.wait_for(state="attached", timeout=30000)
            await page.goto(clip_url, wait_until="domcontentloaded", timeout=60000)
            await page.get_by_text(row[0].strip(), exact=False).first.wait_for(state="visible", timeout=30000)
            print("Клип найден в разделе сообщества, описание совпадает.")
            print("Совпадение видео проверьте визуально: одинаковое описание возможно у разных роликов.")
        finally:
            await context.close()
    if apply:
        Store(settings.database_path).reconcile_published_target(post_id, "vk", clip_url)
        print("Статус VK обновлён. Другие площадки не изменены.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--post-id", type=int, required=True)
    parser.add_argument("--vk-url")
    parser.add_argument("--facebook", action="store_true", help="Проверить редактор Facebook")
    parser.add_argument("--prepare-facebook", action="store_true", help="Загрузить файл в редактор без публикации")
    parser.add_argument("--facebook-reel-url", help="Сверить опубликованный Reel в профиле")
    parser.add_argument("--apply-facebook", action="store_true", help="Отметить визуально проверенный Reel опубликованным")
    parser.add_argument("--apply-vk", action="store_true", help="Отметить визуально проверенный клип опубликованным")
    args = parser.parse_args()
    if sum(bool(x) for x in (args.vk_url, args.facebook, args.facebook_reel_url)) != 1 or (args.apply_vk and not args.vk_url) or (args.prepare_facebook and not args.facebook) or (args.apply_facebook and not args.facebook_reel_url):
        parser.error("Выберите --vk-url или --facebook; дополнительные флаги должны соответствовать площадке.")
    try:
        if args.facebook_reel_url:
            asyncio.run(check_facebook_published(args.post_id, args.facebook_reel_url, args.apply_facebook))
        elif args.facebook:
            asyncio.run(check_facebook(args.post_id, args.prepare_facebook))
        else:
            asyncio.run(check(args.post_id, args.vk_url, args.apply_vk))
    except Exception as exc:
        print("Проверка остановлена:", type(exc).__name__)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
