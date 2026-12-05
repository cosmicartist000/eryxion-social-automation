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


    def test_canonical_domain_collapses_mobile_mirror(self):
        self.assertEqual(research.canonical_domain("https://m.dailyhunt.in/story/one"), "dailyhunt.in")
        self.assertEqual(research.canonical_domain("https://www.example.co.in/story"), "example.co.in")

    def test_known_aggregator_is_not_independent_evidence(self):
        source = {"url": "https://m.dailyhunt.in/news/india/story", "publisher": "Dailyhunt"}
        self.assertTrue(research.is_aggregator_source(source))

    def test_india_scope_is_not_inferred_from_domain_only(self):
        source = {
            "title": "Small business automation trends",
            "article_title": "Small business automation trends",
            "article_excerpt": "Companies are adopting workflow tools to reduce manual work.",
            "resolved_url": "https://publisher.in/story/automation",
        }
        self.assertEqual(research.geographic_scope_from_article(source), "unclear")

    def test_sources_need_specific_topic_overlap(self):
        first = {"title": "Indian clinics automate appointment booking", "article_excerpt": "Clinics use online booking systems to reduce missed appointments."}
        same_topic = {"title": "Hospitals improve appointment scheduling", "article_excerpt": "Healthcare providers use digital booking to reduce missed visits."}
        unrelated = {"title": "Indian retailers expand online shopping", "article_excerpt": "Retail brands use video commerce to sell products."}
        self.assertTrue(research.sources_share_topic(first, same_topic))
        self.assertFalse(research.sources_share_topic(first, unrelated))

    def test_independent_evidence_requires_distinct_canonical_domains(self):
        one = {"verified_article": True, "resolved_url": "https://www.example.com/a"}
        mirror = {"verified_article": True, "resolved_url": "https://news.example.com/b"}
        another = {"verified_article": True, "resolved_url": "https://publisher.co.in/story"}
        self.assertFalse(research.has_independent_evidence([one, mirror]))
        self.assertTrue(research.has_independent_evidence([one, another]))


    def test_syndicated_titles_are_detected_across_domains(self):
        first = {"title": "How Indian small businesses automate customer support"}
        copy = {"title": "How Indian small businesses automate customer support"}
        self.assertGreaterEqual(research.article_title_similarity(first, copy), 0.85)



    def test_article_relevance_uses_fetched_article_body(self):
        search = research.SEARCHES[0]
        relevant = {
            "title": "Small businesses in India adopt digital tools",
            "article_title": "Small businesses in India adopt digital tools",
            "article_excerpt": "Indian MSMEs are improving digital adoption and online presence to reach customers.",
        }
        irrelevant = {
            "title": "New consumer electronics launches",
            "article_title": "New consumer electronics launches",
            "article_excerpt": "The latest smartphone and television products are arriving in stores.",
        }
        self.assertGreaterEqual(research.article_relevance_score(relevant, search), research.MIN_ARTICLE_RELEVANCE)
        self.assertLess(research.article_relevance_score(irrelevant, search), research.MIN_ARTICLE_RELEVANCE)


