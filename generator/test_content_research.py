"""Offline tests for the Google News article resolver and evidence gate."""
import json
import os
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, os.path.dirname(__file__))
import content_research as research


class GoogleNewsResolverTests(unittest.TestCase):
    def test_extracts_article_id_from_rss_url(self):
        url = "https://news.google.com/rss/articles/CBMiExampleToken?oc=5"
        self.assertEqual(research._google_news_article_id(url), "CBMiExampleToken")

    def test_ignores_non_google_urls(self):
        self.assertIsNone(research._google_news_article_id("https://publisher.example/story/article"))

    def test_accepts_single_segment_article_slug(self):
        self.assertTrue(research._is_article_url("https://publisher.example/a-real-article-slug"))

    def test_rejects_common_section_landing_page(self):
        self.assertFalse(research._is_article_url("https://publisher.example/business"))

    def test_filters_javascript_and_cookie_boilerplate(self):
        self.assertTrue(research.is_boilerplate("This website works best with Javascript enabled. Please enable Javascript and reload."))
        self.assertTrue(research.is_boilerplate("We use cookies to improve your experience."))
        self.assertFalse(research.is_boilerplate("Indian small businesses are adopting AI tools to automate customer support."))

    def test_article_parser_drops_boilerplate_paragraphs(self):
        parser = research.ArticleText()
        parser.feed("<p>This website works best with Javascript enabled. Please enable Javascript and reload.</p><p>Small businesses are adopting AI tools to improve customer service and reduce repetitive work.</p>")
        self.assertEqual(len(parser.paragraphs), 1)
        self.assertIn("Small businesses", parser.paragraphs[0])

    @patch.object(research, "_google_news_signature", return_value=("1760000000", "signature"))
    @patch.object(research.requests, "post")
    def test_resolves_google_link_from_batched_rpc(self, mock_post, _mock_signature):
        publisher_url = "https://publisher.example/business/real-article"
        rpc_payload = ["garturlres", publisher_url]
        rpc_row = ["wrb.fr", research._GOOGLE_NEWS_RPC_ID, json.dumps(rpc_payload), None, None, None, "g0"]
        response = Mock()
        response.status_code = 200
        response.text = ")]}'\n" + json.dumps([rpc_row])
        response.raise_for_status.return_value = None
        mock_post.return_value = response

        google_url = "https://news.google.com/rss/articles/CBMiExampleToken?oc=5"
        result = research.resolve_google_news_urls([google_url])

        self.assertEqual(result[google_url], publisher_url)
        self.assertEqual(mock_post.call_count, 1)
        self.assertIn("Fbv4je", mock_post.call_args.kwargs["data"]["f.req"])

    @patch.object(research.requests, "get")
    def test_does_not_fetch_publisher_homepage_as_article(self, mock_get):
        source = {
            "title": "A specific article title about small business growth",
            "url": "https://news.google.com/rss/articles/CBMiExampleToken?oc=5",
            "publisher_url": "https://publisher.example",
            "publisher": "Publisher",
        }
        result = research.enrich_article(source)
        mock_get.assert_not_called()
        self.assertFalse(result["verified_article"])
        self.assertEqual(result["article_access"], "rss_snippet_only")


if __name__ == "__main__":
    unittest.main()
