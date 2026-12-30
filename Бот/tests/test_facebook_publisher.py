import unittest
from unittest.mock import AsyncMock, patch

from instatgbot.facebook_publisher import FacebookPublisher
from instatgbot.publishing import PLATFORMS, PublishResult, build_publishers
from instatgbot.storage import PLATFORMS as STORAGE_PLATFORMS


class FacebookTests(unittest.IsolatedAsyncioTestCase):
    def test_platform_and_configuration(self):
        self.assertIn("facebook", PLATFORMS)
        self.assertIn("facebook", STORAGE_PLATFORMS)
        self.assertFalse(FacebookPublisher("12", "secret", requested=False).enabled)
        self.assertFalse(FacebookPublisher("../12", "secret", requested=True).enabled)
        self.assertFalse(FacebookPublisher("12", "secret", "bad", True).enabled)
        with patch.dict("os.environ", {"FACEBOOK_PUBLISH_ENABLED": "true", "FACEBOOK_PAGE_ID": "123",
                                      "FACEBOOK_PAGE_ACCESS_TOKEN": "secret", "FACEBOOK_GRAPH_VERSION": "v27.0"}):
            self.assertTrue(build_publishers()["facebook"].enabled)

    async def test_disabled_and_empty(self):
        self.assertEqual((await FacebookPublisher().publish({"caption": "text"}, "facebook")).status, "blocked")
        publisher = FacebookPublisher("123", "secret", requested=True)
        self.assertEqual((await publisher.publish({}, "facebook")).status, "failed")

    async def test_text_uses_feed(self):
        publisher = FacebookPublisher("123", "secret", requested=True)
        with patch.object(publisher, "_send", new_callable=AsyncMock) as send:
            send.return_value = PublishResult("published", "https://www.facebook.com/123_456")
            result = await publisher.publish({"caption": "Текст"}, "facebook")
        self.assertEqual(result.status, "published")
        self.assertTrue(send.call_args.args[1].endswith("/123/feed"))
        self.assertEqual(send.call_args.args[3], {"message": "Текст"})