class ResearchQualityRegressionTests(unittest.TestCase):
    def test_registrable_domains_handle_compound_suffixes(self):
        self.assertEqual(research.canonical_domain("https://sbr.com.sg/article/story"), "sbr.com.sg")
        self.assertEqual(research.canonical_domain("https://news.publisher.co.za/story"), "publisher.co.za")
        self.assertEqual(research.canonical_domain("https://m.example.co.in/story"), "example.co.in")

    def test_social_commerce_brand_is_not_local_service_website_evidence(self):
        search = next(s for s in research.SEARCHES if s["id"] == "local_business_presence")
        source = {
            "title": "Naar Takes Indian Homegrown Brands Global Through Video-Led Social Commerce",
            "article_title": "Naar Takes Indian Homegrown Brands Global Through Video-Led Social Commerce",
            "article_excerpt": "Naar is a story-led e-commerce and SME-enablement platform helping Indian artisans and homegrown brands reach global consumers through livestream shopping, video content and in-app checkout.",
        }
        details = research.article_relevance_details(source, search)
        self.assertEqual(details["article_subject_type"], "product_brand_or_ecommerce")
        self.assertFalse(details["passes"])
        self.assertLess(details["score"], research.MIN_ARTICLE_RELEVANCE)

    def test_local_service_business_requires_service_and_online_presence_evidence(self):
        search = next(s for s in research.SEARCHES if s["id"] == "local_business_presence")
        relevant = {
            "title": "Dental clinics improve patient enquiries with websites and local search",
            "article_title": "Dental clinics improve patient enquiries with websites and local search",
            "article_excerpt": "Independent dental clinics are using websites, Google Business Profiles and online appointment booking to help nearby patients find providers and request appointments.",
        }
        generic = {
            "title": "Indian small businesses grow through digital channels",
            "article_title": "Indian small businesses grow through digital channels",
            "article_excerpt": "Homegrown product brands are using social commerce, livestream shopping and e-commerce platforms to reach new consumers.",
        }
        self.assertTrue(research.article_relevance_details(relevant, search)["passes"])
        self.assertFalse(research.article_relevance_details(generic, search)["passes"])

    def test_every_theme_uses_multiple_targeted_discovery_queries(self):
        self.assertTrue(all(len(item.get("queries", [])) >= 3 for item in research.SEARCHES))
        self.assertGreaterEqual(research.MAX_SOURCES, 40)

    def test_automation_theme_requires_both_sme_and_automation_evidence(self):
        search = next(s for s in research.SEARCHES if s["id"] == "business_automation")
        relevant = {
            "title": "Indian MSMEs adopt workflow automation for invoice processing",
            "article_title": "Indian MSMEs adopt workflow automation for invoice processing",
            "article_excerpt": "Small enterprises are using business process automation and AI tools to reduce manual invoice processing and improve daily operations.",
        }
        generic = {
            "title": "AI platform launches new features",
            "article_title": "AI platform launches new features",
            "article_excerpt": "A technology vendor released a new generative AI model for enterprise developers.",
        }
        self.assertTrue(research.article_relevance_details(relevant, search)["passes"])
        self.assertFalse(research.article_relevance_details(generic, search)["passes"])


    def test_semantic_relevance_requires_a_verbatim_article_quote(self):
        source = {
            "query_id": "business_automation",
            "article_excerpt": "Indian MSMEs are using workflow automation to reduce manual invoice processing and improve daily operations.",
        }
        valid = {
            "relevance": "relevant", "subject_type": "msme_or_small_business",
            "confidence": 88, "rationale": "The article covers SME workflow automation.",
            "evidence_quote": "workflow automation to reduce manual invoice processing",
        }
        invalid = dict(valid, evidence_quote="This fabricated quote is not in the article.")
        self.assertTrue(research.validate_ai_article_classification(source, valid)["passes"])
        self.assertFalse(research.validate_ai_article_classification(source, invalid)["passes"])

    def test_primary_msme_subject_is_not_misclassified_by_incidental_product_terms(self):
        cases = [
            {
                "title": "Small businesses, bigger markets: How NI-MSME is helping India's MSMEs go digital",
                "article_title": "Small businesses, bigger markets: How NI-MSME is helping India's MSMEs go digital",
                "article_excerpt": "The programme supports MSMEs with digital adoption and market access. It also discusses product categories and examples from participating enterprises.",
            },
            {
                "title": "15 Best AI Tools for Small Businesses in 2027",
                "article_title": "15 Best AI Tools for Small Businesses in 2027",
                "article_excerpt": "Small businesses can use AI tools to automate routine work, improve productivity and support customer service. Product examples are included.",
            },
            {
                "title": "What a small business should expect from its website in the age of AI search",
                "article_title": "What a small business should expect from its website in the age of AI search",
                "article_excerpt": "A business website helps customers discover services, evaluate providers and make enquiries. Product examples may appear in the article.",
            },
        ]
        for source in cases:
            with self.subTest(title=source["title"]):
                self.assertEqual(research.classify_business_type(source), "msme_or_small_business")

    def test_ai_subject_label_does_not_override_nonlocal_theme_relevance(self):
        source = {
            "query_id": "small_business_india",
            "title": "What a small business should expect from its website in the age of AI search",
            "article_title": "What a small business should expect from its website in the age of AI search",
            "article_excerpt": "Indian small businesses need a website that helps customers discover services, evaluate providers and make enquiries with confidence.",
        }
        assessment = {
            "relevance": "relevant", "subject_type": "local_service_business",
            "confidence": 84, "rationale": "The article explains website expectations for small businesses.",
            "evidence_quote": "Indian small businesses need a website that helps customers discover services",
        }
        result = research.validate_ai_article_classification(source, assessment)
        self.assertTrue(result["passes"])
        self.assertEqual(result["deterministic_subject_type"], "msme_or_small_business")
        self.assertEqual(result["ai_subject_type"], "local_service_business")

    def test_semantic_rejection_exposes_each_failed_gate(self):
        source = {
            "query_id": "business_automation",
            "article_excerpt": "Indian MSMEs are using workflow automation to reduce manual invoice processing.",
        }
        assessment = {
            "relevance": "uncertain", "subject_type": "technology_vendor",
            "confidence": 52, "rationale": "Insufficient evidence.",
            "evidence_quote": "A fabricated quotation absent from the article.",
        }
        result = research.validate_ai_article_classification(source, assessment)
        self.assertFalse(result["passes"])
        self.assertEqual(result["ai_relevance"], "uncertain")
        self.assertEqual(result["ai_confidence"], 52)
        self.assertFalse(result["quote_valid"])
        self.assertEqual(
            set(result["failure_reasons"]),
            {"ai_relevance_not_relevant", "evidence_quote_missing_or_not_verbatim"},
        )
        self.assertIn("not found verbatim", result["quote_failure_reason"])

    def test_semantic_classifier_cannot_relabel_product_brand_as_local_service(self):
        source = {
            "query_id": "local_business_presence",
            "title": "Naar Takes Indian Homegrown Brands Global Through Video-Led Social Commerce",
            "article_title": "Naar Takes Indian Homegrown Brands Global Through Video-Led Social Commerce",
            "article_excerpt": "Naar is a story-led e-commerce and SME-enablement platform helping Indian artisans and homegrown brands reach global consumers through livestream shopping and in-app checkout.",
        }
        assessment = {
            "relevance": "relevant", "subject_type": "local_service_business",
            "confidence": 95, "rationale": "Incorrect model label for test.",
            "evidence_quote": "e-commerce and SME-enablement platform helping Indian artisans",
        }
        self.assertFalse(research.validate_ai_article_classification(source, assessment)["passes"])


    def test_topic_cluster_excludes_unrelated_articles_from_same_theme(self):
        shared_a = {
            "query_id": "local_business_presence", "verified_article": True,
            "resolved_url": "https://clinicnews.example.com/a",
            "title": "Dental clinics improve appointment booking",
            "article_excerpt": "Clinics use online appointment booking and websites to reduce missed visits.",
        }
        shared_b = {
            "query_id": "local_business_presence", "verified_article": True,
            "resolved_url": "https://healthreport.example.org/b",
            "title": "Hospitals improve patient appointment scheduling",
            "article_excerpt": "Healthcare providers use digital booking to reduce missed appointments and visits.",
        }
        unrelated = {
            "query_id": "local_business_presence", "verified_article": True,
            "resolved_url": "https://marketing.example.net/c",
            "title": "Retail brands expand video commerce",
            "article_excerpt": "Product brands use livestream shopping and social commerce to sell products.",
        }
        cluster = research.corroborated_source_cluster([shared_a, shared_b, unrelated])
        self.assertEqual({s["title"] for s in cluster}, {shared_a["title"], shared_b["title"]})

    def test_subdomains_do_not_inflate_confidence_domain_count(self):
        sources = [
            {"resolved_url": "https://www.publisher.example.com/a", "domain": "www.publisher.example.com", "article_relevance_score": 80, "publisher_tier": "established_media"},
            {"resolved_url": "https://news.publisher.example.com/b", "domain": "news.publisher.example.com", "article_relevance_score": 80, "publisher_tier": "established_media"},
            {"resolved_url": "https://m.publisher.example.com/c", "domain": "m.publisher.example.com", "article_relevance_score": 80, "publisher_tier": "established_media"},
        ]
        self.assertEqual(research.confidence_from_evidence(sources), "low")

    def test_registered_domain_is_not_destroyed_when_its_name_is_news(self):
        self.assertEqual(research.canonical_domain("https://news.co.uk/article"), "news.co.uk")
        self.assertEqual(research.canonical_domain("https://news.publisher.co.uk/article"), "publisher.co.uk")

    @patch.object(research, "resolve_google_news_urls", return_value={})
    @patch.object(research, "enrich_article", side_effect=lambda item: {
        **item, "verified_article": False, "resolved_url": None,
        "verification_status": "test_unverified",
    })
    @patch.object(research.requests, "get")
    def test_discovery_prefilter_ranks_instead_of_discarding_low_keyword_match(
        self, mock_get, _mock_enrich, _mock_resolve
    ):
        from email.utils import format_datetime
        from datetime import datetime, timezone
        item = (
            "<item><title>Independent dental practice adds online appointment booking</title>"
            "<link>https://news.google.com/rss/articles/CBMiTestToken</link>"
            "<description>Patients can request appointments online.</description>"
            f"<pubDate>{format_datetime(datetime.now(timezone.utc))}</pubDate>"
            "<source url='https://publisher.example.com'>Publisher</source></item>"
        )
        populated = Mock()
        populated.content = f"<rss><channel>{item}</channel></rss>".encode()
        populated.raise_for_status.return_value = None
        empty = Mock()
        empty.content = b"<rss><channel></channel></rss>"
        empty.raise_for_status.return_value = None
        mock_get.side_effect = [populated] + [empty] * 11

        research.COLLECTION_DIAGNOSTICS.clear()
        result = research.collect_sources()

        self.assertEqual(len(result), 0)  # Article is unverified, not silently lost at discovery.
        self.assertEqual(research.COLLECTION_DIAGNOSTICS["feed_items_returned"], 1)
        self.assertEqual(research.COLLECTION_DIAGNOSTICS["candidate_count"], 1)
        self.assertEqual(research.COLLECTION_DIAGNOSTICS["recent_selected_count"], 1)
        self.assertEqual(research.COLLECTION_DIAGNOSTICS["evergreen_selected_count"], 3)
        self.assertEqual(research.COLLECTION_DIAGNOSTICS["selected_count"], 4)
        self.assertEqual(research.COLLECTION_DIAGNOSTICS["filter_counts"]["excluded_unverified_article"], 4)  # one recent item plus three mocked evergreen sources



    def test_zero_ai_confidence_does_not_reject_complete_evidence(self):
        source = {
            "query_id": "business_automation",
            "title": "Indian MSMEs adopt workflow automation for invoice processing",
            "article_title": "Indian MSMEs adopt workflow automation for invoice processing",
            "article_excerpt": "Indian MSMEs are adopting workflow automation and AI tools to reduce manual invoice processing and improve operations.",
        }
        assessment = {
            "relevance": "relevant", "subject_type": "msme_or_small_business",
            "confidence": 0, "rationale": "Complete evidence.",
            "evidence_quote": "workflow automation and AI tools to reduce manual invoice processing",
        }
        result = research.validate_ai_article_classification(source, assessment)
        self.assertTrue(result["passes"])
        self.assertEqual(result["ai_confidence"], 0)
        self.assertEqual(result["evidence_score"], 100)
        self.assertEqual(set(result["matched_groups"]), {"sme_context", "workflow_process", "automation_mechanism"})

    def test_missing_theme_evidence_group_still_fails_with_valid_quote(self):
        source = {
            "query_id": "small_business_india",
            "title": "Jacinth Finvest discusses India's MSME credit gap",
            "article_title": "Jacinth Finvest discusses India's MSME credit gap",
            "article_excerpt": "India's MSME credit gap requires better access to finance. The company provides technology-enabled lending and trust.",
        }
        assessment = {
            "relevance": "relevant", "subject_type": "msme_or_small_business",
            "confidence": 99, "rationale": "SME context only.",
            "evidence_quote": "India's MSME credit gap requires better access to finance",
        }
        result = research.validate_ai_article_classification(source, assessment)
        self.assertFalse(result["passes"])
        self.assertIn("article_theme_evidence_incomplete", result["failure_reasons"])
        self.assertEqual(result["matched_groups"], ["sme_context"])

    def test_promotional_press_release_is_excluded(self):
        source = {
            "query_id": "local_business_presence",
            "title": "Bangalore Healthcare Marketing Agency Studio Hap",
            "article_title": "Bangalore Healthcare Marketing Agency Studio Hap",
            "resolved_url": "https://businessnewsthisweek.com/story/agency",
            "article_excerpt": "Indian dental clinics use websites and online booking to attract patients. This press release announces the agency's services.",
        }
        result = research.source_quality_assessment(source)
        self.assertTrue(result["excluded"])
        self.assertEqual(result["label"], "promotional_press_release")

    def test_issuewire_brand_announcement_is_excluded(self):
        source = {
            "query_id": "local_business_presence",
            "title": "Onyx Growth Labs Helping Brands to Get Found in Google and AI Search Results",
            "resolved_url": "https://www.issuewire.com/onyx-growth-labs",
            "article_excerpt": "Indian local service businesses use websites and local search. The agency announces its search services.",
        }
        self.assertTrue(research.source_quality_assessment(source)["excluded"])

    def test_india_and_dubai_export_story_is_not_india_only_evidence(self):
        source = {
            "query_id": "business_automation",
            "title": "How Indian IT Companies Can Win AI and Software Projects in Dubai",
            "article_title": "How Indian IT Companies Can Win AI and Software Projects in Dubai",
            "article_excerpt": "Indian IT companies are pursuing software projects in Dubai and the UAE.",
        }
        assessment = {
            "relevance": "relevant", "subject_type": "technology_vendor",
            "confidence": 100, "rationale": "Export market story.",
            "evidence_quote": "Indian IT companies are pursuing software projects in Dubai",
        }
        result = research.validate_ai_article_classification(source, assessment)
        self.assertFalse(result["passes"])
        self.assertEqual(result["geographic_scope"], "mixed")
        self.assertIn("out_of_scope_geography", result["failure_reasons"])


    def test_deterministic_fallback_quote_is_verbatim_and_minimum_length(self):
        source = {
            "article_excerpt": "Indian MSMEs are adopting workflow automation to reduce manual invoice processing. More evidence follows.",
        }
        quote = research.deterministic_evidence_quote(source)
        self.assertEqual(quote, "Indian MSMEs are adopting workflow automation to reduce manual invoice processing.")
        self.assertGreaterEqual(len(quote), 20)
        self.assertIn(quote, source["article_excerpt"])


    def test_us_respondents_are_not_misclassified_as_indian_evidence(self):
        text = "67% of US respondents said AI tools are making entrepreneurship more accessible."
        self.assertEqual(research.geographic_scope_from_text(text), "international")
        mixed = "Indian businesses were discussed, but 67% of US respondents reported AI adoption."
        self.assertEqual(research.geographic_scope_from_text(mixed), "mixed")

    def test_numbered_ai_tool_listicle_is_excluded_from_primary_evidence(self):
        source = {
            "title": "15 Best AI Tools for Small Businesses in 2027",
            "article_title": "15 Best AI Tools for Small Businesses in 2027",
            "resolved_url": "https://smestreet.in/technology/ai-tools",
            "article_excerpt": "Small businesses can explore AI tools for marketing and productivity.",
        }
        result = research.source_quality_assessment(source)
        self.assertTrue(result["excluded"])
        self.assertEqual(result["label"], "numbered_listicle")

    def test_ai_business_ideas_listicle_is_excluded(self):
        source = {
            "title": "AI Business Ideas: 15 Ways to Start in 2027",
            "article_title": "AI Business Ideas: 15 Ways to Start in 2027",
            "resolved_url": "https://example.in/ai-business-ideas",
            "article_excerpt": "Entrepreneurs can start businesses using AI tools.",
        }
        self.assertEqual(research.source_quality_assessment(source)["label"], "numbered_listicle")

    def test_business_automation_requires_concrete_workflow_process(self):
        search = next(s for s in research.SEARCHES if s["id"] == "business_automation")
        generic_ai_ideas = {
            "title": "AI Business Ideas for Entrepreneurs",
            "article_title": "AI Business Ideas for Entrepreneurs",
            "article_excerpt": "Indian entrepreneurs can use AI tools to start new businesses and create products.",
        }
        practical_sme_workflow = {
            "title": "Indian MSMEs automate invoice processing",
            "article_title": "Indian MSMEs automate invoice processing",
            "article_excerpt": "Indian small businesses are adopting workflow automation for invoice processing, bookkeeping and repetitive administrative work.",
        }
        self.assertFalse(research.article_relevance_details(generic_ai_ideas, search)["passes"])
        self.assertTrue(research.article_relevance_details(practical_sme_workflow, search)["passes"])

    def test_us_statistic_cannot_become_india_market_observation(self):
        shopify = {
            "source_id": "S23", "query_id": "small_business_india",
            "verified_article": True, "resolved_url": "https://www.shopify.com/in/blog/ai-business-ideas",
            "title": "AI Business Ideas for Indian Entrepreneurs",
            "article_title": "AI Business Ideas for Indian Entrepreneurs",
            "article_excerpt": "67% of US respondents said AI tools are making entrepreneurship more accessible. Indian merchants can explore AI business ideas.",
        }
        smestreet = {
            "source_id": "S1", "query_id": "small_business_india",
            "verified_article": True, "resolved_url": "https://smestreet.in/technology/ai-tools",
            "title": "15 Best AI Tools for Small Businesses",
            "article_title": "15 Best AI Tools for Small Businesses",
            "article_excerpt": "Indian small businesses can use AI tools for customer support and productivity. The article does not report the 67% survey statistic.",
        }
        claim = "67% of US respondents said AI tools are making entrepreneurship more accessible."
        result = research.validate_market_observation(claim, [shopify, smestreet])
        self.assertFalse(result["passes"])
        self.assertEqual(result["failure_reason"], "observation_claim_not_india_specific")
        self.assertEqual(result["supported_sources"], [])

    def test_shared_topic_words_do_not_corroborate_exact_statistic(self):
        first = {
            "source_id": "S1", "query_id": "business_automation",
            "verified_article": True, "resolved_url": "https://one-publisher.in/article",
            "title": "Indian MSMEs adopt workflow automation",
            "article_excerpt": "Indian MSMEs use workflow automation to reduce manual invoice processing.",
        }
        second = {
            "source_id": "S2", "query_id": "business_automation",
            "verified_article": True, "resolved_url": "https://two-publisher.in/article",
            "title": "AI tools for Indian small businesses",
            "article_excerpt": "Indian small businesses are exploring AI tools for customer support and marketing.",
        }
        claim = "67% of Indian MSMEs use workflow automation for invoice processing."
        result = research.validate_market_observation(claim, [first, second])
        self.assertFalse(result["passes"])
        self.assertEqual(result["failure_reason"], "no_direct_claim_level_support")
        self.assertEqual(result["supported_sources"], [])

    def test_claim_level_observation_needs_two_independent_direct_sources(self):
        claim = "Indian MSMEs use workflow automation for invoice processing."
        one = {
            "source_id": "S1", "query_id": "business_automation",
            "verified_article": True, "resolved_url": "https://one-publisher.in/article",
            "geographic_scope": "india",
            "article_excerpt": "Indian MSMEs use workflow automation for invoice processing and bookkeeping.",
        }
        copy = {
            "source_id": "S2", "query_id": "business_automation",
            "verified_article": True, "resolved_url": "https://news.one-publisher.in/copied",
            "geographic_scope": "india",
            "article_excerpt": "Indian MSMEs use workflow automation for invoice processing and bookkeeping.",
        }
        independent = {
            "source_id": "S3", "query_id": "business_automation",
            "verified_article": True, "resolved_url": "https://two-publisher.in/article",
            "geographic_scope": "india",
            "article_excerpt": "Indian MSMEs use workflow automation for invoice processing and bookkeeping.",
        }
        same_publisher = research.validate_market_observation(claim, [one, copy])
        self.assertTrue(same_publisher["passes"])
        self.assertEqual(same_publisher["evidence_status"], "single_source_only")
        self.assertEqual(same_publisher["independent_domain_count"], 1)
        result = research.validate_market_observation(claim, [one, independent])
        self.assertTrue(result["passes"])
        self.assertEqual({s["source_id"] for s in result["supported_sources"]}, {"S1", "S3"})

    def test_market_observation_sources_cannot_mix_research_themes(self):
        claim = "Indian MSMEs use workflow automation for invoice processing."
        first = {
            "source_id": "S1", "query_id": "business_automation",
            "verified_article": True, "resolved_url": "https://one-publisher.in/article",
            "article_excerpt": "Indian MSMEs use workflow automation for invoice processing.",
        }
        second = {
            "source_id": "S2", "query_id": "small_business_india",
            "verified_article": True, "resolved_url": "https://two-publisher.in/article",
            "article_excerpt": "Indian MSMEs use workflow automation for invoice processing.",
        }
        result = research.validate_market_observation(claim, [first, second])
        self.assertFalse(result["passes"])
        self.assertEqual(result["failure_reason"], "mixed_research_themes")


    def test_one_direct_source_is_preserved_as_single_source_only(self):
        claim = "53.8% of Indian MSMEs have adopted at least one digital tool."
        source = {
            "source_id": "S1", "query_id": "small_business_india",
            "verified_article": True, "resolved_url": "https://indiasmeforum.org/report",
            "title": "India MSME digital adoption survey",
            "article_title": "India MSME digital adoption survey",
            "article_excerpt": "The nationwide survey of Indian MSMEs found that 53.8% of Indian MSMEs have adopted at least one digital tool.",
        }
        result = research.validate_market_observation(claim, [source])
        self.assertTrue(result["passes"])
        self.assertEqual(result["evidence_status"], "single_source_only")
        self.assertEqual(result["independent_domain_count"], 1)
        self.assertEqual([x["source_id"] for x in result["supported_sources"]], ["S1"])

    def test_single_source_without_direct_support_is_rejected(self):
        source = {
            "source_id": "S1", "query_id": "small_business_india",
            "verified_article": True, "resolved_url": "https://one-publisher.in/article",
            "title": "Indian MSME digital adoption",
            "article_title": "Indian MSME digital adoption",
            "article_excerpt": "Indian MSMEs are exploring digital tools for business growth.",
        }
        result = research.validate_market_observation(
            "53.8% of Indian MSMEs have adopted at least one digital tool.", [source]
        )
        self.assertFalse(result["passes"])
        self.assertEqual(result["failure_reason"], "no_direct_claim_level_support")

    def test_generic_ai_mention_does_not_satisfy_automation_mechanism(self):
        search = next(s for s in research.SEARCHES if s["id"] == "business_automation")
        source = {
            "title": "Indian MSMEs explore AI",
            "article_title": "Indian MSMEs explore AI",
            "article_excerpt": "Indian MSMEs are exploring artificial intelligence and generative AI tools to improve business awareness.",
        }
        result = research.article_relevance_details(source, search)
        self.assertNotIn("automation_mechanism", result["matched_groups"])
        self.assertFalse(result["passes"])



    def test_primary_indian_research_publishers_are_classified(self):
        self.assertEqual(research.publisher_tier("https://icrier.org/report.pdf", "ICRIER"), "research")
        self.assertEqual(research.publisher_tier("https://indiasmeforum.org/report.pdf", "India SME Forum"), "research")
        self.assertEqual(research.publisher_tier("https://psa.gov.in/report.pdf", "Office of the Principal Scientific Adviser"), "official")

    def test_discovery_includes_named_indian_primary_research(self):
        queries = " ".join(q for search in research.SEARCHES for q in search.get("queries", []))
        self.assertIn("ICRIER", queries)
        self.assertIn("India SME Forum", queries)
        self.assertIn("AI Playbook", queries)

    def test_evergreen_registry_is_separate_from_recent_news_window(self):
        by_id = {item["source_id"]: item for item in research.EVERGREEN_PRIMARY_SOURCES}
        self.assertEqual(set(by_id), {"E-ICRIER-2025", "E-INDIASME-2025", "E-WEF-2025"})
        self.assertTrue(all(item["published_at"].startswith("2025-") for item in by_id.values()))
        self.assertTrue(all(item["source_scope"] == "foundational_evergreen" for item in by_id.values()))
        self.assertEqual(by_id["E-ICRIER-2025"]["query_id"], "small_business_india")
        self.assertEqual(by_id["E-INDIASME-2025"]["query_id"], "small_business_india")
        self.assertEqual(by_id["E-WEF-2025"]["query_id"], "business_automation")

    def test_pdf_sources_are_article_level_urls(self):
        self.assertTrue(research._is_article_url("https://icrier.org/pdf/report.pdf"))
        self.assertTrue(research._is_article_url("https://indiasmeforum.org/reports/meta-report.pdf"))

    def test_primary_research_is_classified_separately_from_vendor_claims(self):
        primary = {"source_scope":"foundational_evergreen","resolved_url":"https://icrier.org/report.pdf","article_title":"Annual Survey of MSMEs in India","article_excerpt":"Indian MSMEs in the manufacturing sector were surveyed across multiple states."}
        result = research.source_quality_assessment(primary)
        self.assertEqual(result["label"], "primary_research")
        self.assertFalse(result["excluded"])

    def test_wire_distributed_vendor_profile_is_excluded(self):
        vendor = {"title":"Not a Bigger Team, a Better System: How Amit Patel's Oneman Business Is Helping One Person Run a Complete Business","article_title":"Not a Bigger Team, a Better System: How Amit Patel's Oneman Business Is Helping One Person Run a Complete Business","resolved_url":"https://www.indiasnews.net/news/vendor-profile","article_excerpt":"VMPL Ahmedabad: Oneman Business launched its One-Person System. Founder and CEO Amit Patel said its FunnelOS platform helps businesses automate sales and operations."}
        result = research.source_quality_assessment(vendor)
        self.assertTrue(result["excluded"])
        self.assertEqual(result["label"], "promotional_press_release")



    def test_vmpl_marker_after_long_metadata_still_excludes_vendor_profile(self):
        source = {
            "title": "Not a Bigger Team, a Better System: How Amit Patel's Oneman Business Is Helping One Person Run a Complete Business",
            "article_title": "Not a Bigger Team, a Better System: How Amit Patel's Oneman Business Is Helping One Person Run a Complete Business",
            "resolved_url": "https://www.indiasnews.net/news/vendor-profile",
            "article_description": "A long generic page description. " * 60,
            "article_excerpt": "VMPL Ahmedabad: Oneman Business launched its One-Person System. Founder and CEO Amit Patel said its FunnelOS platform helps businesses automate sales and operations.",
        }
        result = research.source_quality_assessment(source)
        self.assertTrue(result["excluded"])
        self.assertEqual(result["label"], "promotional_press_release")

    def test_profitable_small_business_ideas_listicle_is_excluded(self):
        source = {
            "title": "25 Profitable Small Business Ideas in India for 2027",
            "article_title": "25 Profitable Small Business Ideas in India for 2027",
            "resolved_url": "https://example.in/business-ideas",
            "article_excerpt": "A list of business ideas.",
        }
        result = research.source_quality_assessment(source)
        self.assertTrue(result["excluded"])
        self.assertEqual(result["label"], "numbered_listicle")

    def test_quality_gate_is_deterministic_for_vendor_story_with_ai_assessment(self):
        source = {
            "title": "Not a Bigger Team, a Better System: How Amit Patel's Oneman Business Is Helping One Person Run a Complete Business",
            "article_title": "Not a Bigger Team, a Better System: How Amit Patel's Oneman Business Is Helping One Person Run a Complete Business",
            "resolved_url": "https://www.indiasnews.net/news/vendor-profile",
            "article_excerpt": "Indian MSMEs use workflow automation. VMPL Ahmedabad: Oneman Business launched its One-Person System. Founder and CEO Amit Patel said its FunnelOS platform helps businesses automate sales and operations.",
        }
        assessment = {
            "relevance": "relevant", "subject_type": "msme_or_small_business",
            "confidence": 100, "rationale": "Model incorrectly accepts the vendor article.",
            "evidence_quote": "Indian MSMEs use workflow automation",
        }
        result = research.validate_ai_article_classification(source, assessment)
        self.assertFalse(result["passes"])
        self.assertIn("promotional_or_low_quality_source", result["failure_reasons"])

    def test_evergreen_registry_uses_document_dates_and_government_hosted_wef_pdf(self):
        by_id = {item["source_id"]: item for item in research.EVERGREEN_PRIMARY_SOURCES}
        self.assertTrue(by_id["E-INDIASME-2025"]["published_at"].startswith("2025-12-"))
        self.assertTrue(by_id["E-WEF-2025"]["url"].startswith("https://www.psa.gov.in/"))
        self.assertTrue(by_id["E-WEF-2025"]["url"].endswith(".pdf"))

    def test_methodology_extraction_preserves_india_sme_forum_sampling_limit(self):
        source = {
            "source_id": "E-INDIASME-2025", "publisher": "India SME Forum",
            "article_title": "META Report Card 2025",
            "article_excerpt": "The survey covered 7,835 MSMEs. The survey used convenience-based voluntary participation through the India SME Forum network.",
        }
        result = research.extract_methodology(source)
        self.assertEqual(result["sample_size"], 7835)
        self.assertIn("Convenience-based", result["sampling_method"])
        self.assertTrue(any("not a statistically representative" in x for x in result["limitations"]))

    def test_methodology_extraction_records_icrier_population_scope(self):
        source = {
            "source_id": "E-ICRIER-2025", "publisher": "ICRIER",
            "article_title": "Annual Survey",
            "article_excerpt": "The survey of 2,365 Udyam-registered manufacturing-sector MSMEs covered 12 states and 20+ clusters.",
        }
        result = research.extract_methodology(source)
        self.assertEqual(result["sample_size"], 2365)
        self.assertEqual(result["population"], "Udyam-registered manufacturing-sector MSMEs")
        self.assertEqual(result["geography"], "12 Indian states; 20+ clusters")

    def test_wef_methodology_is_qualitative_not_a_statistical_survey(self):
        source = {
            "source_id": "E-WEF-2025", "publisher": "World Economic Forum",
            "article_title": "Transforming Small Businesses",
            "article_excerpt": "The methodology included ethnographic studies of SMEs in Bengaluru, Chennai, Coimbatore, Goa and Mumbai and consultations with more than 30 industry experts.",
        }
        result = research.extract_methodology(source)
        self.assertIn("Qualitative", result["sampling_method"])
        self.assertIn("not a statistically representative", result["limitations"][0])

    def test_parse_ai_json_handles_fenced_and_surrounded_json(self):
        payload = 'Here is the result:\\n```json\\n{"market_observations": [], "opportunities": []}\\n```'
        self.assertEqual(research.parse_ai_json(payload), {"market_observations": [], "opportunities": []})

    def test_parse_ai_json_rejects_truncated_json(self):
        with self.assertRaises((ValueError, json.JSONDecodeError)):
            research.parse_ai_json('{"market_observations": [], "opportunities": [')


