"""Контракт подключения MCP. Ни один адаптер пока не выполняет публикаций."""

from dataclasses import dataclass
from typing import Protocol

PLATFORMS = {"instagram": "Instagram", "vk": "VK", "max": "MAX", "youtube": "YouTube", "telegram": "Telegram", "facebook": "Facebook"}


@dataclass(frozen=True)
class PublishResult:
    status: str
    url: str | None = None
    error: str | None = None


class Publisher(Protocol):
    enabled: bool

    async def publish(self, post: dict, platform: str) -> PublishResult: ...


class NotConnectedPublisher:
    enabled = False

    async def publish(self, post: dict, platform: str) -> PublishResult:
        return PublishResult("blocked", error="MCP площадки ещё не подключён. Публикация не выполнялась.")


def build_publishers(bot=None) -> dict[str, Publisher]:
    from .facebook_publisher import FacebookPublisher
    from .youtube_mcp import YouTubePublisher
    from .telegram_channel import TelegramChannelPublisher
    from .vk_publisher import VkWallPublisher
    from .vk_playwright import VkClipPublisher
    from .instagram_playwright import InstagramPublisher

    publishers = {name: NotConnectedPublisher() for name in PLATFORMS}
    youtube = YouTubePublisher.from_environment()
    if youtube.enabled:
        publishers["youtube"] = youtube
    telegram = TelegramChannelPublisher.from_environment(bot)
    if telegram.enabled:
        publishers["telegram"] = telegram
    vk = VkClipPublisher.from_environment()
    if not vk.enabled:
        vk = VkWallPublisher.from_environment()
    if vk.enabled:
        publishers["vk"] = vk
    instagram = InstagramPublisher.from_environment()
    if instagram.enabled:
        publishers["instagram"] = instagram
    facebook = FacebookPublisher.from_environment()
    if facebook.enabled:
        publishers["facebook"] = facebook
    return publishers
