"""Offline tests for the Google-only Eryxion market research agent."""
import os
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, os.path.dirname(__file__))
import google_market_research as research


class GoogleSearchParsingTests(unittest.TestCase):
    def test_parses_google_organic_result_and_snippet(self):
        html = """
        <div class="MjjYud">
          <a href="/url?q=https%3A%2F%2Fexample.com%2Farticle&sa=U">
            <h3>Small business advertising trends in India</h3>
          </a>
          <div class="VwiC3b">Indian businesses are changing how they reach customers online.</div>
        </div>
        """
        results, questions = research.parse_google_results(html)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["url"], "https://example.com/article")
        self.assertIn("Small business advertising trends", results[0]["title"])
        self.assertIn("changing how they reach customers", results[0]["snippet"])
        self.assertEqual(questions, [])

    def test_extracts_people_also_ask_questions(self):
        html = """
        <div data-q="How much should a small business spend on ads?"></div>
        <div data-question="Do local businesses need a website?"></div>
        """
        _, questions = research.parse_google_results(html)
        self.assertIn("How much should a small business spend on ads?", questions)
        self.assertIn("Do local businesses need a website?", questions)

    def test_ignores_google_internal_and_non_http_links(self):
        html = """
        <a href="https://www.google.com/search?q=other"><h3>Google search</h3></a>
        <a href="javascript:void(0)"><h3>Not a result</h3></a>
        <a href="https://publisher.example/real-article"><h3>Real publisher article result</h3></a>
        """
        results, _ = research.parse_google_results(html)
        self.assertEqual([item["url"] for item in results], ["https://publisher.example/real-article"])

    def test_google_full_redirect_url_is_unwrapped(self):
        self.assertEqual(
            research.unwrap_google_url("https://www.google.com/url?q=https%3A%2F%2Fpublisher.example%2Fstory"),
            "https://publisher.example/story",
        )

    def test_google_host_is_not_returned_as_publisher(self):
        self.assertEqual(research.unwrap_google_url("https://www.google.com/search?q=eryxion"), "")

    def test_research_covers_all_five_requested_areas(self):
        self.assertEqual(
            {area["id"] for area in research.RESEARCH_AREAS},
            {"social_media_trends", "current_affairs", "business_trends", "customer_demands", "market_status"},
        )

    def test_all_research_areas_have_targeted_queries(self):
        self.assertTrue(all(area["queries"] for area in research.RESEARCH_AREAS))
        self.assertTrue(all(area["services"] for area in research.RESEARCH_AREAS))

    @patch.object(research.requests, "get")
    def test_google_search_uses_india_locale_and_recency_filter(self, mock_get):
        response = Mock()
        response.text = '<a href="https://publisher.example/story"><h3>Example article title</h3></a>'
        response.content = response.text.encode("utf-8")
        response.status_code = 200
        response.url = "https://www.google.com/search?q=test"
        response.raise_for_status.return_value = None
        mock_get.return_value = response
        research.google_search("test query", "last_30_days")
        kwargs = mock_get.call_args.kwargs
        self.assertEqual(kwargs["params"]["gl"], "in")
        self.assertEqual(kwargs["params"]["hl"], "en")
        self.assertEqual(kwargs["params"]["tbs"], "qdr:m")
        self.assertEqual(kwargs["params"]["gbv"], "1")

    @patch.object(research.requests, "get")
    def test_google_search_reports_automated_traffic_challenge(self, mock_get):
        response = Mock()
        response.text = "Our systems have detected unusual traffic from your computer network"
        response.url = "https://www.google.com/sorry/index"
        response.raise_for_status.return_value = None
        mock_get.return_value = response
        with self.assertRaisesRegex(RuntimeError, "automated-traffic challenge"):
            research.google_search("test query", "last_30_days")

    @patch.object(research.requests, "get")
    def test_google_search_returns_bounded_live_response_diagnostics(self, mock_get):
        html = """
        <html><head><title>Google Search</title></head>
        <body><div>Results for a test query</div>
        <a href="https://publisher.example/real-story"><h3>Real publisher story about small business</h3></a>
        </body></html>
        """
        response = Mock()
        response.text = html
        response.content = html.encode("utf-8")
        response.status_code = 200
        response.url = "https://www.google.com/search?q=test"
        response.raise_for_status.return_value = None
        mock_get.return_value = response

        results, questions, _, diagnostics = research.google_search("test query", "last_30_days")

        self.assertEqual(len(results), 1)
        self.assertEqual(diagnostics["raw_anchor_count"], 1)
        self.assertEqual(diagnostics["anchor_samples"][0]["href"], "https://publisher.example/real-story")
        self.assertIn("Results for a test query", diagnostics["body_preview"])
        self.assertLessEqual(len(diagnostics["body_preview"]), 900)

    @patch.object(research.time, "sleep")
    @patch.object(research, "google_search")
    @patch.object(research.legacy, "enrich_article")
    def test_report_keeps_paa_as_search_interest_not_verified_demand(self, mock_enrich, mock_search, _mock_sleep):
        mock_search.return_value = (
            [{"url":"https://publisher.example/story","title":"India small business digital marketing trends","snippet":"Indian small businesses are using digital channels."}],
            ["How do small businesses get more customers online?"],
            "https://www.google.com/search?q=sample",
            {"response_status":200,"response_bytes":1000,"response_title":"Google Search","response_markers":{},"parsed_result_count":1},
        )
        def enrich(source):
            source.update({"verified_article":True,"verification_status":"verified_title_body_and_article_url",
                           "article_excerpt":"Indian small businesses use digital channels to reach customers.",
                           "resolved_url":source["url"],"article_access":"verified_article_text"})
            return source
        mock_enrich.side_effect = enrich
        report = research.collect_google_intelligence()
        self.assertTrue(report["people_also_ask"])
        self.assertIn("not measured customer demand", " ".join(report["content_research_notes"]))
        self.assertGreater(report["verified_article_count"], 0)

    def test_agent_does_not_use_non_google_discovery_fallbacks(self):
        path = os.path.join(os.path.dirname(__file__), "google_market_research.py")
        with open(path, encoding="utf-8") as handle:
            source = handle.read()
        self.assertNotIn("bing.com", source.lower())
        self.assertNotIn("news.google.com/rss", source.lower())


