import unittest
from unittest.mock import AsyncMock, patch

from instatgbot.vk_publisher import VkWallPublisher


class VkMcpTests(unittest.IsolatedAsyncioTestCase):
    async def test_community_token_posts_text_via_mcp(self):
        from instatgbot.publishing import PublishResult
        publisher = VkWallPublisher(group_id=42, community_token="test")
        with patch("instatgbot.vk_mcp.post_text", new_callable=AsyncMock) as send:
            send.return_value = PublishResult("published", url="https://vk.com/wall-42_1")
            result = await publisher.publish({"caption": "Текст"}, "vk")
            self.assertEqual(result.status, "published")
            send.assert_awaited_once()

    async def test_community_token_cannot_upload_wall_video(self):
        publisher = VkWallPublisher(group_id=42, community_token="test")
        result = await publisher.publish({"media_path": "video.mp4", "caption": "Текст"}, "vk")
        self.assertEqual(result.status, "blocked")
