import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import AsyncMock, MagicMock, Mock, patch

from instatgbot.instagram_playwright import InstagramPublisher, is_instagram_url


class InstagramConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.profile = Path(self.tmp.name).resolve()

    def test_disabled_by_default(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(InstagramPublisher.from_environment().enabled)

    def test_requires_explicit_enable_and_account(self):
        env = {"IG_PLAYWRIGHT_PROFILE": str(self.profile), "IG_USERNAME": "test_account"}
        with patch.dict(os.environ, env, clear=True):
            self.assertFalse(InstagramPublisher.from_environment().enabled)
        env = {"IG_PLAYWRIGHT_ENABLED": "true", "IG_PLAYWRIGHT_PROFILE": str(self.profile)}
        with patch.dict(os.environ, env, clear=True):
            self.assertFalse(InstagramPublisher.from_environment().enabled)

    def test_requires_profile(self):
        with patch.dict(os.environ, {"IG_PLAYWRIGHT_ENABLED": "true", "IG_USERNAME": "test_account"}, clear=True):
            self.assertFalse(InstagramPublisher.from_environment().enabled)

    def test_requires_matching_login_marker(self):
        env = {"IG_PLAYWRIGHT_ENABLED": "true", "IG_USERNAME": "test_account",
               "IG_PLAYWRIGHT_PROFILE": str(self.profile)}
        marker = self.profile / ".instatgbot-ig-login-ok"
        with patch.dict(os.environ, env, clear=True):
            self.assertFalse(InstagramPublisher.from_environment().enabled)
            marker.write_text("other_account", encoding="utf-8")
            self.assertFalse(InstagramPublisher.from_environment().enabled)
            marker.write_text("test_account", encoding="utf-8")
            self.assertTrue(InstagramPublisher.from_environment().enabled)

    def test_only_real_instagram_urls_are_accepted(self):
        self.assertTrue(is_instagram_url("https://www.instagram.com/test_account/"))
        for url in ("http://instagram.com/", "https://instagram.com.evil.example/",
                    "https://instagram.com@evil.example/"):
            self.assertFalse(is_instagram_url(url))


class InstagramFailureTests(unittest.IsolatedAsyncioTestCase):
    async def test_disabled_publisher_never_opens_browser(self):
        with patch.dict(os.environ, {}, clear=True):
            publisher = InstagramPublisher.from_environment()
        result = await publisher.publish({"media_path": "unused.mp4", "caption": "Test"}, "instagram")
        self.assertEqual(result.status, "blocked")

    async def test_invalid_inputs_block_before_browser_start(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp).resolve()
            (profile / ".instatgbot-ig-login-ok").write_text("test_account", encoding="utf-8")
            env = {"IG_PLAYWRIGHT_ENABLED": "true", "IG_USERNAME": "test_account",
                   "IG_PLAYWRIGHT_PROFILE": str(profile)}
            with patch.dict(os.environ, env, clear=True):
                publisher = InstagramPublisher.from_environment()
            self.assertTrue(publisher.enabled)
            package = types.ModuleType("playwright")
            package.__path__ = []
            api = types.ModuleType("playwright.async_api")
            api.async_playwright = Mock(side_effect=AssertionError("browser must not start"))
            with patch.dict(sys.modules, {"playwright": package, "playwright.async_api": api}):
                missing = await publisher.publish({"media_path": str(profile / "missing.mp4"), "caption": "Test"}, "instagram")
                wrong = await publisher.publish({"media_path": str(profile / "missing.mp4"), "caption": "Test"}, "vk")
            api.async_playwright.assert_not_called()
            self.assertEqual(missing.status, "failed")
            self.assertEqual(wrong.status, "blocked")

    async def test_share_timeout_is_unknown_and_never_retried(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / ".instatgbot-ig-login-ok").write_text("test_account", encoding="utf-8")
            video = root / "video.mp4"
            video.write_bytes(b"test")
            publisher = InstagramPublisher("test_account", root, enabled=True)
            page = MagicMock()
            page.url = "https://www.instagram.com/"
            page.goto = AsyncMock()
            page.get_by_text.return_value.first.is_visible = AsyncMock(return_value=False)
            file_input = MagicMock()
            file_input.count = AsyncMock(return_value=1)
            file_input.first.wait_for = AsyncMock()
            file_input.set_input_files = AsyncMock()
            page.locator.return_value = file_input
            dialog = MagicMock()
            dialog.wait_for = AsyncMock()
            dialog.count = AsyncMock(return_value=1)
            page.get_by_role.return_value = dialog
            context = MagicMock(pages=[page])
            context.close = AsyncMock()
            playwright = MagicMock()
            playwright.chromium.launch_persistent_context = AsyncMock(return_value=context)
            manager = MagicMock()
            manager.__aenter__ = AsyncMock(return_value=playwright)
            manager.__aexit__ = AsyncMock(return_value=False)
            api = types.ModuleType("playwright.async_api")
            api.async_playwright = Mock(return_value=manager)
            package = types.ModuleType("playwright")
            package.__path__ = []
            create, share, caption = MagicMock(), MagicMock(), MagicMock()
            create.click = AsyncMock()
            share.is_enabled = AsyncMock(return_value=True)
            share.click = AsyncMock(side_effect=TimeoutError())
            caption.fill = AsyncMock()
            with patch.dict(sys.modules, {"playwright": package, "playwright.async_api": api}), \
                 patch("instatgbot.instagram_playwright._wait_account", new_callable=AsyncMock), \
                 patch("instatgbot.instagram_playwright._account_verified", new_callable=AsyncMock, return_value=True), \
                 patch("instatgbot.instagram_playwright._visible_unique", new_callable=AsyncMock,
                       side_effect=[create, share]), \
                 patch("instatgbot.instagram_playwright._caption_control", new_callable=AsyncMock,
                       return_value=caption):
                result = await publisher.publish({"media_path": str(video), "caption": "Test"}, "instagram")
            self.assertEqual(result.status, "unknown")
            share.click.assert_awaited_once()
            context.close.assert_awaited_once()
