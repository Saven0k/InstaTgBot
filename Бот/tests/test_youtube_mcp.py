import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from instatgbot.youtube_mcp import YouTubePublisher


FAKE_SERVER = """
import json, sys
sys.stdin.reconfigure(encoding="utf-8")
for line in sys.stdin:
    m = json.loads(line)
    if "id" not in m:
        continue
    method = m["method"]
    if method == "initialize":
        result = {"protocolVersion": "2024-11-05", "capabilities": {}}
    elif method == "tools/list":
        result = {"tools": [{"name": n} for n in
                  ["get_my_channel", "upload_video", "upload_video_status"]]}
    else:
        p = m["params"]
        if p["name"] == "get_my_channel":
            result = {"content": [{"type": "text", "text": "Test channel"}]}
        elif p["name"] == "upload_video":
            a = p["arguments"]
            assert a["made_for_kids"] is False and a["confirm"] is True
            assert a["title"] == "Заголовок"
            result = {"content": [{"type": "text", "text":
                      json.dumps({"job_id": "job1", "done": False})}]}
        else:
            result = {"content": [{"type": "text", "text": json.dumps({
                "job_id": "job1", "done": True,
                "result": {"url": "https://youtu.be/abc123", "privacy_status": "public"}
            })}]}
    print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": result}), flush=True)
"""


class YouTubeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.entry = self.root / "fake.py"
        self.entry.write_text(FAKE_SERVER, encoding="utf-8")
        self.video = self.root / "video.mp4"
        self.video.write_bytes(b"fake video")

    def test_requires_explicit_audience_and_private_home(self):
        env = {"YOUTUBE_MCP_ENABLED": "true", "YOUTUBE_MCP_ENTRY": str(self.entry),
               "YOUTUBE_MCP_HOME": str(self.root), "YOUTUBE_NODE": sys.executable}
        with patch.dict(os.environ, env, clear=True):
            self.assertFalse(YouTubePublisher.from_environment().enabled)
            os.environ["YOUTUBE_MADE_FOR_KIDS"] = "false"
            self.assertTrue(YouTubePublisher.from_environment().enabled)
            os.environ["YOUTUBE_MCP_HOME"] = "relative"
            self.assertFalse(YouTubePublisher.from_environment().enabled)

    async def test_background_job_over_stdio(self):
        publisher = YouTubePublisher(sys.executable, self.entry, False)
        # Убираем паузу опроса только в этом тесте.
        with patch("instatgbot.youtube_mcp.asyncio.sleep", return_value=None):
            result = await publisher.publish({"media_path": str(self.video),
                                               "caption": "Заголовок\nОписание"}, "youtube")
        self.assertEqual(result.status, "published")
        self.assertEqual(result.url, "https://youtu.be/abc123")

    async def test_failed_auth_blocks_before_upload(self):
        self.entry.write_text(FAKE_SERVER.replace(
            'result = {"content": [{"type": "text", "text": "Test channel"}]}',
            'result = {"isError": True, "content": []}'), encoding="utf-8")
        result = await YouTubePublisher(sys.executable, self.entry, False).publish(
            {"media_path": str(self.video), "caption": "Заголовок"}, "youtube")
        self.assertEqual(result.status, "blocked")
