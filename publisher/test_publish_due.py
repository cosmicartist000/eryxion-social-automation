import unittest
from unittest.mock import patch

import requests

from publisher import publish_due


class FakeResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self.ok = 200 <= status_code < 300
        self._payload = payload
        self.text = str(payload)

    def json(self):
        return self._payload


class FacebookFallbackTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.multiple(
            publish_due,
            PAGE_TOKEN="page-token",
            IG_TOKEN="ig-token",
            PAGE_ID="123",
        )
        self.env.start()
        self.addCleanup(self.env.stop)

    @patch("publisher.publish_due.requests.post")
    def test_page_token_success_does_not_try_fallback(self, post):
        post.return_value = FakeResponse(200, {"id": "photo-1", "post_id": "page_1"})
        post_id, attempts = publish_due.publish_facebook("https://example.com/a.jpg", "caption")
        self.assertEqual(post_id, "page_1")
        self.assertEqual(post.call_count, 1)
        self.assertEqual(attempts[0]["credential"], "page_access_token")

    @patch("publisher.publish_due.requests.post")
    def test_definite_page_token_rejection_tries_fallback_once(self, post):
        post.side_effect = [
            FakeResponse(400, {"error": {"message": "expired", "code": 190}}),
            FakeResponse(200, {"id": "photo-2", "post_id": "page_2"}),
        ]
        post_id, attempts = publish_due.publish_facebook("https://example.com/a.jpg", "caption")
        self.assertEqual(post_id, "page_2")
        self.assertEqual(post.call_count, 2)
        self.assertEqual(attempts[1]["credential"], "ig_access_token_fallback")

    @patch("publisher.publish_due.requests.post")
    def test_server_error_never_tries_fallback(self, post):
        post.return_value = FakeResponse(500, {"error": {"message": "server error"}})
        with self.assertRaises(publish_due.MetaPublishUncertain):
            publish_due.publish_facebook("https://example.com/a.jpg", "caption")
        self.assertEqual(post.call_count, 1)

    @patch("publisher.publish_due.requests.post")
    def test_timeout_never_tries_fallback(self, post):
        post.side_effect = requests.Timeout("timed out")
        with self.assertRaises(publish_due.MetaPublishUncertain):
            publish_due.publish_facebook("https://example.com/a.jpg", "caption")
        self.assertEqual(post.call_count, 1)

    @patch("publisher.publish_due.requests.post")
    def test_fallback_rejection_reports_both_attempts(self, post):
        post.side_effect = [
            FakeResponse(400, {"error": {"message": "page token rejected", "code": 190}}),
            FakeResponse(400, {"error": {"message": "ig token rejected", "code": 190}}),
        ]
        with self.assertRaises(publish_due.MetaPublishError) as ctx:
            publish_due.publish_facebook("https://example.com/a.jpg", "caption")
        self.assertIn("both failed", str(ctx.exception).lower())
        self.assertEqual(post.call_count, 2)

    @patch("publisher.publish_due.requests.post")
    def test_same_token_is_not_retried(self, post):
        publish_due.IG_TOKEN = publish_due.PAGE_TOKEN
        post.return_value = FakeResponse(400, {"error": {"message": "rejected", "code": 190}})
        with self.assertRaises(publish_due.MetaPublishError):
            publish_due.publish_facebook("https://example.com/a.jpg", "caption")
        self.assertEqual(post.call_count, 1)


if __name__ == "__main__":
    unittest.main()
