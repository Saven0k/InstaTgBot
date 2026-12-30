"""Полный диалог через Dispatcher с подменённым транспортом Telegram: сеть не вызывается."""

from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from aiogram import Bot, Dispatcher
from aiogram.client.session.base import BaseSession
from aiogram.types import File, Message, Update, InlineKeyboardMarkup

from instatgbot.config import Settings
from instatgbot.handlers import build_router, parse_schedule
from instatgbot.storage import Store


class OfflineTelegram(BaseSession):
    def __init__(self):
        super().__init__()
        self.calls = []
        self.downloads = 0

    async def close(self):
        pass

    async def make_request(self, bot, method, timeout=None):
        self.calls.append(method)
        if method.__api_method__ == "getFile":
            return File(file_id="video-id", file_unique_id="unique", file_size=4, file_path="test.mp4")
        if method.__api_method__ == "answerCallbackQuery":
            return True
        return Message(message_id=len(self.calls), date=datetime.now(timezone.utc),
                       chat={"id": getattr(method, "chat_id", 42), "type": "private"},
                       from_user={"id": 123456, "is_bot": True, "first_name": "Test"},
                       text=getattr(method, "text", None), reply_markup=(method.reply_markup if isinstance(getattr(method, "reply_markup", None), InlineKeyboardMarkup) else None)).as_(bot)

    async def stream_content(self, url, **kwargs):
        self.downloads += 1
        yield b"test"


class TelegramFlowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        data_dir = Path(self.tmp.name)
        self.settings = Settings("123456:offline-test-token", frozenset({42}), "Europe/Moscow", data_dir, 500)
        self.store = Store(self.settings.database_path)
        self.store.init()
        self.session = OfflineTelegram()
        self.bot = Bot(self.settings.bot_token, session=self.session)
        self.dp = Dispatcher()
        publishers = {p: SimpleNamespace(enabled=True, channel_id="@test", group_id=123, supports_video=True)
                      for p in ("instagram", "vk", "max", "youtube", "telegram")}
        with patch("instatgbot.handlers.build_publishers", return_value=publishers):
            self.dp.include_router(build_router(self.store, self.settings))
        self.sequence = 0

    async def asyncTearDown(self):
        await self.bot.session.close()

    def message_data(self, owner=42, **fields):
        self.sequence += 1
        return dict(message_id=self.sequence, date=int(datetime.now(timezone.utc).timestamp()),
                    chat={"id": owner, "type": "private"},
                    from_user={"id": owner, "is_bot": False, "first_name": "Owner"}, **fields)

    async def message(self, owner=42, **fields):
        update = Update(update_id=self.sequence + 1, message=self.message_data(owner, **fields))
        return await self.dp.feed_update(self.bot, update)

    async def action(self, data, owner=42):
        update = Update.model_validate({"update_id": self.sequence + 1, "callback_query": {
            "id": str(self.sequence + 1), "chat_instance": "test", "data": data,
            "from": {"id": owner, "is_bot": False, "first_name": "Owner"},
            "message": self.message_data(owner, text="Кнопки"),
        }})
        return await self.dp.feed_update(self.bot, update)

    async def upload(self, owner=42, size=4):
        return await self.message(owner, video={"file_id": "video-id", "file_unique_id": "unique", "width": 1080,
                                                 "height": 1920, "duration": 2, "file_size": size, "mime_type": "video/mp4"},
                                  caption="Начальная подпись")

    async def prepare(self):
        await self.message(text="/start")
        await self.upload()
        await self.message(text="Описание ролика <без HTML>")
        for platform in ["instagram", "vk", "max", "youtube"]:
            await self.action(f"p:toggle:1:{platform}")
        await self.action("p:platforms_done:1")
        await self.message(text="завтра 12:00")

    async def test_complete_flow_persists_all_four_platforms(self):
        await self.prepare()
        post = self.store.get_post(1, 42)
        self.assertEqual(post["status"], "queued")
        self.assertEqual(post["caption"], "Описание ролика <без HTML>")
        self.assertEqual(set(post["platforms"]), {"instagram", "vk", "max", "youtube"})
        self.assertTrue(Path(post["media_path"]).is_file())
        reopened = Store(self.settings.database_path)
        self.assertEqual(reopened.get_post(1, 42)["status"], "queued")
        self.assertEqual(len(reopened.get_post(1, 42)["targets"]), 4)
        await self.message(text="/queue")
        await self.action("p:cancel:1")
        self.assertEqual(reopened.get_post(1, 42)["status"], "queued")
        await self.action("p:cancel_yes:1")
        self.assertEqual(reopened.get_post(1, 42)["status"], "cancelled")

    async def test_text_post_can_be_scheduled_without_video(self):
        await self.message(text="/text")
        await self.message(text="Новости клиники")
        await self.action("p:platforms_done:1")
        await self.message(text="завтра 12:00")
        post = self.store.get_post(1, 42)
        self.assertEqual(post["status"], "queued")
        self.assertEqual(post["platforms"], ["telegram"])
        self.assertEqual(post["media_path"], "")

    async def test_old_confirmation_cannot_schedule_edited_content(self):
        await self.prepare()
        old_button = "p:confirm:1:oldnonce"
        await self.action("p:caption:1")
        await self.action(old_button)
        self.assertEqual(self.store.get_post(1, 42)["status"], "draft")
        await self.message(text="Новое описание")
        self.assertEqual(self.store.get_post(1, 42)["status"], "queued")
        await self.action(old_button)
        self.assertEqual(self.store.get_post(1, 42)["status"], "queued")

    async def test_unauthorized_cannot_download_or_edit(self):
        await self.upload(owner=99)
        self.assertEqual(self.session.downloads, 0)
        self.assertEqual(self.store.list_posts(99), [])
        await self.prepare()
        await self.action("p:cancel_yes:1", owner=99)
        self.assertEqual(self.store.get_post(1, 42)["status"], "queued")

    async def test_oversized_cloud_video_rejected_before_download(self):
        await self.upload(size=21 * 1024 * 1024)
        self.assertEqual(self.session.downloads, 0)
        self.assertEqual(self.store.list_posts(42), [])

    async def test_conversation_resumes_after_dispatcher_restart(self):
        await self.upload()
        self.dp = Dispatcher()
        self.dp.include_router(build_router(Store(self.settings.database_path), self.settings))
        await self.message(text="Подпись после перезапуска")
        self.assertEqual(self.store.get_post(1, 42)["caption"], "Подпись после перезапуска")
        self.assertEqual(self.store.get_state(42)["step"], "platforms")

    async def test_queue_pagination_keeps_old_drafts_accessible(self):
        for index in range(22):
            self.store.create_post(42, 42, "file", "unused", f"video-{index}.mp4")
        await self.message(text="/queue")
        reply = self.session.calls[-1]
        data = [b.callback_data for row in reply.reply_markup.inline_keyboard for b in row]
        self.assertIn("q:open:unassigned:0", data)
        self.assertNotIn("p:view:1", data)
        await self.action("q:open:unassigned:1")
        reply = self.session.calls[-1]
        data = [b.callback_data for row in reply.reply_markup.inline_keyboard for b in row]
        self.assertIn("q:open:unassigned:0", data)
        await self.action("q:open:unassigned:2")
        reply = self.session.calls[-1]
        data = [b.callback_data for row in reply.reply_markup.inline_keyboard for b in row]
        self.assertIn("p:view:1", data)
        self.assertIn("q:menu", data)

    async def test_queue_is_filtered_by_platform_and_owner(self):
        for owner, platforms in [(42, ["instagram", "vk"]), (42, ["vk"]), (99, ["instagram"])]:
            post = self.store.create_post(owner, owner, "file", "unused", "clip.mp4")
            self.store.update_post(post, owner, platforms=platforms)
        counts = self.store.queue_counts(42)
        self.assertEqual((counts["instagram"], counts["vk"], counts["all"]), (1, 2, 2))
        await self.message(text="/queue")
        await self.action("q:open:instagram:0")
        reply = self.session.calls[-1]
        data = [b.callback_data for row in reply.reply_markup.inline_keyboard for b in row]
        self.assertIn("p:view:1", data)
        self.assertNotIn("p:view:2", data)
        self.assertNotIn("p:view:3", data)


class ScheduleTests(unittest.TestCase):
    def test_timezone_and_tomorrow(self):
        now = datetime(2026, 12, 29, 21, 30, tzinfo=timezone.utc)  # Уже 30-е в Москве.
        value = parse_schedule("завтра 12:00", "Europe/Moscow", now)
        self.assertEqual(datetime.fromisoformat(value), datetime(2026, 12, 31, 9, tzinfo=timezone.utc))

    def test_past_and_dst_times_rejected(self):
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        for text, zone in [("01.01.2020 12:00", "Europe/Moscow"), ("29.03.2026 02:30", "Europe/Berlin"),
                           ("25.10.2026 02:30", "Europe/Berlin"), ("когда-нибудь", "Europe/Moscow")]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_schedule(text, zone, now)
