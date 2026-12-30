"""Optional Instagram web publisher. Login is performed separately by the owner.

The browser profile contains a live session. Keep it private and never commit
it. Instagram's UI can change; uncertain submissions are never retried here.
"""

import argparse
import asyncio
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

from .publishing import PublishResult

APP_DIR = Path(__file__).resolve().parent.parent
PROFILE_MARKER = ".instatgbot-ig-profile"
LOGIN_MARKER = ".instatgbot-ig-login-ok"
HOME = "https://www.instagram.com/"
USERNAME_RE = re.compile(r"[A-Za-z0-9._]{1,30}\Z")


def username_from_env():
    value = os.getenv("IG_USERNAME", "").strip().removeprefix("@").lower()
    return value if USERNAME_RE.fullmatch(value) else None


def profile_from_env():
    value = os.getenv("IG_PLAYWRIGHT_PROFILE", "").strip()
    if not value:
        return None
    path = Path(value).expanduser()
    return (path if path.is_absolute() else APP_DIR / path).resolve()


def marker_matches(profile, username):
    if not profile or not username:
        return False
    try:
        return (profile / LOGIN_MARKER).read_text(encoding="utf-8").strip() == username
    except OSError:
        return False


def is_instagram_url(url):
    parsed = urlsplit(url)
    return parsed.scheme == "https" and parsed.hostname in {"instagram.com", "www.instagram.com"}


async def _visible_unique(locators, timeout=15):
    """Wait for one visible UI control; ambiguity is a hard stop."""
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        found = []
        for locator in locators:
            count = await locator.count()
            if count > 50:
                raise ValueError("Слишком много совпадений интерфейса")
            for index in range(count):
                item = locator.nth(index)
                if await item.is_visible():
                    found.append(item)
        if len(found) > 1:
            raise ValueError("Неоднозначный элемент интерфейса")
        if found:
            return found[0]
        await asyncio.sleep(0.25)
    raise TimeoutError("Элемент интерфейса не найден")


def _named(scope, pattern):
    regex = re.compile(pattern, re.IGNORECASE)
    return [scope.get_by_role("button", name=regex), scope.get_by_role("link", name=regex)]


async def _account_verified(page, username):
    """Require the sidebar's profile link to point to the configured account."""
    if not is_instagram_url(page.url):
        return False
    # Do not accept a generic link in a feed as proof of the active account.
    selector = f'a[href="/{username}/"], a[href="/{username}"]'
    candidates = [
        page.locator("nav").locator(selector),
        page.locator('[role="navigation"]').locator(selector),
        page.locator(selector).filter(has_text=re.compile(r"^(Profile|Профиль)$", re.I)),
        page.locator(selector).filter(has=page.locator(
            'svg[aria-label="Profile"], svg[aria-label="Профиль"]'
        )),
    ]
    for locator in candidates:
        for index in range(min(await locator.count(), 20)):
            if await locator.nth(index).is_visible():
                return True
    return False


async def _wait_account(page, username, timeout=30):
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if await _account_verified(page, username):
            return
        await asyncio.sleep(0.5)
    raise ValueError("Не удалось подтвердить вход в нужный Instagram")


async def _caption_control(dialog):
    candidates = [
        dialog.get_by_role("textbox", name=re.compile(r"caption|подпись|описание", re.I)),
        dialog.locator('textarea:not([disabled])'),
        dialog.locator('[contenteditable="true"][role="textbox"]'),
    ]
    # The same element can match multiple locators. Prefer the most specific.
    for locator in candidates:
        count = await locator.count()
        if count == 1 and await locator.is_visible():
            return locator
        if count > 1:
            raise ValueError("Поле описания неоднозначно")
    return None


