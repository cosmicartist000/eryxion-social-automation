"""Offline tests for Eryxion's weekly marketing strategist and copywriter."""
import os
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, os.path.dirname(__file__))
import content_agent


CATEGORIES = {"Digital Marketing", "Web Design", "Branding"}


def valid_post(category="Digital Marketing", headline="TURN MORE VISITORS INTO ENQUIRIES"):
    return {
        "category": category,
        "headline": headline,
        "subheadline": "Make every customer touchpoint easier to understand.",
        "caption": (
            "A useful digital experience helps customers understand your service, "
            "build confidence and take a clear next step. Review your message, page "
            "structure and contact path so interested visitors can enquire without "
            "unnecessary friction. Speak with Eryxion about a practical improvement."
        ),
        "hashtags": ["#DigitalMarketing", "#BusinessGrowth", "#SmallBusiness", "#Eryxion"],
        "strategic_angle": "Explain how a clear customer journey supports enquiries.",
        "target_audience": "Indian small business owners and founders",
        "funnel_stage": "consideration",
        "rationale": "Addresses friction between discovery and enquiry.",
    }


def topic(category, headline):
    return {
        "category": category,
        "headline": headline,
        "subheadline": "A practical improvement for growing businesses.",
        "caption": (
            "A clear business message helps customers understand what you offer "
            "and decide what to do next. Review the experience from discovery to "
            "enquiry and remove unnecessary friction. Talk to Eryxion about a "
            "practical way to improve your digital presence."
        ),
        "hashtags": ["#Eryxion", "#BusinessGrowth", "#SmallBusiness", "#DigitalStrategy"],
    }


class ContentAgentValidationTests(unittest.TestCase):
    def setUp(self):
        self.library = [
            topic("Digital Marketing", "MAKE YOUR DIGITAL MESSAGE CLEARER"),
            topic("Web Design", "BUILD A WEBSITE THAT GUIDES VISITORS"),
            topic("Branding", "MAKE YOUR BRAND EASIER TO RECOGNISE"),
        ]

    def test_normalises_valid_post_and_adds_eryxion_hashtag(self):
        post = valid_post()
        post["hashtags"] = ["#DigitalMarketing", "#BusinessGrowth", "#SmallBusiness", "#Strategy"]
        result = content_agent._normalise_post(post, CATEGORIES)
        self.assertEqual(result["category"], "Digital Marketing")
        self.assertIn("#Eryxion", result["hashtags"])
        self.assertEqual(result["funnel_stage"], "consideration")

    def test_rejects_category_outside_service_library(self):
        with self.assertRaisesRegex(ValueError, "Unsupported category"):
            content_agent._normalise_post(valid_post("Cryptocurrency"), CATEGORIES)

    def test_rejects_short_caption(self):
        post = valid_post()
        post["caption"] = "Too short."
        with self.assertRaisesRegex(ValueError, "Caption must"):
            content_agent._normalise_post(post, CATEGORIES)

    def test_rejects_misleading_claim(self):
        post = valid_post()
        post["caption"] = post["caption"] + " Guaranteed 100% results."
        with self.assertRaisesRegex(ValueError, "unsupported or misleading"):
            content_agent._normalise_post(post, CATEGORIES)

    def test_rejects_invalid_funnel_stage(self):
        post = valid_post()
        post["funnel_stage"] = "viral"
        with self.assertRaisesRegex(ValueError, "valid funnel stage"):
            content_agent._normalise_post(post, CATEGORIES)

    def test_fallback_avoids_recent_headlines_and_categories(self):
        recent = [
            {"headline": "MAKE YOUR DIGITAL MESSAGE CLEARER", "category": "Digital Marketing"},
            {"headline": "OLDER BRAND POST", "category": "Branding"},
        ]
        plan, theme = content_agent._fallback_plan(self.library, recent, 2)
        self.assertEqual(len(plan), 2)
        self.assertEqual(theme, "Curated topic library fallback")
        self.assertNotIn(
            "MAKE YOUR DIGITAL MESSAGE CLEARER",
            [item["topic"]["headline"] for item in plan],
        )
        self.assertTrue(all(item["strategy"]["content_source"] == "library_fallback" for item in plan))

    @patch.dict(os.environ, {}, clear=True)
    def test_missing_credentials_uses_curated_fallback(self):
        plan, theme = content_agent.build_weekly_plan({}, self.library, [], count=3)
        self.assertEqual(len(plan), 3)
        self.assertEqual(theme, "Curated topic library fallback")
        self.assertTrue(all(item["strategy"]["model"] == "" for item in plan))

    @patch.dict(os.environ, {"CLOUDFLARE_ACCOUNT_ID": "test-account", "CLOUDFLARE_API_TOKEN": "test-token"})
    @patch.object(content_agent.requests, "post")
    def test_ai_http_failure_falls_back_without_crashing(self, mock_post):
        response = Mock()
        response.ok = False
        response.status_code = 503
        response.text = "temporary unavailable"
        mock_post.return_value = response

        plan, theme = content_agent.build_weekly_plan({}, self.library, [], count=3)
        self.assertEqual(len(plan), 3)
        self.assertEqual(theme, "Curated topic library fallback")
        self.assertTrue(all(item["strategy"]["content_source"] == "library_fallback" for item in plan))

    @patch.dict(os.environ, {"CLOUDFLARE_ACCOUNT_ID": "test-account", "CLOUDFLARE_API_TOKEN": "test-token"})
    @patch.object(content_agent.requests, "post")
    def test_duplicate_ai_headlines_trigger_fallback(self, mock_post):
        post = valid_post()
        raw = {
            "campaign_theme": "Improve the customer journey",
            "posts": [post, dict(post), dict(post)],
        }
        response = Mock()
        response.ok = True
        response.json.return_value = {"success": True, "result": {"response": __import__("json").dumps(raw)}}
        mock_post.return_value = response

        plan, theme = content_agent.build_weekly_plan({}, self.library, [], count=3)
        self.assertEqual(len(plan), 3)
        self.assertEqual(theme, "Curated topic library fallback")
        self.assertTrue(all(item["strategy"]["content_source"] == "library_fallback" for item in plan))


if __name__ == "__main__":
    unittest.main()
