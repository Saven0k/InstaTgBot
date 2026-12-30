"""Автоматическое планирование через Dispatcher без обращения к внешним API."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from aiogram import Bot, Dispatcher

from instatgbot.config import Settings
from instatgbot.handlers import build_router
from instatgbot.publishing import PLATFORMS
from instatgbot.storage import Store
import test_telegram_flow as flow


class FakePublisher:
    def __init__(self, enabled):
        self.enabled = enabled
        self.publish = AsyncMock(side_effect=AssertionError("Публикация до срока"))


class AutoQueueTests(unittest.IsolatedAsyncioTestCase):
    # Используем только помощники диалога, без наследования тестов старого сценария.
    message_data = flow.TelegramFlowTests.message_data
    message = flow.TelegramFlowTests.message
    action = flow.TelegramFlowTests.action
    upload = flow.TelegramFlowTests.upload

    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.settings = Settings("123456:offline-test-token", frozenset({42}),
                                 "Europe/Moscow", Path(self.tmp.name), 500)
        self.store = Store(self.settings.database_path)
        self.store.init()
        self.session = flow.OfflineTelegram()
        self.bot = Bot(self.settings.bot_token, session=self.session)
        self.publishers = {name: FakePublisher(name in {"youtube", "telegram"}) for name in PLATFORMS}
        with patch("instatgbot.handlers.build_publishers", return_value=self.publishers):
            self.dp = Dispatcher()
            self.dp.include_router(build_router(self.store, self.settings, self.bot))
        self.sequence = 0

    async def asyncTearDown(self):
        await self.bot.session.close()

    async def test_video_queues_immediately_without_confirmation(self):
        old_id = self.store.create_post(42, 42, "old", "unused", "old.mp4", "Старый черновик")
        old = self.store.get_post(old_id, 42)
        await self.message(text="/new")
        await self.upload()
        await self.message(text="Описание")
        await self.action(f"p:toggle:{old_id + 1}:youtube")
        await self.action(f"p:platforms_done:{old_id + 1}")
        await self.message(text="завтра 12:00")
        post = self.store.get_post(old_id + 1, 42)
        self.assertEqual(post["status"], "queued")
        self.assertEqual(post["platforms"], ["youtube"])
        self.assertEqual(post["targets"][0]["approved"], 1)
        self.assertIsNone(self.store.get_state(42))
        self.assertEqual(self.store.get_post(old_id, 42), old)
        for publisher in self.publishers.values():
            publisher.publish.assert_not_awaited()

    async def test_invalid_time_keeps_draft_until_valid_time(self):
        await self.message(text="/text")
        await self.message(text="Новость")
        post_id = self.store.get_state(42)["post_id"]
        await self.action(f"p:platforms_done:{post_id}")
        await self.message(text="непонятное время")
        self.assertEqual(self.store.get_post(post_id, 42)["status"], "draft")
        self.assertEqual(self.store.get_state(42)["step"], "time")
        await self.message(text="завтра 12:00")
        self.assertEqual(self.store.get_post(post_id, 42)["status"], "queued")
        for publisher in self.publishers.values():
            publisher.publish.assert_not_awaited()


    async def test_unconnected_platform_keeps_draft(self):
        await self.upload()
        await self.message(text="Описание")
        post_id = self.store.get_state(42)["post_id"]
        await self.action(f"p:toggle:{post_id}:instagram")
        await self.action(f"p:platforms_done:{post_id}")
        await self.message(text="завтра 12:00")
        self.assertEqual(self.store.get_post(post_id, 42)["status"], "draft")
        for publisher in self.publishers.values():
            publisher.publish.assert_not_awaited()

