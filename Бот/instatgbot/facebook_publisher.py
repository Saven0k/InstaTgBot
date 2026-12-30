"""Facebook Page publishing in a dedicated Playwright Chrome profile.

Selectors depend on the Facebook UI. Stop when the page identity is ambiguous.
"""
import argparse
import asyncio
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit, parse_qs

from .instagram_playwright import _visible_unique
from .publishing import PublishResult

APP_DIR = Path(__file__).resolve().parent.parent
PROFILE_MARKER = ".instatgbot-fb-profile"
LOGIN_MARKER = ".instatgbot-fb-login-ok"
SLUG_RE = re.compile(r"[A-Za-z0-9.]{1,100}\Z")


def page_slug(value):
    return value if value and SLUG_RE.fullmatch(value) and value not in {".", ".."} else None


def profile_from_env():
    value = os.getenv("FB_PLAYWRIGHT_PROFILE", "").strip()
    if not value:
        return None
    path = Path(value).expanduser()
    return (path if path.is_absolute() else APP_DIR / path).resolve()


def is_facebook_page(url, slug):
    parsed = urlsplit(url)
    if slug.isdigit() and parsed.path == "/profile.php":
        return (parsed.scheme == "https" and parsed.hostname in {"facebook.com", "www.facebook.com"}
                and parse_qs(parsed.query).get("id") == [slug])
    return (parsed.scheme == "https" and parsed.hostname in {"facebook.com", "www.facebook.com"}
            and parsed.path.strip("/").lower() == slug.lower())


def page_url(slug):
    return f"https://www.facebook.com/profile.php?id={slug}" if slug.isdigit() else f"https://www.facebook.com/{slug}"


def marker_matches(profile, identity):
    if not profile or not identity:
        return False
    try:
        return (profile / LOGIN_MARKER).read_text(encoding="utf-8").strip() == identity
    except OSError:
        return False


def named(scope, pattern):
    regex = re.compile(pattern, re.I)
    return [scope.get_by_role("button", name=regex), scope.get_by_role("link", name=regex)]


async def verify_composer(page, name):
    # Require explicit author identification in the composer, never just a feed mention.
    dialog = page.locator('[role="dialog"][aria-modal="true"]').filter(has_text=name)
    await dialog.wait_for(state="visible", timeout=30000)
    if await dialog.count() != 1 or not await dialog.is_visible():
        raise ValueError("Редактор Facebook не найден")
    identity = dialog.get_by_text(name, exact=True)
    await identity.wait_for(state="visible", timeout=30000)
    if await identity.count() != 1 or not await identity.is_visible():
        raise ValueError("Не удалось подтвердить автора публикации")
    return dialog


