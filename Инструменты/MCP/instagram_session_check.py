"""Ручной вход в отдельном Chrome; затем только чтение своего профиля через MCP.

Не читает основное хранилище браузера, не принимает пароль/2FA, не публикует.
Сессия остаётся только в игнорируемой локальной папке Instagram/.private.
"""

import argparse
import asyncio
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
PRIVATE = ROOT / "Соцсети" / "Instagram" / ".private"
PROFILE = PRIVATE / "mcp" / "profile"
STATUS = PRIVATE / "status.json"
COOKIE_NAMES = {"sessionid", "csrftoken", "ds_user_id", "ig_did", "mid"}
IS_LOGIN = "--login" in sys.argv


def instagram_cookies(items: list[dict]) -> dict[str, str]:
    # Только cookies Instagram из нашего отдельного context; значения не печатаются.
    return {item["name"]: item["value"] for item in items
            if item.get("name") in COOKIE_NAMES and item.get("value")
            and item.get("domain", "").lstrip(".") in {"instagram.com", "www.instagram.com"}}


def state(status: str, **public_fields):
    # Здесь разрешены только статусы; не передавать HTTP-ответы, cookies или исключения.
    value = {"status": status, "updated_at": datetime.now(timezone.utc).isoformat(), **public_fields}
    PRIVATE.mkdir(parents=True, exist_ok=True)
    STATUS.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(value, ensure_ascii=True), flush=True)


def isolated_environment():
    os.environ["USER_DATA_DIR"] = str(PROFILE)
    os.environ["INSTAGRAM_USE_DAEMON"] = "false"
    os.environ["INSTAGRAM_TRACE_MODE"] = "off"
    os.environ.pop("INSTAGRAM_DEBUG_TRACE_DIR", None)
    os.environ.pop("INSTAGRAM_COOKIES", None)
    logging.disable(logging.CRITICAL)
    # Пакет читает sys.argv при первом импорте конфигурации.
    sys.argv = [sys.argv[0]]


async def check_mcp(username: str | None = None):
    from fastmcp import Client
    from instagram_mcp_server.server import create_mcp_server

    async with Client(create_mcp_server()) as client:
        tools = await client.list_tools()
        names = {tool.name for tool in tools}
        if "get_user_profile" not in names:
            raise RuntimeError("profile_tool_missing")
        if username:
            result = await client.call_tool("get_user_profile", {"username": username, "sections": None})
            if getattr(result, "is_error", False) or getattr(result, "isError", False):
                raise RuntimeError("profile_read_failed")
            # Не выводим содержимое профиля: только факт успешного выполнения.
        return len(tools)


async def login():
    from playwright.async_api import async_playwright

    PROFILE.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch_persistent_context(
            user_data_dir=str(PRIVATE / "browser"), channel="chrome", headless=False,
            viewport={"width": 1100, "height": 800},
            args=["--disable-save-password-bubble"],
        )
        try:
            page = browser.pages[0] if browser.pages else await browser.new_page()
            await page.goto("https://www.instagram.com/accounts/login/", wait_until="domcontentloaded", timeout=60000)
            state("waiting_for_manual_login")
            for _ in range(300):
                if not browser.pages:
                    state("cancelled")
                    return
                cookies = instagram_cookies(await browser.cookies("https://www.instagram.com/"))
                if cookies.get("sessionid") and cookies.get("ds_user_id"):
                    break
                await asyncio.sleep(3)
            else:
                state("login_timeout")
                return
            # Проверка собственного авторизованного аккаунта, не чтение ленты или переписок.
            state("checking_own_account")
            response = await browser.request.get(
                "https://www.instagram.com/api/v1/accounts/current_user/?edit=true",
                headers={"X-IG-App-ID": "936619743392459", "X-CSRFToken": cookies.get("csrftoken", ""),
                         "Referer": "https://www.instagram.com/"},
                timeout=30000,
            )
            if response.status != 200:
                state("account_check_not_confirmed", http_status=response.status)
                return
            body = await response.json()
            own = body.get("user", {})
            username = own.get("username")
            if not username or str(own.get("pk")) != cookies["ds_user_id"]:
                state("account_check_not_confirmed")
                return
            from instagram_mcp_server.cookie_import import save_cookies_to_profile
            from instagram_mcp_server.session_state import write_source_state

            if not save_cookies_to_profile(cookies, PROFILE, source_browser="dedicated-chrome"):
                state("session_save_failed")
                return
            # Не пустой source profile: остальные файлы MCP лежат в его parent.
            (PROFILE / "session-marker.txt").write_text("dedicated user-authorized session", encoding="utf-8")
            write_source_state(PROFILE, preferred_browser="dedicated-chrome")
            state("session_saved", username=username, own_account_verified=True)
            try:
                count = await asyncio.wait_for(check_mcp(username), timeout=60)
                state("verified", username=username, own_account_verified=True, mcp_profile_read=True, tools=count)
            except Exception as exc:
                state("session_saved_mcp_check_failed", username=username, own_account_verified=True,
                      error_type=type(exc).__name__)
        finally:
            await browser.close()


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--login", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    isolated_environment()
    if args.self_test:
        count = await check_mcp()
        print(json.dumps({"mcp_initializes": True, "tools": count, "network_calls": False}))
    elif args.login:
        await login()
    else:
        print(STATUS.read_text(encoding="utf-8") if STATUS.exists() else '{"status":"not_started"}')


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        state("cancelled")
    except Exception as exc:
        if IS_LOGIN:
            state("failed", error_type=type(exc).__name__)
        else:
            print(json.dumps({"mcp_initializes": False, "error_type": type(exc).__name__}))
        raise SystemExit(1) from None
