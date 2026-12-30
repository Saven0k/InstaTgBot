import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

from instatgbot.storage import Store
from instatgbot.publishing import PublishResult
from instatgbot.worker import process_one


class DuplicateWorkerTests(unittest.IsolatedAsyncioTestCase):
    async def test_old_queued_copy_is_blocked_before_send(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            video = root / "video.mp4"
            video.write_bytes(b"video")
            store = Store(root / "db.sqlite3")
            store.init()
            when = datetime.now(timezone.utc) + timedelta(days=1)
            ids = []
            for _ in range(2):
                pid = store.create_post(42, 42, "file", str(video), "video.mp4")
                store.update_post(pid, 42, platforms=["youtube"], scheduled_at=when.isoformat())
                store.schedule(pid, 42, ["youtube"], allow_duplicates=["youtube"])
                ids.append(pid)
            # Имитируем две записи, поставленные в очередь до появления проверки.
            with store._db() as db:
                db.execute("UPDATE targets SET duplicate_allowed=0")
            adapter = type("Ready", (), {"enabled": True, "publish": AsyncMock(return_value=PublishResult("published"))})()
            with patch("instatgbot.worker.utc_now", return_value=(when + timedelta(seconds=1)).isoformat()):
                await process_one(store, {"youtube": adapter}, AsyncMock())
                await process_one(store, {"youtube": adapter}, AsyncMock())
            adapter.publish.assert_awaited_once()
            self.assertEqual(store.get_post(ids[1], 42)["targets"][0]["status"], "blocked")