class InstagramPublisher:
    supports_video = True

    def __init__(self, username=None, profile=None, enabled=False, headless=False):
        self.username = username
        self.profile = profile
        self.headless = headless
        self.enabled = bool(enabled and marker_matches(profile, username))

    @classmethod
    def from_environment(cls):
        return cls(
            username=username_from_env(),
            profile=profile_from_env(),
            enabled=os.getenv("IG_PLAYWRIGHT_ENABLED", "").strip().lower() == "true",
            headless=os.getenv("IG_PLAYWRIGHT_HEADLESS", "").strip().lower() == "true",
        )

    async def publish(self, post, platform):
        if not self.enabled or platform != "instagram":
            return PublishResult("blocked", error="Playwright Instagram не настроен.")
        media = post.get("media_path")
        path = Path(media).resolve() if media else None
        if not path or not path.is_file() or path.stat().st_size == 0:
            return PublishResult("failed", error="Видеофайл отсутствует или пуст.")
        if path.suffix.lower() not in {".mp4", ".mov"}:
            return PublishResult("failed", error="Для Instagram используйте MP4 или MOV.")
        caption = (post.get("caption") or "").strip()
        if len(caption) > 2200:
            return PublishResult("failed", error="Описание Instagram длиннее 2200 символов.")
        attempted_share = False
        context = None
        try:
            # Import only when enabled, keeping the rest of the bot usable without Playwright.
            from playwright.async_api import async_playwright

            async with asyncio.timeout(600):
                async with async_playwright() as playwright:
                    context = await playwright.chromium.launch_persistent_context(
                        user_data_dir=str(self.profile), channel="chrome",
                        headless=self.headless, no_viewport=True,
                    )
                    try:
                        page = context.pages[0] if context.pages else await context.new_page()
                        await page.goto(HOME, wait_until="domcontentloaded", timeout=60000)
                        await _wait_account(page, self.username)
                        create = await _visible_unique(_named(page, r"^(Create|Создать)$"), 30)
                        await create.click(timeout=15000)
                        file_input = page.locator('input[type="file"]')
                        # Some versions first display a menu with a Reel or Post choice.
                        deadline = asyncio.get_running_loop().time() + 15
                        while await file_input.count() == 0 and asyncio.get_running_loop().time() < deadline:
                            try:
                                menu = await _visible_unique(_named(
                                    page, r"^(Reel|Reels|Клип|Клипы|Post|Публикация)$"
                                ), timeout=1)
                            except TimeoutError:
                                continue
                            await menu.click(timeout=15000)
                            break
                        await file_input.first.wait_for(state="attached", timeout=30000)
                        if await file_input.count() != 1:
                            raise ValueError("Неоднозначное поле загрузки")
                        await file_input.set_input_files(str(path), timeout=60000)
                        dialog = page.get_by_role("dialog")
                        await dialog.wait_for(state="visible", timeout=60000)
                        if await dialog.count() != 1:
                            raise ValueError("Неоднозначный редактор")
                        # Crop/edit screens may each have a Next button.
                        caption_box = None
                        for _ in range(4):
                            caption_box = await _caption_control(dialog)
                            if caption_box:
                                break
                            next_button = await _visible_unique(
                                _named(dialog, r"^(Next|Далее)$"), timeout=45
                            )
                            await next_button.click(timeout=15000)
                            await asyncio.sleep(1)
                        if not caption_box:
                            raise ValueError("Поле описания не найдено")
                        await caption_box.fill(caption, timeout=15000)
                        if not await _account_verified(page, self.username):
                            raise ValueError("Не удалось повторно подтвердить аккаунт")
                        share = await _visible_unique(
                            _named(dialog, r"^(Share|Поделиться|Опубликовать)$"), timeout=30
                        )
                        if not await share.is_enabled():
                            raise ValueError("Кнопка публикации недоступна")
                        success = page.get_by_text(re.compile(
                            r"^(Your reel has been shared\.?|Your post has been shared\.?|"
                            r"Ваш клип опубликован\.?|Ваша публикация опубликована\.?|"
                            r"Публикация опубликована\.?|Клип опубликован\.?)$", re.I
                        ))
                        if await success.first.is_visible():
                            raise ValueError("Подтверждение уже отображается")
                        # A timeout after this point can mean the server accepted the post.
                        attempted_share = True
                        await share.click(timeout=15000)
                        await success.first.wait_for(state="visible", timeout=90000)
                        return PublishResult("published")
                    finally:
                        try:
                            await context.close()
                        except Exception:
                            pass
        except Exception:
            if attempted_share:
                return PublishResult("unknown", error="Результат Instagram неизвестен. Проверьте профиль перед повтором.")
            return PublishResult("blocked", error="Не удалось подтвердить вход или распознать редактор Instagram. Проверьте отдельный профиль браузера.")


async def login():
    username, profile = username_from_env(), profile_from_env()
    if not username or not profile:
        raise ValueError("Укажите IG_USERNAME и IG_PLAYWRIGHT_PROFILE в .env.")
    if profile.exists() and any(profile.iterdir()) and not (profile / PROFILE_MARKER).is_file():
        raise ValueError("Укажите отдельную пустую папку профиля Chrome.")
    profile.mkdir(parents=True, exist_ok=True)
    (profile / PROFILE_MARKER).write_text("InstaTgBot dedicated profile\n", encoding="utf-8")
    # An old marker must not keep the adapter enabled after a failed login.
    (profile / LOGIN_MARKER).unlink(missing_ok=True)
    from playwright.async_api import async_playwright
    async with async_playwright() as playwright:
        context = await playwright.chromium.launch_persistent_context(
            user_data_dir=str(profile), channel="chrome", headless=False, no_viewport=True
        )
        try:
            page = context.pages[0] if context.pages else await context.new_page()
            await page.goto(HOME, wait_until="domcontentloaded", timeout=60000)
            print("Войдите в Instagram вручную в открытом Chrome. Затем нажмите Enter здесь.")
            await asyncio.to_thread(input)
            await page.goto(HOME, wait_until="domcontentloaded", timeout=60000)
            await _wait_account(page, username)
            (profile / LOGIN_MARKER).write_text(username + "\n", encoding="utf-8")
            print("Вход в нужный аккаунт подтверждён.")
        finally:
            await context.close()


def main():
    parser = argparse.ArgumentParser(description="Ручной вход для Playwright Instagram")
    parser.add_argument("command", choices=["login"])
    parser.parse_args()
    from dotenv import load_dotenv
    load_dotenv(APP_DIR / ".env")
    try:
        asyncio.run(login())
    except Exception:
        print("Не удалось подтвердить вход. Проверьте настройки, Chrome и отдельный профиль.", file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
