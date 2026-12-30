"""Публикация в канал через тот же экземпляр бота, который принимает задания."""

import os
import re

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import FSInputFile

from .publishing import PublishResult


def channel_identifier(value):
    value = str(value or "").strip()
    if re.fullmatch(r"-100[0-9]+", value):
        return int(value)
    if re.fullmatch(r"@[A-Za-z][A-Za-z0-9_]{4,31}", value):
        return value
    return None


class TelegramChannelPublisher:
    def __init__(self, bot=None, channel_id=None):
        self.bot = bot
        self.channel_id = channel_identifier(channel_id)
        self.enabled = bot is not None and self.channel_id is not None

    @classmethod
    def from_environment(cls, bot=None):
        return cls(bot, os.getenv("TELEGRAM_CHANNEL_ID"))

    async def publish(self, post, platform):
        if not self.enabled or platform != "telegram":
            return PublishResult("blocked", error="Канал Telegram не настроен.")
        caption = (post.get("caption") or "").strip()
        file_id = post.get("file_id")
        media_path = post.get("media_path")
        if file_id or media_path:
            if len(caption) > 1024:
                return PublishResult("failed", error="Подпись Telegram к видео должна быть не длиннее 1024 символов.")
            if not file_id:
                from pathlib import Path
                if not media_path or not Path(media_path).is_file():
                    return PublishResult("failed", error="Видеофайл отсутствует.")
                file_id = FSInputFile(media_path)
            try:
                message = await self.bot.send_video(chat_id=self.channel_id, video=file_id,
                                                    caption=caption or None, parse_mode=None)
            except TelegramBadRequest as exc:
                # Видео, присланное документом, имеет file_id другого типа.
                detail = str(exc).lower()
                if not (isinstance(file_id, str) and media_path and
                        ("wrong file identifier" in detail or "type mismatch" in detail)):
                    raise
                from pathlib import Path
                if not Path(media_path).is_file():
                    raise
                message = await self.bot.send_video(chat_id=self.channel_id, video=FSInputFile(media_path),
                                                    caption=caption or None, parse_mode=None)
        else:
            if not caption or len(caption) > 4096:
                return PublishResult("failed", error="Текст Telegram должен содержать от 1 до 4096 символов.")
            message = await self.bot.send_message(chat_id=self.channel_id, text=caption, parse_mode=None)
        if isinstance(self.channel_id, str):
            url = f"https://t.me/{self.channel_id[1:]}/{message.message_id}"
        else:
            url = f"https://t.me/c/{str(self.channel_id)[4:]}/{message.message_id}"
        return PublishResult("published", url=url)
