"""Prepare or publish a VK Clip through the separately opened browser."""
import argparse
import hashlib
import json
import sqlite3
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
COMMUNITY = "https://vk.ru/medrosavk"
GROUP_ID = 244273745
COMMUNITY_NAME = "Многопрофильная клиника МедРОСА | СПБ"
ENDPOINT = "http://127.0.0.1:9337"


def digest_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def vk_page(page):
    url = urlsplit(page.url)
    return url.scheme == "https" and url.hostname in {"vk.ru", "vk.com"}


def unique(page, selector, visible=True):
    if not isinstance(selector, str) or not selector.strip():
        raise ValueError("Сначала настройте селекторы в selectors.local.json.")
    locator = page.locator(selector)
    locator.first.wait_for(state="visible" if visible else "attached", timeout=15000)
    if locator.count() != 1:
        raise ValueError("Селектор должен находить ровно один элемент.")
    if visible and not locator.is_visible():
        raise ValueError("Элемент интерфейса не виден.")
    return locator


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", type=Path, required=True)
    parser.add_argument("--caption-file", type=Path, required=True)
    parser.add_argument("--publish", action="store_true", help="Нажать финальную кнопку публикации")
    args = parser.parse_args()
    config = json.loads((ROOT / "selectors.local.json").read_text(encoding="utf-8"))
    required = ["open_editor", "file_input", "caption", "selected_community", "ready", "publish", "success"]
    if any(not isinstance(config.get(key), str) or not config[key].strip() for key in required):
        raise ValueError("Сначала настройте все селекторы в selectors.local.json.")
    video = args.video.resolve()
    if not video.is_file() or video.stat().st_size == 0:
        raise ValueError("Видео не найдено или пустое.")
    caption = args.caption_file.read_text(encoding="utf-8").strip()
    if not caption:
        raise ValueError("Описание пустое.")
    fingerprint = digest_file(video)
    db = sqlite3.connect(ROOT / "uploads.sqlite3")
    try:
        db.execute("""CREATE TABLE IF NOT EXISTS uploads (
            group_id INTEGER, sha256 TEXT, status TEXT,
            PRIMARY KEY(group_id, sha256))""")
        db.commit()
        if db.execute("SELECT status FROM uploads WHERE group_id=? AND sha256=?",
                      (GROUP_ID, fingerprint)).fetchone():
            raise ValueError("Этот файл уже отправлялся. Проверьте VK перед повтором.")
        with sync_playwright() as playwright:
            browser = playwright.chromium.connect_over_cdp(ENDPOINT)
            context = browser.contexts[0]
            pages = [p for p in context.pages if vk_page(p)]
            if len(pages) != 1:
                raise ValueError("Оставьте одну вкладку VK в отдельном браузере.")
            page = pages[0]
            page.goto(COMMUNITY, wait_until="domcontentloaded")
            if not vk_page(page):
                raise ValueError("Открыт неподходящий сайт.")
            for selector in config.get("before_editor", []):
                unique(page, selector).click()
            unique(page, config["open_editor"]).click()
            unique(page, config["file_input"], visible=False).set_input_files(str(video))
            unique(page, config["caption"]).fill(caption)
            selected = unique(page, config["selected_community"])
            if COMMUNITY_NAME not in selected.inner_text():
                raise ValueError("Выбранное сообщество не подтверждено.")
            unique(page, config["ready"])
            if not args.publish:
                print("Видео и описание переданы в редактор. Проверьте их в браузере.")
                return
            if not vk_page(page) or page.locator(config["success"]).is_visible():
                raise ValueError("Не удалось проверить состояние редактора.")
            # Запись до клика предотвращает повтор при сбое или неизвестном результате.
            with db:
                db.execute("INSERT INTO uploads VALUES(?,?,?)", (GROUP_ID, fingerprint, "unknown"))
            unique(page, config["publish"]).click()
            page.locator(config["success"]).wait_for(state="visible", timeout=60000)
            with db:
                db.execute("UPDATE uploads SET status='published' WHERE group_id=? AND sha256=?",
                           (GROUP_ID, fingerprint))
            print("VK показал подтверждение публикации.")
    finally:
        db.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Остановлено: {type(exc).__name__}. Проверьте настройки и экран VK.")
        raise SystemExit(1) from None
