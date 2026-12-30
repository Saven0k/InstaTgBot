from pathlib import Path
import os
import tempfile
import unittest
from unittest.mock import patch

from instatgbot.vk_publisher import VkWallPublisher, VkError, VkRejected, allowed_upload_url


class FakeVk(VkWallPublisher):
    def __init__(self):
        super().__init__("test-token", 42)
        self.calls = []
        self.upload_result = {"response": {"video_id": 9, "size": 4}}
        self.failure = None

    async def _api(self, session, method, params):
        self.calls.append((method, params))
        if self.failure == method:
            raise VkRejected(27)
        if method == "video.save":
            return {"owner_id": -42, "video_id": 9, "upload_url": "https://pu.vk.com/video"}
        return {"post_id": 123}

    async def _upload(self, session, url, path):
        self.calls.append(("upload", path))
        if self.failure == "upload":
            raise VkError("test")
        return self.upload_result


class VkTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.video = Path(self.tmp.name) / "video.mp4"
        self.video.write_bytes(b"test")

    def test_explicit_configuration(self):
        with patch.dict(os.environ, {"VK_USER_TOKEN": "test", "VK_GROUP_ID": "42"}, clear=True):
            self.assertFalse(VkWallPublisher.from_environment().enabled)
            os.environ["VK_PUBLISH_ENABLED"] = "true"
            self.assertTrue(VkWallPublisher.from_environment().enabled)
            os.environ["VK_GROUP_ID"] = "-42"
            self.assertFalse(VkWallPublisher.from_environment().enabled)

    def test_upload_url_validation(self):
        self.assertTrue(allowed_upload_url("https://pu.vk.com/video?x=1"))
        for url in ("http://pu.vk.com", "https://vk.com.evil.example", "https://vk.com@evil.example", "https://127.0.0.1", "https://vk.com:444"):
            self.assertFalse(allowed_upload_url(url))

    async def test_video_post(self):
        vk = FakeVk()
        result = await vk.publish({"media_path": str(self.video), "caption": "Заголовок\nТекст"}, "vk")
        self.assertEqual(result.status, "published")
        self.assertEqual(result.url, "https://vk.com/wall-42_123")
        self.assertEqual([x[0] for x in vk.calls], ["video.save", "upload", "wall.post"])
        self.assertEqual(vk.calls[-1][1]["attachments"], "video-42_9")
        self.assertEqual(vk.calls[-1][1]["owner_id"], "-42")

    async def test_text_post(self):
        vk = FakeVk()
        result = await vk.publish({"caption": "Текст"}, "vk")
        self.assertEqual(result.status, "published")
        self.assertEqual([x[0] for x in vk.calls], ["wall.post"])
        self.assertNotIn("attachments", vk.calls[0][1])

    async def test_rejected_video_save(self):
        vk = FakeVk()
        vk.failure = "video.save"
        result = await vk.publish({"media_path": str(self.video), "caption": "Текст"}, "vk")
        self.assertEqual(result.status, "failed")
        self.assertEqual(len(vk.calls), 1)

    async def test_uncertain_upload_never_posts(self):
        vk = FakeVk()
        vk.failure = "upload"
        result = await vk.publish({"media_path": str(self.video), "caption": "Текст"}, "vk")
        self.assertEqual(result.status, "unknown")
        self.assertNotIn("wall.post", [x[0] for x in vk.calls])

    async def test_invalid_upload_response_never_posts(self):
        vk = FakeVk()
        vk.upload_result = {"response": {"video_id": 999}}
        result = await vk.publish({"media_path": str(self.video), "caption": "Текст"}, "vk")
        self.assertEqual(result.status, "unknown")
        self.assertNotIn("wall.post", [x[0] for x in vk.calls])

    async def test_wall_failure_is_not_retried(self):
        vk = FakeVk()
        vk.failure = "wall.post"
        result = await vk.publish({"media_path": str(self.video), "caption": "Текст"}, "vk")
        self.assertEqual(result.status, "unknown")
        self.assertEqual([x[0] for x in vk.calls].count("wall.post"), 1)
