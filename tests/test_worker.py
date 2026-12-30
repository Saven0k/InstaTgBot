import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
import unittest
from unittest.mock import AsyncMock, patch

from instatgbot.storage import Store
from instatgbot.publishing import PublishResult, build_publishers
from instatgbot.worker import process_one


class WorkerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.media = Path(self.tmp.name) / "video.mp4"
        self.media.write_bytes(b"video")
        self.store = Store(Path(self.tmp.name) / "db.sqlite3")
        self.store.init()
        self.when = datetime.now(timezone.utc) + timedelta(days=1)
        self.post_id = self.store.create_post(42, 42, "file", str(self.media), "video.mp4", "Описание")
        self.store.update_post(self.post_id, 42, platforms=["instagram", "vk", "max", "youtube"], scheduled_at=self.when.isoformat())
        self.store.schedule(self.post_id, 42, ["instagram", "vk", "max", "youtube"])
        self.notify = AsyncMock()

    async def process(self, publishers=None, delay=1):
        with patch("instatgbot.worker.utc_now", return_value=(self.when + timedelta(seconds=delay)).isoformat()):
            return await process_one(self.store, publishers or build_publishers(), self.notify)

    async def test_unconnected_adapters_never_report_success_and_are_not_repeated(self):
        self.assertTrue(await self.process())
        post = self.store.get_post(self.post_id, 42)
        self.assertEqual(post["status"], "blocked")
        self.assertEqual({x["status"] for x in post["targets"]}, {"blocked"})
        self.assertEqual(len(post["targets"]), 4)
        self.assertFalse(await self.process())
        self.notify.assert_awaited_once()

    async def test_timeout_unknown_never_automatically_retried(self):
        class TimeoutPublisher:
            enabled = True
            publish = AsyncMock(side_effect=TimeoutError)
        publisher = TimeoutPublisher()
        adapters = build_publishers()
        adapters["instagram"] = publisher
        await self.process(adapters)
        self.assertEqual(self.store.get_post(self.post_id, 42)["status"], "unknown")
        self.assertFalse(await self.process(adapters))
        publisher.publish.assert_awaited_once()

    async def test_partial_success_not_sent_again_on_explicit_reschedule(self):
        class SuccessfulPublisher:
            enabled = True
            publish = AsyncMock(return_value=PublishResult("published", url="https://example.com/post"))
        publisher = SuccessfulPublisher()
        adapters = build_publishers()
        adapters["instagram"] = publisher
        await self.process(adapters)
        self.store.update_post(self.post_id, 42, scheduled_at=self.when.isoformat())
        self.store.schedule(self.post_id, 42, ["instagram", "vk", "max", "youtube"])
        await self.process(adapters)
        publisher.publish.assert_awaited_once()
        self.assertEqual(self.store.get_post(self.post_id, 42)["targets"][0]["url"], "https://example.com/post")

    async def test_missed_schedule_blocks_live_adapter(self):
        adapter = type("Ready", (), {"enabled": True, "publish": AsyncMock()})()
        await self.process({x: adapter for x in build_publishers()}, delay=901)
        adapter.publish.assert_not_awaited()
        post = self.store.get_post(self.post_id, 42)
        self.assertEqual(post["status"], "blocked")
        self.assertIn("15 минут", post["targets"][0]["error"])

    async def test_newly_connected_platform_cannot_use_old_approval(self):
        # Подтверждение было сделано до подключения YouTube.
        with self.store._db() as db:
            db.execute("UPDATE targets SET approved=0 WHERE post_id=? AND platform='youtube'", (self.post_id,))
        adapter = type("Ready", (), {"enabled": True, "publish": AsyncMock()})()
        adapters = build_publishers()
        adapters["youtube"] = adapter
        await self.process(adapters)
        adapter.publish.assert_not_awaited()
        target = next(t for t in self.store.get_post(self.post_id, 42)["targets"] if t["platform"] == "youtube")
        self.assertEqual(target["status"], "blocked")

    async def test_missing_file_not_sent(self):
        self.media.unlink()
        adapter = type("Ready", (), {"enabled": True, "publish": AsyncMock()})()
        await self.process({x: adapter for x in build_publishers()})
        adapter.publish.assert_not_awaited()
        self.assertEqual(self.store.get_post(self.post_id, 42)["status"], "failed")

    async def test_notification_failure_does_not_repeat_publication(self):
        self.notify.side_effect = RuntimeError("network")
        self.assertTrue(await self.process())
        self.assertEqual(self.store.get_post(self.post_id, 42)["status"], "blocked")
        self.assertFalse(await self.process())
