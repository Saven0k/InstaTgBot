import unittest

import test_auto_queue as auto


class VkVideoUiTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = auto.AutoQueueTests.asyncSetUp
    asyncTearDown = auto.AutoQueueTests.asyncTearDown
    message_data = auto.AutoQueueTests.message_data
    message = auto.AutoQueueTests.message
    action = auto.AutoQueueTests.action
    upload = auto.AutoQueueTests.upload

    async def test_community_key_does_not_queue_video(self):
        self.publishers["vk"].enabled = True
        self.publishers["vk"].supports_video = False
        await self.upload()
        await self.message(text="Описание")
        pid = self.store.get_state(42)["post_id"]
        await self.action(f"p:toggle:{pid}:vk")
        await self.action(f"p:platforms_done:{pid}")
        await self.message(text="завтра 12:00")
        self.assertEqual(self.store.get_post(pid, 42)["status"], "draft")
        self.assertIsNone(self.store.get_state(42))