class ResearchAgentV311Tests(unittest.TestCase):
    def test_icrier_methodology_extracts_purposive_sampling_and_geography(self):
        source = {
            "publisher": "ICRIER",
            "article_excerpt": "A survey of 2,365 Udyam-registered manufacturing-sector MSMEs was conducted in 2024. A purposive sampling technique was used to compare integrated and non-integrated businesses. The survey covered 12 states and 20+ clusters.",
        }
        result = research.extract_methodology(source)
        self.assertEqual(result["sample_size"], 2365)
        self.assertIn("Purposive sampling", result["sampling_method"])
        self.assertEqual(result["geography"], "12 Indian states; 20+ clusters")
        self.assertTrue(any("not a probability sample" in item for item in result["limitations"]))

    def test_pdf_methodology_extractor_reads_pages_beyond_the_cover(self):
        page1, page2, page3 = Mock(), Mock(), Mock()
        page1.extract_text.return_value = "Cover and executive summary."
        page2.extract_text.return_value = "Methodology and Survey Framework"
        page3.extract_text.return_value = "The study used voluntary participation and convenience sampling."
        reader = Mock()
        reader.pages = [page1, page2, page3]
        extracted = research.extract_pdf_methodology_text(reader)
        self.assertIn("Methodology and Survey Framework", extracted)
        self.assertIn("voluntary participation", extracted)

    def test_wef_foundational_report_uses_evergreen_theme_gate_and_verbatim_quote(self):
        source = {
            "source_scope": "foundational_evergreen",
            "query_id": "business_automation",
            "title": "Transforming Small Businesses: An AI Playbook for India's SMEs",
            "article_title": "Transforming Small Businesses: An AI Playbook for India's SMEs",
            "article_excerpt": "This AI playbook explains how SMEs in India can apply artificial intelligence to improve business operations and productivity.",
        }
        details = research.evergreen_relevance_details(source)
        quote = research.evergreen_evidence_quote(source)
        self.assertTrue(details["passes"])
        self.assertEqual(details["article_subject_type"], "msme_or_small_business")
        self.assertEqual(quote, source["article_excerpt"])
        self.assertIn(quote, source["article_excerpt"])

    def test_wef_document_date_matches_august_2025_cover(self):
        by_id = {item["source_id"]: item for item in research.EVERGREEN_PRIMARY_SOURCES}
        self.assertEqual(by_id["E-WEF-2025"]["published_at"], "2025-08-01T00:00:00+00:00")

    @patch.object(research.time, "sleep")
    @patch.object(research.requests, "get")
    def test_rss_request_retries_http_429(self, mock_get, _mock_sleep):
        throttled = Mock()
        throttled.status_code = 429
        throttled.headers = {"Retry-After": "1"}
        success = Mock()
        success.status_code = 200
        success.raise_for_status.return_value = None
        mock_get.side_effect = [throttled, success]
        self.assertIs(research.request_rss_with_retry("https://example.com/feed"), success)
        self.assertEqual(mock_get.call_count, 2)

    def test_bing_rss_is_used_after_google_rss_rate_limit(self):
        empty = Mock()
        empty.content = b"<rss><channel></channel></rss>"
        empty.raise_for_status.return_value = None
        search = {
            "id": "small_business_india", "theme": "Small-business digital adoption",
            "queries": ["India MSME digital adoption"],
            "include": ["msme"], "exclude": [],
            "relevance_groups": {"sme_context": ["msme"]},
        }
        with patch.object(research, "SEARCHES", [search]), \
             patch.object(research, "EVERGREEN_PRIMARY_SOURCES", []), \
             patch.object(research, "request_rss_with_retry", side_effect=[research.requests.RequestException("429"), empty]):
            research.collect_sources()
        diagnostic = research.COLLECTION_DIAGNOSTICS["query_diagnostics"][0]
        self.assertEqual(diagnostic["feed_provider"], "bing_news_rss_fallback")
        self.assertTrue(diagnostic["fallback_used"])

    def test_broad_generic_topic_fails_opportunity_specificity_gate(self):
        self.assertLess(len(research.topic_terms("Digitalisation for Indian MSMEs")), 3)
        self.assertGreaterEqual(len(research.topic_terms("Reducing missed appointments with automated clinic reminders")), 3)


    def test_wef_methodology_detection_uses_actual_retained_source_id(self):
        source = {
            "source_id": "S34", "publisher": "World Economic Forum",
            "article_title": "Transforming Small Businesses: An AI Playbook for India's SMEs",
            "article_excerpt": "The methodology included ethnographic studies of SMEs in Bengaluru, Chennai, Coimbatore, Goa and Mumbai and consultations with industry experts.",
        }
        result = research.extract_methodology(source)
        self.assertIn("Qualitative", result["sampling_method"])
        self.assertIn("Bengaluru", result["geography"])

    def test_full_collection_records_vendor_and_listicle_quality_rejections(self):
        from datetime import datetime, timezone
        from email.utils import format_datetime

        vendor_link = "https://news.google.com/rss/articles/CBMiVendorToken"
        listicle_link = "https://news.google.com/rss/articles/CBMiListicleToken"
        published = format_datetime(datetime.now(timezone.utc))
        vendor_title = "How a new AI platform is helping Indian MSMEs automate operations"
        listicle_title = "25 Profitable Small Business Ideas in India for 2027"
        items = (
            f"<item><title>{vendor_title}</title><link>{vendor_link}</link>"
            f"<description>Indian MSMEs and digital adoption</description><pubDate>{published}</pubDate>"
            "<source url='https://publisher.example/vendor'>Publisher</source></item>"
            f"<item><title>{listicle_title}</title><link>{listicle_link}</link>"
            f"<description>Indian MSMEs and digital tools</description><pubDate>{published}</pubDate>"
            "<source url='https://publisher.example/listicle'>Publisher</source></item>"
        )
        feed = Mock()
        feed.content = f"<rss><channel>{items}</channel></rss>".encode()
        feed.raise_for_status.return_value = None
        search = {
            "id": "small_business_india", "theme": "Small-business digital adoption",
            "queries": ["India MSME digital adoption"],
            "include": ["msme", "digital"], "exclude": [],
            "relevance_groups": {"sme_context": ["msme"], "digital_growth": ["digital"]},
        }

        def fake_enrich(source):
            result = dict(source)
            result.update({
                "verified_article": True,
                "resolved_url": source.get("resolved_article_url") or source["url"],
                "article_title": source["title"],
                "article_excerpt": (
                    "VMPL Ahmedabad: Founder and CEO said its platform helps Indian MSMEs automate sales and operations."
                    if "vendor" in source["url"].lower() else
                    "Indian MSMEs are adopting digital tools and online services. This list describes many possible ideas."
                ),
                "article_access": "verified_article_text",
                "verification_status": "verified_title_body_and_article_url",
                "geographic_scope": "india",
            })
            return result

        with patch.object(research, "SEARCHES", [search]), \
             patch.object(research, "EVERGREEN_PRIMARY_SOURCES", []), \
             patch.object(research, "request_rss_with_retry", return_value=feed), \
             patch.object(research, "resolve_google_news_urls", return_value={
                 vendor_link: "https://publisher.example/vendor",
                 listicle_link: "https://publisher.example/listicle",
             }), \
             patch.object(research, "enrich_article", side_effect=fake_enrich), \
             patch.object(research, "classify_sources_with_ai", return_value=({}, "test_fallback")):
            research.collect_sources()

        diagnostics = research.COLLECTION_DIAGNOSTICS
        self.assertEqual(diagnostics["filter_counts"].get("excluded_source_quality"), 2)
        rejected_titles = {item["title"] for item in diagnostics["rejected_sources"]}
        self.assertIn(vendor_title, rejected_titles)
        self.assertIn(listicle_title, rejected_titles)

if __name__ == "__main__":
    unittest.main()
