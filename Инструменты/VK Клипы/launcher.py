"""Separate browser profile for manual VK login and UI inspection."""
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
COMMUNITY = "https://vk.ru/medrosavk"


def main():
    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            user_data_dir=str(ROOT / "profile"),
            channel="chrome",
            headless=False,
            no_viewport=True,
            args=["--remote-debugging-address=127.0.0.1", "--remote-debugging-port=9337"],
        )
        try:
            page = context.pages[0] if context.pages else context.new_page()
            page.goto(COMMUNITY, wait_until="domcontentloaded")
            print("Войди в VK вручную. Открой экран загрузки Клипа.")
            print("Ничего не публикуй. Закрой окно браузера, когда закончишь.")
            while context.pages:
                try:
                    context.pages[0].wait_for_timeout(1000)
                except Exception:
                    break
        finally:
            context.close()


if __name__ == "__main__":
    main()
