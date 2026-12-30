import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from instatgbot.vk_playwright import VkClipPublisher, GROUP_ID, LOGIN_MARKER, is_group_url, clip_id_from_description_id
from instatgbot.publishing import build_publishers


class VkClipTests(unittest.IsolatedAsyncioTestCase):
    def test_group_url(self):
        self.assertTrue(is_group_url("https://vk.ru/medrosavk"))
        self.assertFalse(is_group_url("https://vk.ru.example.org/medrosavk"))
        self.assertFalse(is_group_url("https://vk.ru/other"))
        self.assertEqual(clip_id_from_description_id("clipDescription_-244273745_456239031"), "456239031")
        self.assertIsNone(clip_id_from_description_id("clipDescription_-123_456239031"))

    async def test_profile_required_and_video_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp)
            self.assertFalse(VkClipPublisher(profile, True).enabled)
            (profile / LOGIN_MARKER).write_text(str(GROUP_ID), encoding="utf-8")
            with patch.dict("os.environ", {"VK_PLAYWRIGHT_ENABLED": "true", "VK_PLAYWRIGHT_PROFILE": tmp}):
                publisher = build_publishers()["vk"]
                self.assertIsInstance(publisher, VkClipPublisher)
                self.assertFalse(publisher.supports_text)
                self.assertEqual((await publisher.publish({"caption": "Текст"}, "vk")).status, "failed")
