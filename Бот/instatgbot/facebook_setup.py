"""Интерактивная настройка Facebook без публикации."""
import asyncio
from urllib.parse import urlsplit, parse_qs

from dotenv import set_key
from playwright.async_api import async_playwright

from .facebook_publisher import APP_DIR, FacebookPublisher, LOGIN_MARKER, PROFILE_MARKER, page_slug, is_facebook_page


async def setup():
    env = APP_DIR / ".env"
    if not env.exists():
        raise ValueError("Сначала создайте локальный .env.")
    profile = APP_DIR / "data" / "facebook-profile"
    if profile.exists() and any(profile.iterdir()) and not (profile / PROFILE_MARKER).is_file():
        raise ValueError("Папка профиля занята.")
    profile.mkdir(parents=True, exist_ok=True)
    (profile / PROFILE_MARKER).write_text("Facebook profile", encoding="utf-8")
    (profile / LOGIN_MARKER).unlink(missing_ok=True)
    async with async_playwright() as playwright:
        context = await playwright.chromium.launch_persistent_context(
            user_data_dir=str(profile), channel="chrome", headless=False, no_viewport=True)
        try:
            page = context.pages[0] if context.pages else await context.new_page()
            await page.goto("https://www.facebook.com/", wait_until="domcontentloaded")
            print("Войдите в Facebook, откройте страницу клиники МедРОСА в этом окне Chrome.")
            await asyncio.to_thread(input, "Когда страница открыта, нажмите Enter здесь. ")
            parsed = urlsplit(page.url)
            slug = page_slug(parsed.path.strip("/"))
            if parsed.path == "/profile.php":
                slug = page_slug(parse_qs(parsed.query).get("id", [""])[0])
            if not slug or not is_facebook_page(page.url, slug) or slug in {"login", "home", "watch", "profile.php"}:
                raise ValueError("Откройте страницу с адресом вида facebook.com/имя.")
            name = (await asyncio.to_thread(input, "Точное название страницы Facebook: ")).strip()
            if not name:
                raise ValueError("Название пустое.")
            publisher = FacebookPublisher(slug, name, profile)
            await publisher.open_composer(page)
            (profile / LOGIN_MARKER).write_text(publisher.identity, encoding="utf-8")
            for key, value in {"FB_PAGE_SLUG": slug, "FB_PAGE_NAME": name,
                               "FB_PLAYWRIGHT_PROFILE": "./data/facebook-profile",
                               "FB_PLAYWRIGHT_ENABLED": "true"}.items():
                set_key(str(env), key, value)
            print("Настройки сохранены. Публикация не выполнялась. Перезапустите бота.")
        finally:
            await context.close()


if __name__ == "__main__":
    try:
        asyncio.run(setup())
    except Exception as exc:
        print("Настройка остановлена:", type(exc).__name__)
        raise SystemExit(1) from None
