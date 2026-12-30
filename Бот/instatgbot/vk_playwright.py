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


def clip_id_from_description_id(value):
    match = re.fullmatch(rf"clipDescription_-{GROUP_ID}_(\d+)", value or "")
    return match.group(1) if match else None


async def verify_published_clip(context, clip_id):
    """Проверяет появление конкретного клипа в разделе сообщества после отправки."""
    if not clip_id or not re.fullmatch(r"\d+", clip_id):
        return None
    page = await context.new_page()
    try:
        for _ in range(4):
            await page.goto(GROUP_URL + "#section=short_videos", wait_until="domcontentloaded", timeout=60000)
            link = page.locator(f'a[href*="/clip-{GROUP_ID}_{clip_id}"]')
            try:
                await link.first.wait_for(state="attached", timeout=15000)
                return f"https://vk.ru/clip-{GROUP_ID}_{clip_id}"
            except Exception:
                await asyncio.sleep(3)
        return None
    finally:
        await page.close()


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
        stage = "открытие редактора"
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
                    # После выбора файла VK переводит на отдельную страницу публикации.
                    stage = "открытие страницы загрузки"
                    await page.wait_for_url(f"**/clips/upload-{GROUP_ID}*", timeout=120000)
                    parsed = urlsplit(page.url)
                    if parsed.hostname not in {"vk.ru", "vk.com"} or parsed.path != f"/clips/upload-{GROUP_ID}":
                        raise ValueError("Страница загрузки не подтверждена.")
                    stage = "ввод описания"
                    caption = page.get_by_placeholder("О чём ваш клип?")
                    await caption.wait_for(state="visible", timeout=120000)
                    await caption.fill(post.get("caption") or "", timeout=15000)
                    clip_id = clip_id_from_description_id(await caption.get_attribute("id"))
                    if not clip_id:
                        raise ValueError("ID клипа не подтверждён.")
                    if not await page.get_by_text(GROUP_NAME, exact=True).first.is_visible():
                        raise ValueError("Сообщество не подтверждено.")
                    stage = "ожидание публикации"
                    publish = page.get_by_role("button", name="Опубликовать", exact=True)
                    await publish.wait_for(state="visible", timeout=120000)
                    # Playwright waits for the button to become enabled before clicking.
                    attempted = True
                    await publish.click(timeout=120000)
                    url = await verify_published_clip(context, clip_id)
                    if not url:
                        return PublishResult("unknown", error="Клип не найден в разделе сообщества. Проверьте VK перед повтором.")
                    return PublishResult("published", url=url)
                finally:
                    await context.close()
        except Exception as exc:
            if attempted:
                return PublishResult("unknown", error="Результат VK неизвестен. Проверьте Клипы перед повтором.")
            return PublishResult("blocked", error=f"VK: сбой на этапе «{stage}» ({type(exc).__name__}).")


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