class SerperAndFailureTests(unittest.TestCase):
    @patch.dict(os.environ, {"SERPER_API_KEY": "test-key"})
    @patch.object(research.requests, "post")
    def test_serper_returns_results_and_paa(self, mock_post):
        response = Mock(status_code=200, content=b"{}")
        response.json.return_value = {
            "organic": [{"title": "Small business ads in India", "link": "https://publisher.example/a", "snippet": "Snippet text"}],
            "peopleAlsoAsk": [{"question": "How much should a small business spend on ads?"}],
        }
        response.raise_for_status.return_value = None
        mock_post.return_value = response
        results, questions, url, diag = research.serper_search("test query", "last_30_days")
        self.assertEqual(results[0]["url"], "https://publisher.example/a")
        self.assertEqual(questions, ["How much should a small business spend on ads?"])
        self.assertEqual(diag["parsed_result_count"], 1)
        body = mock_post.call_args.kwargs["json"]
        self.assertEqual((body["gl"], body["tbs"]), ("in", "qdr:m"))
        self.assertEqual(mock_post.call_args.kwargs["headers"]["X-API-KEY"], "test-key")

    @patch.dict(os.environ, {"SERPER_API_KEY": "k"})
    @patch.object(research.requests, "post")
    def test_serper_drops_social_domains_and_reports_reasons(self, mock_post):
        response = Mock(status_code=200, content=b"{}")
        response.json.return_value = {"organic": [
            {"title": "A reel about ads", "link": "https://www.instagram.com/reel/abc/", "snippet": "x"},
            {"title": "Real publisher article", "link": "https://publisher.example/a", "snippet": "y"},
            {"title": "No link here", "snippet": "z"},
        ]}
        response.raise_for_status.return_value = None
        mock_post.return_value = response
        results, _, _, diag = research.serper_search("q", "last_12_months")
        self.assertEqual([r["url"] for r in results], ["https://publisher.example/a"])
        self.assertEqual(diag["organic_count"], 3)
        self.assertEqual({d["reason"] for d in diag["dropped_samples"]}, {"excluded_social_domain", "no_usable_link"})
        body = mock_post.call_args.kwargs["json"]
        self.assertEqual(body["tbs"], "qdr:y")
        self.assertIn("-site:instagram.com", body["q"])

    @patch.dict(os.environ, {"SERPER_API_KEY": "k"})
    @patch.object(research.requests, "post")
    def test_question_queries_are_sent_plain_so_paa_can_appear(self, mock_post):
        response = Mock(status_code=200, content=b"{}")
        response.json.return_value = {"organic": [], "peopleAlsoAsk": [{"question": "Do small businesses need a website?"}]}
        response.raise_for_status.return_value = None
        mock_post.return_value = response
        _, questions, _, _ = research.serper_search("do small businesses need a website", "any")
        body = mock_post.call_args.kwargs["json"]
        self.assertNotIn("tbs", body)
        self.assertNotIn("-site:", body["q"])
        self.assertEqual(questions, ["Do small businesses need a website?"])

    @patch.dict(os.environ, {"SERPER_API_KEY": "k"})
    @patch.object(research.requests, "post")
    def test_goto_links_are_kept_as_pending_not_dropped(self, mock_post):
        goto = "https://www.google.com/goto?url=CAESabc&gsessionid=x"
        response = Mock(status_code=200, content=b"{}")
        response.json.return_value = {"organic": [
            {"title": "Direct result", "link": "https://publisher.example/a", "snippet": "s", "position": 1},
            {"title": "Wrapped result", "link": goto, "snippet": "t", "position": 2},
        ]}
        response.raise_for_status.return_value = None
        mock_post.return_value = response
        results, _, _, diag = research.serper_search("q", "last_12_months")
        self.assertEqual(len(results), 1)
        self.assertEqual(diag["goto_pending"][0]["goto_url"], goto)
        self.assertEqual(diag["goto_pending"][0]["rank"], 2)

    def test_resolve_goto_follows_google_hops_to_publisher(self):
        hop1 = Mock(status_code=302, headers={"Location": "https://www.google.com.hk/goto?url=zzz"})
        hop2 = Mock(status_code=302, headers={"Location": "https://publisher.example/story"})
        session = Mock()
        session.get.side_effect = [hop1, hop2]
        url, reason = research.resolve_goto_url("https://www.google.com/goto?url=abc", session)
        self.assertEqual((url, reason), ("https://publisher.example/story", ""))

    def test_resolve_goto_reports_failure_reason(self):
        session = Mock()
        session.get.return_value = Mock(status_code=429, headers={})
        url, reason = research.resolve_goto_url("https://www.google.com/goto?url=abc", session)
        self.assertEqual(url, "")
        self.assertIn("429", reason)

    def test_is_goto_link(self):
        self.assertTrue(research.is_goto_link("https://www.google.com/goto?url=CAES"))
        self.assertTrue(research.is_goto_link("https://google.com/goto?url=CAES"))
        self.assertFalse(research.is_goto_link("https://publisher.example/goto?url=x"))
        self.assertFalse(research.is_goto_link("https://www.google.com/search?q=x"))

    @patch.dict(os.environ, {"SERPER_API_KEY": "k"})
    def test_collect_resolves_deferred_goto_links_into_sources(self):
        pending = [{"goto_url": "https://www.google.com/goto?url=abc", "title": "Wrapped India SME marketing guide",
                    "snippet": "digital marketing for small business", "rank": 2}]
        diag = {"response_status": 200, "goto_pending": pending}
        areas = [{"id": "a", "label": "A", "freshness": "any", "queries": ["q"], "services": ["Digital marketing"]}]
        with patch.object(research, "RESEARCH_AREAS", areas), \
             patch.object(research, "serper_search", return_value=([], [], "https://g/search", diag)), \
             patch.object(research, "resolve_goto_url", return_value=("https://publisher.example/guide", "")), \
             patch.object(research, "GOTO_SETTLE_SECONDS", 0), patch.object(research, "REQUEST_DELAY_SECONDS", 0), \
             patch.object(research, "GOTO_RESOLVE_DELAY", 0), \
             patch.object(research.legacy, "enrich_article", side_effect=lambda item: item), \
             patch.object(research.legacy, "source_quality_assessment", return_value={}), \
             patch.object(research.legacy, "geographic_scope_from_article", return_value="india"), \
             patch.object(research.legacy, "canonical_domain", return_value="publisher.example"):
            report = research.collect_google_intelligence()
        self.assertEqual(report["diagnostics"]["goto_links_found"], 1)
        self.assertEqual(report["diagnostics"]["goto_resolved"], 1)
        self.assertEqual(report["sources"][0]["url"], "https://publisher.example/guide")
        self.assertEqual(report["sources"][0]["google_rank"], 2)

    def test_customer_demands_has_no_date_filter_so_paa_can_appear(self):
        area = next(a for a in research.RESEARCH_AREAS if a["id"] == "customer_demands")
        self.assertEqual(area["freshness"], "any")

    @patch.dict(os.environ, {"SERPER_API_KEY": "bad"})
    @patch.object(research.requests, "post")
    def test_serper_bad_key_raises(self, mock_post):
        mock_post.return_value = Mock(status_code=403)
        with self.assertRaises(RuntimeError):
            research.serper_search("q", "last_12_months")

    @patch.dict(os.environ, {"SERPER_API_KEY": "k"})
    def test_run_search_prefers_serper_when_key_set(self):
        with patch.object(research, "serper_search", return_value=([], [], "u", {})) as serper, \
             patch.object(research, "google_search") as html:
            research.run_search("q", "last_30_days")
        serper.assert_called_once()
        html.assert_not_called()

    def test_enablejs_shell_page_is_flagged_as_blocked(self):
        shell = ('<html><head><title>Google Search</title></head><body>Please click '
                 '<a href="/httpservice/retry/enablejs?sei=abc">here</a> if you are not redirected within a few seconds.</body></html>')
        response = Mock(status_code=200, text=shell, content=shell.encode(), url="https://www.google.com/search?q=t")
        response.raise_for_status.return_value = None
        with patch.object(research.requests, "get", return_value=response):
            with self.assertRaises(RuntimeError) as ctx:
                research.google_search("t", "last_30_days")
        self.assertIn("javascript_shell': True", str(ctx.exception))

    def test_run_is_not_trustworthy_when_most_queries_empty(self):
        bad = {"diagnostics": {"google_queries_attempted": 21, "queries_with_results": 0}}
        good = {"diagnostics": {"google_queries_attempted": 21, "queries_with_results": 20}}
        self.assertFalse(research.run_is_trustworthy(bad))
        self.assertTrue(research.run_is_trustworthy(good))


if __name__ == "__main__":
    unittest.main()
