import unittest
from unittest.mock import patch

import publish_due


class FakeResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self.ok = 200 <= status_code < 300
        self._payload = payload
        self.text = str(payload)

    def json(self):
        return self._payload


class UnifiedMetaTokenTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.multiple(
            publish_due,
            PAGE_TOKEN="shared-page-token",
            IG_TOKEN="shared-page-token",
            PAGE_ID="123",
            IG_ID="456",
        )
        self.env.start()
        self.addCleanup(self.env.stop)

    @patch("publish_due.requests.post")
    def test_facebook_uses_shared_page_token(self, post):
        post.return_value = FakeResponse(200, {"id": "photo-1", "post_id": "page_1"})
        post_id, attempts = publish_due.publish_facebook("https://example.com/a.jpg", "caption")
        self.assertEqual(post_id, "page_1")
        self.assertEqual(post.call_count, 1)
        self.assertEqual(post.call_args.kwargs["data"]["access_token"], "shared-page-token")
        self.assertEqual(attempts[0]["credential"], "shared_page_access_token")

    @patch("publish_due.requests.post")
    def test_facebook_error_does_not_try_second_token(self, post):
        post.return_value = FakeResponse(400, {"error": {"message": "permission denied", "code": 200}})
        with self.assertRaises(publish_due.MetaPublishError):
            publish_due.publish_facebook("https://example.com/a.jpg", "caption")
        self.assertEqual(post.call_count, 1)

    @patch("publish_due.requests.post")
    def test_facebook_timeout_does_not_retry_and_risk_duplicate(self, post):
        import requests
        post.side_effect = requests.Timeout("timed out")
        with self.assertRaises(publish_due.MetaPublishUncertain):
            publish_due.publish_facebook("https://example.com/a.jpg", "caption")
        self.assertEqual(post.call_count, 1)

    @patch("publish_due.requests.get")
    @patch("publish_due.requests.post")
    def test_instagram_uses_same_token_for_container_and_publish(self, post, get):
        post.side_effect = [
            FakeResponse(200, {"id": "container-1"}),
            FakeResponse(200, {"id": "media-1"}),
        ]
        get.return_value = FakeResponse(200, {"status_code": "FINISHED"})
        media_id = publish_due.publish_instagram("https://example.com/a.jpg", "caption")
        self.assertEqual(media_id, "media-1")
        self.assertEqual(post.call_count, 2)
        self.assertTrue(all(call.kwargs["data"]["access_token"] == "shared-page-token" for call in post.call_args_list))
        self.assertEqual(get.call_args.kwargs["params"]["access_token"], "shared-page-token")


if __name__ == "__main__":
    unittest.main()
