import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from instatgbot.facebook_publisher import FacebookPublisher, LOGIN_MARKER, page_slug, is_facebook_page
from instatgbot.publishing import PLATFORMS, build_publishers
from instatgbot.storage import PLATFORMS as STORAGE_PLATFORMS


class FacebookTests(unittest.IsolatedAsyncioTestCase):
    def test_platform_and_configuration(self):
        self.assertIn("facebook", PLATFORMS)
        self.assertIn("facebook", STORAGE_PLATFORMS)
        self.assertIsNone(page_slug("../bad"))
        self.assertEqual(page_slug("Medrosa.Clinic"), "Medrosa.Clinic")
        self.assertFalse(is_facebook_page("https://facebook.com.evil.test/Medrosa", "Medrosa"))
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp)
            self.assertFalse(FacebookPublisher("Medrosa", "Медроса", profile, True).enabled)
            (profile / LOGIN_MARKER).write_text("Medrosa|Медроса", encoding="utf-8")
            self.assertTrue(FacebookPublisher("Medrosa", "Медроса", profile, True).enabled)
            with patch.dict("os.environ", {"FB_PAGE_SLUG": "Medrosa", "FB_PAGE_NAME": "Медроса",
                            "FB_PLAYWRIGHT_PROFILE": tmp, "FB_PLAYWRIGHT_ENABLED": "true"}):
                self.assertTrue(build_publishers()["facebook"].enabled)

    async def test_disabled_and_empty(self):
        self.assertEqual((await FacebookPublisher().publish({"caption": "text"}, "facebook")).status, "blocked")
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp)
            (profile / LOGIN_MARKER).write_text("Medrosa|Медроса", encoding="utf-8")
            publisher = FacebookPublisher("Medrosa", "Медроса", profile, True)
            self.assertEqual((await publisher.publish({}, "facebook")).status, "failed")
