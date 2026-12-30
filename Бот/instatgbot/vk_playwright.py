"""Playwright для сообщества VK. Вход выполняется владельцем вручную."""
import asyncio
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

from .publishing import PublishResult
from .instagram_playwright import _visible_unique

APP_DIR = Path(__file__).resolve().parent.parent
GROUP_ID = 244273745
GROUP_URL = "https://vk.ru/medrosavk"
GROUP_NAME = "Многопрофильная клиника МедРОСА | СПБ"
PROFILE_MARKER = ".instatgbot-vk-profile"
LOGIN_MARKER = ".instatgbot-vk-login-ok"


def profile_from_env():
    value = os.getenv("VK_PLAYWRIGHT_PROFILE", "./data/vk-profile").strip()
    if not value:
        return None
    path = Path(value).expanduser()
    return (path if path.is_absolute() else APP_DIR / path).resolve()


def is_group_url(url):
    parsed = urlsplit(url)
    return parsed.scheme == "https" and parsed.hostname in {"vk.ru", "vk.com"} and parsed.path.rstrip("/").lower() == "/medrosavk"


def marker_valid(profile):
    if not profile:
        return False
    try:
        return (profile / LOGIN_MARKER).read_text(encoding="utf-8").strip() == str(GROUP_ID)
    except OSError:
        return False


async def open_clip_editor(page):
    await page.goto(GROUP_URL, wait_until="domcontentloaded", timeout=60000)
    if not is_group_url(page.url):
        raise ValueError("Сообщество не подтверждено.")
    management = page.get_by_text("Управление", exact=True)
    await management.first.wait_for(state="visible", timeout=30000)
    if not await page.locator('a[href="/medrosavk/settings"]').count():
        raise ValueError("Нет подтверждённого доступа к управлению.")
    create = page.get_by_role("button", name="Создать", exact=True)
    await create.click(timeout=30000)
    dialog = page.get_by_role("dialog")
    await dialog.get_by_text("Клип", exact=True).click(timeout=15000)
    await verify_clip_editor(dialog)
    return dialog


async def verify_clip_editor(dialog):
    await dialog.get_by_text("Новый клип", exact=True).wait_for(state="visible", timeout=30000)
    group = dialog.get_by_role("button").filter(has_text=GROUP_NAME)
    if await group.count() != 1 or not await group.is_visible():
        raise ValueError("Автор клипа не подтверждён.")


class VkClipPublisher:
    group_id = GROUP_ID
    supports_video = True
    supports_text = False

    def __init__(self, profile=None, requested=False, headless=False):
        self.profile = profile
        self.headless = headless
        self.enabled = bool(requested and marker_valid(profile))

    @classmethod
    def from_environment(cls):
        return cls(profile_from_env(), os.getenv("VK_PLAYWRIGHT_ENABLED", "").lower() == "true",
                   os.getenv("VK_PLAYWRIGHT_HEADLESS", "").lower() == "true")

    async def publish(self, post, platform):
        if not self.enabled or platform != "vk":
            return PublishResult("blocked", error="VK Клипы не подключены.")
        path = Path(post["media_path"]).resolve() if post.get("media_path") else None
        if not path or not path.is_file() or path.stat().st_size == 0 or path.suffix.lower() not in {".mp4", ".mov"}:
            return PublishResult("failed", error="Для VK Клипа нужен непустой MP4 или MOV.")
        attempted = False
        try:
            from playwright.async_api import async_playwright
            async with asyncio.timeout(900), async_playwright() as playwright:
                context = await playwright.chromium.launch_persistent_context(
                    user_data_dir=str(self.profile), channel="chrome", headless=self.headless, no_viewport=True)
                try:
                    page = context.pages[0] if context.pages else await context.new_page()
                    dialog = await open_clip_editor(page)
                    upload = dialog.locator('input[type="file"][accept*="video"]')
                    if await upload.count() != 1:
                        raise ValueError("Поле загрузки неоднозначно.")
                    await upload.set_input_files(str(path), timeout=60000)
                    # VK can open a separate editing stage after processing the video.
                    caption_text = post.get("caption") or ""
                    caption_filled = not caption_text.strip()
                    for _ in range(4):
                        caption = dialog.get_by_role("textbox", name=re.compile("описан|подпис|текст", re.I))
                        if await caption.count() == 1 and await caption.is_visible():
                            await caption.fill(caption_text, timeout=15000)
                            caption_filled = True
                        publish = dialog.get_by_role("button", name=re.compile(r"^Опубликовать(?: клип)?$", re.I))
                        if await publish.count() == 1 and await publish.is_visible():
                            break
                        next_button = dialog.get_by_role("button", name="Далее", exact=True)
                        await next_button.wait_for(state="visible", timeout=120000)
                        await next_button.click(timeout=15000)
                        await page.wait_for_timeout(1000)
                    else:
                        raise ValueError("Кнопка публикации не найдена.")
                    if not await publish.is_enabled():
                        raise ValueError("Публикация недоступна.")
                    if not caption_filled:
                        raise ValueError("Описание не добавлено.")
                    if await dialog.get_by_text(GROUP_NAME, exact=True).count() != 1:
                        raise ValueError("Автор клипа изменился.")
                    # Only a confirmed community editor may submit.
                    if not is_group_url(page.url):
                        raise ValueError("Адрес сообщества изменился.")
                    attempted = True
                    await publish.click(timeout=15000)
                    success = page.get_by_text(re.compile(r"^(Клип опубликован|Клип успешно опубликован)$", re.I))
                    await success.wait_for(state="visible", timeout=90000)
                    return PublishResult("published")
                finally:
                    await context.close()
        except Exception:
            if attempted:
                return PublishResult("unknown", error="Результат VK неизвестен. Проверьте Клипы перед повтором.")
            return PublishResult("blocked", error="Не удалось подтвердить редактор VK Клипов. Проверьте вход и интерфейс.")


