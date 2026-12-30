"""Локальная проверка одинаковых видео без обращения к площадкам."""
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import unittest

from instatgbot.storage import DuplicatePostError, Store, utc_iso


class DuplicateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store = Store(self.root / "posts.db")
        self.store.init()
        self.future = utc_iso(datetime.now(timezone.utc) + timedelta(days=1))
        self.a = self.root / "original.mp4"
        self.b = self.root / "copy.mp4"
        self.c = self.root / "different.mp4"
        self.a.write_bytes(b"same video bytes")
        self.b.write_bytes(self.a.read_bytes())
        self.c.write_bytes(b"another video")

    def post(self, path, owner=10, platforms=("youtube",)):
        pid = self.store.create_post(owner, owner, "file", str(path) if path else "", "video.mp4", "Описание")
        self.store.update_post(pid, owner, scheduled_at=self.future, platforms=list(platforms))
        return pid

    def test_equal_bytes_different_name_detected_and_blocked(self):
        first = self.post(self.a)
        self.assertTrue(self.store.schedule(first, 10, ["youtube"]))
        second = self.post(self.b)
        matches = self.store.find_duplicates(second, 10, ["youtube"])
        self.assertEqual([(m["post_id"], m["platform"]) for m in matches], [(first, "youtube")])
        with self.assertRaises(DuplicatePostError) as caught:
            self.store.schedule(second, 10, ["youtube"])
        self.assertEqual(caught.exception.matches[0]["post_id"], first)
        self.assertEqual(self.store.get_post(second, 10)["status"], "draft")

    def test_different_bytes_and_different_platform_are_allowed(self):
        first = self.post(self.a)
        self.store.schedule(first, 10, ["youtube"])
        different = self.post(self.c)
        other_platform = self.post(self.b, platforms=("vk",))
        self.assertEqual(self.store.find_duplicates(different, 10, ["youtube"]), [])
        self.assertEqual(self.store.find_duplicates(other_platform, 10, ["vk"]), [])
        self.assertTrue(self.store.schedule(other_platform, 10, ["vk"]))

    def test_owner_isolation_and_self_exclusion(self):
        first = self.post(self.a)
        self.store.schedule(first, 10, ["youtube"])
        other_owner = self.post(self.b, owner=20)
        self.assertEqual(self.store.find_duplicates(first, 10, ["youtube"]), [])
        self.assertEqual(self.store.find_duplicates(other_owner, 20, ["youtube"]), [])
        self.assertTrue(self.store.schedule(other_owner, 20, ["youtube"]))

    def test_published_and_unknown_are_detected_but_cancelled_is_not(self):
        first = self.post(self.a)
        self.store.schedule(first, 10, ["youtube"])
        self.store.finish_target(first, "youtube", "published", url="https://example.test/video")
        self.store.finish_post(first, "published")
        second = self.post(self.b)
        matches = self.store.find_duplicates(second, 10, ["youtube"])
        self.assertEqual(matches[0]["status"], "published")
        self.assertEqual(matches[0]["url"], "https://example.test/video")
        self.store.finish_target(first, "youtube", "unknown")
        self.store.finish_post(first, "unknown")
        self.assertEqual(self.store.find_duplicates(second, 10, ["youtube"])[0]["status"], "unknown")
        self.store.finish_target(first, "youtube", "pending")
        self.store.finish_post(first, "queued")
        self.store.cancel(first, 10)
        self.assertEqual(self.store.find_duplicates(second, 10, ["youtube"]), [])

    def test_override_is_explicit_and_survives_restart(self):
        first = self.post(self.a)
        self.store.schedule(first, 10, ["youtube"])
        second = self.post(self.b)
        self.assertTrue(self.store.schedule(second, 10, ["youtube"], allow_duplicates=["youtube"]))
        reopened = Store(self.root / "posts.db")
        reopened.init()
        post = reopened.get_post(second, 10)
        self.assertEqual(post["status"], "queued")
        self.assertTrue(post["targets"][0]["duplicate_allowed"])

    def test_published_fingerprint_survives_removal_of_original(self):
        first = self.post(self.a)
        self.store.schedule(first, 10, ["youtube"])
        self.store.finish_target(first, "youtube", "published", url="https://example.test/video")
        self.store.finish_post(first, "published")
        self.a.unlink()
        second = self.post(self.b)
        matches = self.store.find_duplicates(second, 10, ["youtube"])
        self.assertEqual(matches[0]["post_id"], first)

    def test_modified_file_is_hashed_again(self):
        first = self.post(self.a)
        self.store.schedule(first, 10, ["youtube"])
        self.a.write_bytes(b"new content with different length")
        second = self.post(self.b)
        self.assertEqual(self.store.find_duplicates(second, 10, ["youtube"]), [])

    def test_text_only_and_missing_files_do_not_crash(self):
        text = self.post(None, platforms=("telegram",))
        self.store.schedule(text, 10, ["telegram"])
        another = self.post(None, platforms=("telegram",))
        self.assertEqual(self.store.find_duplicates(another, 10, ["telegram"]), [])
        missing = self.post(self.root / "missing.mp4")
        with self.assertRaises(ValueError):
            self.store.find_duplicates(missing, 10, ["youtube"])

    def test_simultaneous_schedules_do_not_create_two_pending_copies(self):
        ids = [self.post(self.a), self.post(self.b)]

        def schedule(pid):
            try:
                return self.store.schedule(pid, 10, ["youtube"])
            except DuplicatePostError:
                return False

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(schedule, ids))
        self.assertEqual(sum(results), 1)
        self.assertEqual(sorted(self.store.get_post(pid, 10)["status"] for pid in ids), ["draft", "queued"])
