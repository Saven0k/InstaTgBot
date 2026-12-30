import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from instatgbot.storage import Store, utc_iso


class StorageTests(unittest.TestCase):
    def test_existing_targets_migrate_without_approval(self):
        pid = self.queued()
        with self.store._db() as db:
            db.execute("ALTER TABLE targets DROP COLUMN approved")
        self.store.init()
        targets = self.store.get_post(pid, 10)["targets"]
        self.assertTrue(targets)
        self.assertTrue(all(t["approved"] == 0 for t in targets))
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store = Store(self.root / "posts.db")
        self.store.init()
        self.media = self.root / "video.mp4"
        self.media.write_bytes(b"video")
        self.future = utc_iso(datetime.now(timezone.utc) + timedelta(days=1))

    def post(self):
        return self.store.create_post(10, 10, "file", str(self.media), "video.mp4", "Описание")

    def queued(self):
        pid = self.post()
        self.store.update_post(pid, 10, scheduled_at=self.future, platforms=["instagram", "vk"])
        self.assertTrue(self.store.schedule(pid, 10))
        return pid

    def test_owner_isolation_in_every_user_mutation(self):
        pid = self.post()
        self.assertIsNone(self.store.get_post(pid, 99))
        self.assertEqual(self.store.list_posts(99), [])
        self.assertFalse(self.store.update_post(pid, 99, caption="чужое"))
        self.assertFalse(self.store.schedule(pid, 99))
        self.assertFalse(self.store.cancel(pid, 99))
        with self.assertRaises(ValueError):
            self.store.set_state(99, "caption", pid)
        self.assertEqual(self.store.get_post(pid, 10)["caption"], "Описание")

    def test_queue_and_conversation_survive_new_store(self):
        pid = self.queued()
        self.store.set_state(10, "caption", pid, {"back": True})
        restarted = Store(self.root / "posts.db")
        restarted.init()
        self.assertEqual(restarted.get_post(pid, 10)["status"], "queued")
        self.assertEqual(restarted.get_state(10)["data"], {"back": True})

    def test_reconcile_preserves_other_targets_and_unblocks_editing(self):
        pid = self.queued()
        self.store.finish_target(pid, "vk", "unknown")
        self.store.finish_target(pid, "instagram", "blocked")
        self.store.finish_post(pid, "unknown")
        self.store.reconcile_published_target(pid, "vk", "https://vk.ru/clip-244273745_123")
        post = self.store.get_post(pid, 10)
        self.assertEqual(post["status"], "blocked")
        self.assertEqual({t["platform"]: t["status"] for t in post["targets"]},
                         {"vk": "published", "instagram": "blocked"})

    def test_schedule_requires_future_time_platform_and_existing_file(self):
        pid = self.post()
        with self.assertRaises(ValueError):
            self.store.schedule(pid, 10)
        self.store.update_post(pid, 10, scheduled_at=self.future)
        with self.assertRaises(ValueError):
            self.store.schedule(pid, 10)
        self.store.update_post(pid, 10, platforms=["youtube"])
        self.media.unlink()
        with self.assertRaises(ValueError):
            self.store.schedule(pid, 10)
        self.media.write_bytes(b"new")
        self.store.update_post(pid, 10, scheduled_at=utc_iso(datetime.now(timezone.utc)-timedelta(days=1)))
        with self.assertRaises(ValueError):
            self.store.schedule(pid, 10)

    def test_time_normalization_and_naive_time_rejection(self):
        pid = self.post()
        self.store.update_post(pid, 10, scheduled_at="2030-01-02T12:00:00+03:00")
        self.assertEqual(self.store.get_post(pid, 10)["scheduled_at"], "2030-01-02T09:00:00+00:00")
        with self.assertRaises(ValueError):
            self.store.update_post(pid, 10, scheduled_at="2030-01-02T12:00:00")

    def test_edit_removes_previous_approval_and_requires_reschedule(self):
        pid = self.queued()
        self.assertTrue(self.store.update_post(pid, 10, caption="Новая подпись"))
        self.assertEqual(self.store.get_post(pid, 10)["status"], "draft")
        self.assertIsNone(self.store.claim_due("2100-01-01T00:00:00Z"))
        self.assertTrue(self.store.schedule(pid, 10))

    def test_only_one_worker_claims_due_post(self):
        pid = self.queued()
        with ThreadPoolExecutor(max_workers=4) as executor:
            claims = list(executor.map(lambda _: self.store.claim_due("2100-01-01T00:00:00Z"), range(4)))
        claimed = [post for post in claims if post]
        self.assertEqual([post["id"] for post in claimed], [pid])
        self.assertFalse(self.store.cancel(pid, 10))
        self.assertFalse(self.store.update_post(pid, 10, caption="Поздно"))

    def test_cancelled_and_future_posts_are_not_claimed(self):
        pid = self.queued()
        self.assertIsNone(self.store.claim_due("2020-01-01T00:00:00Z"))
        self.assertTrue(self.store.cancel(pid, 10))
        self.assertIsNone(self.store.claim_due("2100-01-01T00:00:00Z"))
        self.assertEqual(self.store.list_posts(10), [])
        self.assertEqual(self.store.list_posts(10, history=True)[0]["status"], "cancelled")

    def test_interrupted_send_becomes_unknown_not_auto_retried(self):
        pid = self.queued()
        self.store.claim_due("2100-01-01T00:00:00Z")
        self.store.finish_target(pid, "instagram", "published", url="https://example.test/post")
        self.assertEqual(self.store.recover_interrupted(), 1)
        post = self.store.get_post(pid, 10)
        self.assertEqual(post["status"], "unknown")
        self.assertEqual({t["platform"]: t["status"] for t in post["targets"]},
                         {"instagram": "published", "vk": "unknown"})
        self.assertFalse(self.store.schedule(pid, 10))
        self.assertIsNone(self.store.claim_due("2100-01-01T00:00:00Z"))

    def test_partial_success_is_not_reset_when_rescheduled(self):
        pid = self.queued()
        self.store.claim_due("2100-01-01T00:00:00Z")
        self.store.finish_target(pid, "instagram", "published", url="https://example.test/post")
        self.store.finish_target(pid, "vk", "blocked", error="Не подключено")
        self.store.finish_post(pid, "blocked")
        self.assertTrue(self.store.schedule(pid, 10))
        post = self.store.get_post(pid, 10)
        self.assertEqual({t["platform"]: t["status"] for t in post["targets"]},
                         {"instagram": "published", "vk": "pending"})
        self.assertEqual(post["targets"][0]["url"], "https://example.test/post")

    def test_fields_and_platforms_are_validated(self):
        pid = self.post()
        with self.assertRaises(ValueError):
            self.store.update_post(pid, 10, status="published")
        with self.assertRaises(ValueError):
            self.store.update_post(pid, 10, platforms=["not-a-platform"])
        self.store.update_post(pid, 10, platforms=["vk", "vk", "max"])
        self.assertEqual(self.store.get_post(pid, 10)["platforms"], ["vk", "max"])

    def test_clear_conversation(self):
        self.store.set_state(10, "upload")
        self.assertEqual(self.store.get_state(10)["step"], "upload")
        self.store.clear_state(10)
        self.assertIsNone(self.store.get_state(10))


if __name__ == "__main__":
    unittest.main()