async def verify_login():
    profile = profile_from_env()
    if not profile or not (profile / PROFILE_MARKER).is_file():
        raise ValueError("Сначала выполните вход.")
    from playwright.async_api import async_playwright
    async with async_playwright() as playwright:
        context = await playwright.chromium.launch_persistent_context(
            user_data_dir=str(profile), channel="chrome", headless=False, no_viewport=True)
        try:
            page = context.pages[0] if context.pages else await context.new_page()
            await open_clip_editor(page)
            (profile / LOGIN_MARKER).write_text(str(GROUP_ID), encoding="utf-8")
            print("Редактор VK Клипов и сообщество подтверждены. Видео не отправлялось.")
        finally:
            await context.close()


async def login():
    profile = profile_from_env()
    if not profile:
        raise ValueError("Укажите отдельный профиль VK.")
    if profile.exists() and any(profile.iterdir()) and not (profile / PROFILE_MARKER).is_file():
        raise ValueError("Папка профиля занята.")
    profile.mkdir(parents=True, exist_ok=True)
    (profile / PROFILE_MARKER).write_text("InstaTgBot VK profile", encoding="utf-8")
    (profile / LOGIN_MARKER).unlink(missing_ok=True)
    from playwright.async_api import async_playwright
    async with async_playwright() as playwright:
        context = await playwright.chromium.launch_persistent_context(
            user_data_dir=str(profile), channel="chrome", headless=False, no_viewport=True)
        try:
            page = context.pages[0] if context.pages else await context.new_page()
            await page.goto(GROUP_URL, wait_until="domcontentloaded", timeout=60000)
            print("Войдите в VK и откройте сообщество МедРОСА с правами администратора.", flush=True)
            await asyncio.to_thread(input, "Когда вход выполнен, нажмите Enter здесь. ")
            await page.goto(GROUP_URL, wait_until="domcontentloaded", timeout=60000)
            await page.wait_for_timeout(3000)
            await page.screenshot(path=str(APP_DIR / "data" / "vk-login-check.png"))
            print("Экран сохранён для проверки прав администратора. Публикация не выполнялась.", flush=True)
        finally:
            await context.close()


if __name__ == "__main__":
    from argparse import ArgumentParser
    from dotenv import load_dotenv
    load_dotenv(APP_DIR / ".env")
    parser = ArgumentParser()
    parser.add_argument("command", choices=["login", "verify"], default="login", nargs="?")
    args = parser.parse_args()
    try:
        asyncio.run(login() if args.command == "login" else verify_login())
    except Exception as exc:
        print("Не удалось открыть профиль VK:", type(exc).__name__, file=sys.stderr)
        raise SystemExit(1) from None
