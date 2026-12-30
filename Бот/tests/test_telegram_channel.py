import os
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import SendVideo
from aiogram.types import FSInputFile
from instatgbot.telegram_channel import TelegramChannelPublisher


class TelegramChannelTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = SimpleNamespace(
            send_video=AsyncMock(return_value=SimpleNamespace(
                message_id=17, chat=SimpleNamespace(id=-1001234567890, username="test_channel"))),
            send_message=AsyncMock(return_value=SimpleNamespace(
                message_id=18, chat=SimpleNamespace(id=-1001234567890, username="test_channel"))),
        )
        self.channel = -1001234567890

    def test_requires_bot_and_explicit_channel(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(TelegramChannelPublisher.from_environment(self.bot).enabled)
            os.environ["TELEGRAM_CHANNEL_ID"] = str(self.channel)
            self.assertTrue(TelegramChannelPublisher.from_environment(self.bot).enabled)
            self.assertFalse(TelegramChannelPublisher.from_environment().enabled)
            os.environ["TELEGRAM_CHANNEL_ID"] = "not-a-channel"
            self.assertFalse(TelegramChannelPublisher.from_environment(self.bot).enabled)

    async def test_video_reuses_same_bot_file_id(self):
        publisher = TelegramChannelPublisher(self.bot, self.channel)
        result = await publisher.publish({"file_id": "telegram-file-id", "caption": "Текст <без разметки>"}, "telegram")
        self.assertEqual(result.status, "published")
        args = self.bot.send_video.await_args.kwargs
        self.assertEqual(args["chat_id"], self.channel)
        self.assertEqual(args["video"], "telegram-file-id")
        self.assertEqual(args["caption"], "Текст <без разметки>")
        self.assertIsNone(args.get("parse_mode"))
        self.bot.send_message.assert_not_awaited()

    async def test_oversized_caption_does_not_send(self):
        result = await TelegramChannelPublisher(self.bot, self.channel).publish(
            {"file_id": "telegram-file-id", "caption": "x" * 1025}, "telegram")
        self.assertEqual(result.status, "failed")
        self.bot.send_video.assert_not_awaited()
        self.bot.send_message.assert_not_awaited()

    async def test_wrong_platform_does_not_send(self):
        result = await TelegramChannelPublisher(self.bot, self.channel).publish(
            {"file_id": "telegram-file-id", "caption": "Текст"}, "vk")
        self.assertNotEqual(result.status, "published")
        self.bot.send_video.assert_not_awaited()
        self.bot.send_message.assert_not_awaited()

    async def test_text_only_post(self):
        result = await TelegramChannelPublisher(self.bot, self.channel).publish(
            {"caption": "Обычный пост"}, "telegram")
        self.assertEqual(result.status, "published")
        args = self.bot.send_message.await_args.kwargs
        self.assertEqual(args["chat_id"], self.channel)
        self.assertEqual(args["text"], "Обычный пост")
        self.assertIsNone(args.get("parse_mode"))
        self.bot.send_video.assert_not_awaited()

    async def test_document_file_id_falls_back_to_local_video(self):
        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / "video.mp4"
            video.write_bytes(b"video")
            error = TelegramBadRequest(method=SendVideo(chat_id=self.channel, video="file"),
                                       message="wrong file identifier/HTTP URL specified")
            self.bot.send_video.side_effect = [error, SimpleNamespace(message_id=19)]
            result = await TelegramChannelPublisher(self.bot, self.channel).publish(
                {"file_id": "document-id", "media_path": str(video), "caption": "Текст"}, "telegram")
            self.assertEqual(result.status, "published")
            self.assertEqual(self.bot.send_video.await_count, 2)
            self.assertIsInstance(self.bot.send_video.await_args.kwargs["video"], FSInputFile)

    async def test_other_errors_never_retry(self):
        self.bot.send_video.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            await TelegramChannelPublisher(self.bot, self.channel).publish(
                {"file_id": "file", "media_path": "video.mp4"}, "telegram")
        self.bot.send_video.assert_awaited_once()
