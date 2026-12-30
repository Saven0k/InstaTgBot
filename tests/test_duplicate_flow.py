import unittest

import test_auto_queue as auto


class DuplicateFlowTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = auto.AutoQueueTests.asyncSetUp
    asyncTearDown = auto.AutoQueueTests.asyncTearDown
    message_data = auto.AutoQueueTests.message_data
    message = auto.AutoQueueTests.message
    action = auto.AutoQueueTests.action
    upload = auto.AutoQueueTests.upload

    async def add_video(self):
        await self.upload()
        await self.message(text="Описание")
        post_id = self.store.get_state(42)["post_id"]
        await self.action(f"p:toggle:{post_id}:youtube")
        await self.action(f"p:platforms_done:{post_id}")
        await self.message(text="завтра 12:00")
        return post_id

    async def test_duplicate_waits_and_explicit_override_is_persisted(self):
        first = await self.add_video()
        second = await self.add_video()
        self.assertEqual(self.store.get_post(first, 42)["status"], "queued")
        self.assertEqual(self.store.get_post(second, 42)["status"], "draft")
        state = self.store.get_state(42)
        self.assertEqual(state["step"], "duplicate")
        await self.action(f"p:dup_allow:{second}:{state['data']['nonce']}")
        post = self.store.get_post(second, 42)
        self.assertEqual(post["status"], "queued")
        self.assertTrue(post["targets"][0]["duplicate_allowed"])

    async def test_skip_keeps_existing_queue(self):
        first = await self.add_video()
        second = await self.add_video()
        state = self.store.get_state(42)
        await self.action(f"p:dup_skip:{second}:{state['data']['nonce']}")
        self.assertEqual(self.store.get_post(first, 42)["status"], "queued")
        self.assertEqual(self.store.get_post(second, 42)["status"], "draft")

    async def test_stale_override_does_not_queue(self):
        await self.add_video()
        second = await self.add_video()
        await self.action(f"p:dup_allow:{second}:stale")
        self.assertEqual(self.store.get_post(second, 42)["status"], "draft")