class FacebookPublisher:
    def __init__(self, slug=None, name=None, profile=None, requested=False, headless=False):
        self.slug = page_slug(slug)
        self.name = name
        self.profile = profile
        self.headless = headless
        self.identity = f"{self.slug}|{name}" if self.slug and name else None
        self.enabled = bool(requested and marker_matches(profile, self.identity))

    @classmethod
    def from_environment(cls):
        return cls(os.getenv("FB_PAGE_SLUG", "").strip(), os.getenv("FB_PAGE_NAME", "").strip(),
                   profile_from_env(), os.getenv("FB_PLAYWRIGHT_ENABLED", "").lower() == "true",
                   os.getenv("FB_PLAYWRIGHT_HEADLESS", "").lower() == "true")

    async def open_composer(self, page):
        await page.goto(page_url(self.slug), wait_until="domcontentloaded", timeout=60000)
        if not is_facebook_page(page.url, self.slug):
            raise ValueError("Страница Facebook не подтверждена")
        create = await _visible_unique(named(page, r"^(Create post|Write a post|What's on your mind\?|Что у вас нового\?|Создать публикацию|Напишите что-нибудь)$"), 30)
        await create.click(timeout=15000)
        return await verify_composer(page, self.name)

    async def publish(self, post, platform):
        if not self.enabled or platform != "facebook":
            return PublishResult("blocked", error="Facebook Playwright не настроен.")
        path = Path(post["media_path"]).resolve() if post.get("media_path") else None
        caption = (post.get("caption") or "").strip()
        if path and (not path.is_file() or path.stat().st_size == 0 or path.suffix.lower() not in {".mp4", ".mov"}):
            return PublishResult("failed", error="Нужен непустой MP4 или MOV.")
        if not path and not caption:
            return PublishResult("failed", error="Пустая публикация.")
        attempted = False
        stage = "открытие редактора"
        try:
            from playwright.async_api import async_playwright
            async with asyncio.timeout(900), async_playwright() as playwright:
                context = await playwright.chromium.launch_persistent_context(
                    user_data_dir=str(self.profile), channel="chrome", headless=self.headless, no_viewport=True)
                try:
                    page = context.pages[0] if context.pages else await context.new_page()
                    dialog = await self.open_composer(page)
                    stage = "ввод описания"
                    if caption:
                        box = dialog.get_by_role("textbox")
                        if await box.count() != 1:
                            raise ValueError("Поле текста неоднозначно")
                        await box.fill(caption, timeout=15000)
                    if path:
                        stage = "загрузка видео"
                        upload = dialog.locator('input[type="file"]')
                        if await upload.count() != 1:
                            media = await _visible_unique(named(dialog, r"^(Photo/video|Add photos/videos|Фото/видео|Добавить фото/видео)$"), 15)
                            await media.click(timeout=15000)
                        await upload.wait_for(state="attached", timeout=30000)
                        if await upload.count() != 1:
                            raise ValueError("Поле загрузки неоднозначно")
                        await upload.set_input_files(str(path), timeout=60000)
                    stage = "проверка редактора после загрузки"
                    dialog = await verify_composer(page, self.name)
                    stage = "ожидание кнопки публикации"
                    submit = dialog.get_by_role("button", name=re.compile(r"^(Post|Опубликовать)$", re.I))
                    await submit.wait_for(state="visible", timeout=180000)
                    deadline = asyncio.get_running_loop().time() + 180
                    while not await submit.is_enabled():
                        if asyncio.get_running_loop().time() >= deadline:
                            raise TimeoutError("Видео ещё обрабатывается")
                        await asyncio.sleep(1)
                    attempted = True
                    await submit.click(timeout=15000)
                    success = page.get_by_text(re.compile(
                        r"^(Your post was published|Your post is published|Публикация опубликована|Ваша публикация опубликована)[.!]?$", re.I))
                    await success.wait_for(state="visible", timeout=90000)
                    return PublishResult("published")
                finally:
                    await context.close()
        except Exception as exc:
            if attempted:
                return PublishResult("unknown", error="Результат Facebook неизвестен. Проверьте страницу перед повтором.")
            return PublishResult("blocked", error=f"Facebook: сбой на этапе «{stage}» ({type(exc).__name__}).")

    async def login(self):
        if not self.identity or not self.profile:
            raise ValueError("Заполните FB_PAGE_SLUG, FB_PAGE_NAME и FB_PLAYWRIGHT_PROFILE.")
        if self.profile.exists() and any(self.profile.iterdir()) and not (self.profile / PROFILE_MARKER).is_file():
            raise ValueError("Нужна отдельная пустая папка профиля.")
        self.profile.mkdir(parents=True, exist_ok=True)
        (self.profile / PROFILE_MARKER).write_text("Dedicated Facebook profile\n", encoding="utf-8")
        (self.profile / LOGIN_MARKER).unlink(missing_ok=True)
        from playwright.async_api import async_playwright
        async with async_playwright() as playwright:
            context = await playwright.chromium.launch_persistent_context(
                user_data_dir=str(self.profile), channel="chrome", headless=False, no_viewport=True)
            try:
                page = context.pages[0] if context.pages else await context.new_page()
                await page.goto("https://www.facebook.com/", wait_until="domcontentloaded")
                print("Войдите вручную и переключитесь на страницу клиники. Затем нажмите Enter здесь.")
                await asyncio.to_thread(input)
                await self.open_composer(page)
                (self.profile / LOGIN_MARKER).write_text(self.identity + "\n", encoding="utf-8")
                print("Страница и автор редактора подтверждены. Публикация не выполнялась.")
            finally:
                await context.close()


def main():
    parser = argparse.ArgumentParser(description="Ручной вход Facebook через отдельный Chrome")
    parser.add_argument("command", choices=["login"])
    parser.parse_args()
    from dotenv import load_dotenv
    load_dotenv(APP_DIR / ".env")
    try:
        asyncio.run(FacebookPublisher.from_environment().login())
    except Exception:
        print("Проверка Facebook не удалась. Проверьте вход, название страницы и редактор.", file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
