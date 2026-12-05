"""Evidence-filtered weekly content research for Eryxion.

Collects recent public RSS discovery results, filters them for topical relevance,
optionally retrieves public article metadata/text, and asks Workers AI for
source-linked ideas. Theme evidence and quote checks determine acceptance;
model confidence is diagnostic only. Report-only; never touches publishing or creative files.
"""
import json
import os
import re
import html
import time
import xml.etree.ElementTree as ET
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from io import BytesIO
from urllib.parse import quote, urlparse
import requests
from pypdf import PdfReader
import tldextract
import trafilatura

MODEL = "@cf/meta/llama-3.1-8b-instruct"
OUTPUT_JSON = "reports/content_research.json"
OUTPUT_MD = "reports/content_research.md"
MAX_AGE_DAYS = 45
MAX_SOURCES = 64
MAX_CANDIDATES_PER_THEME = 12
MAX_EVERGREEN_SOURCES = 12
MIN_RELEVANCE = 32
MIN_ARTICLE_RELEVANCE = 60
TLD_EXTRACT = tldextract.TLDExtract(suffix_list_urls=())
COLLECTION_DIAGNOSTICS = {"candidate_count": 0, "filter_counts": {}, "rejected_sources": [], "feed_errors": []}
MIN_OBSERVATION_DOMAINS = 2
MIN_SINGLE_SOURCE_TIER = {"official", "research", "established_media"}

SEARCHES = [
    {
        "id": "small_business_india",
        "theme": "Small-business digital adoption and customer acquisition",
        "queries": [
            '"India MSME" ("digital adoption" OR "online presence" OR "customer acquisition")',
            'India ("small business" OR MSME) (website OR "digital tools" OR "online sales")',
            '"Indian entrepreneurs" small business customer acquisition digital marketing',
            '"ICRIER" "Annual Survey" MSME digitalisation India 2025',
            '"India SME Forum" "META Report Card" 2025 digitalisation',
        ],
        "include": ["small business", "small businesses", "msme", "sme", "small enterprise", "entrepreneur", "digital adoption", "digital transformation", "customer acquisition", "online presence", "market access"],
        "exclude": ["credit card", "banking", "loan", "furniture market", "real estate market", "stock market", "crypto", "black friday", "consumer electronics"],
        "relevance_groups": {
            "sme_context": ["msme", "micro small medium", "small business", "small businesses", "sme", "small enterprise", "small enterprises", "microenterprise", "entrepreneur"],
            "digital_growth": ["digital adoption", "digital transformation", "online presence", "digital marketing", "e-commerce", "market access", "customer acquisition", "digital tools", "website", "online sales"],
        },
    },
    {
        "id": "local_business_presence",
        "theme": "Web presence and customer acquisition for local service businesses",
        "queries": [
            '"dental clinics" India (website OR "online booking" OR "Google Business Profile")',
            'India (dentists OR salons OR clinics) ("local search" OR website OR "online booking")',
            '"local service businesses" India (website OR leads OR enquiries)',
        ],
        "include": ["local business", "small business", "service business", "website", "web presence", "online presence", "google business profile", "local search", "customer trust", "digital presence", "india", "indian"],
        "exclude": ["e-commerce brand launch", "fashion collection", "furniture market", "real estate market", "consumer electronics", "black friday"],
        "relevance_groups": {
            "service_business": ["clinic", "clinics", "dental", "dentist", "salon", "salons", "coaching centre", "coaching center", "repair service", "plumber", "electrician", "law firm", "accountant", "restaurant", "restaurants", "home services", "local service", "service provider", "healthcare provider", "medical practice", "physiotherapy"],
            "online_presence": ["website", "web presence", "online presence", "google business profile", "local search", "search visibility", "online booking", "website design", "digital presence", "customer enquiries", "customer inquiries", "lead generation", "maps listing"],
        },
    },
    {
        "id": "business_automation",
        "theme": "Practical AI and workflow automation for Indian SMEs",
        "queries": [
            'India MSME ("workflow automation" OR automation) (AI OR operations OR productivity)',
            'India "small business" (automate OR automation) (invoices OR support OR inventory)',
            'Indian SMEs "business process automation" case study',
            '"Transforming Small Businesses" "AI Playbook" India MSME',
        ],
        "include": ["workflow", "automation", "small business", "small businesses", "sme", "msme", "business process", "operations", "artificial intelligence", "generative ai", "agentic ai", "productivity"],
        "exclude": ["enterprise cybersecurity", "military", "weapons", "consumer gadget", "stock market", "crypto", "job opening"],
        "relevance_groups": {
            "sme_context": ["msme", "micro small medium", "small business", "small businesses", "sme", "small enterprise", "small enterprises", "microenterprise", "entrepreneur"],
            "workflow_process": ["workflow", "business process", "invoice processing", "appointment scheduling", "inventory management", "customer support", "order processing", "bookkeeping", "payroll", "data entry", "manual process", "repetitive task", "operations workflow"],
            "automation_mechanism": ["workflow automation", "business process automation", "automate", "automation", "automated", "automatically processes", "automated processing", "automation software", "ai-powered automation"],
        },
    },
    {
        "id": "digital_advertising",
        "theme": "Paid social advertising and lead generation for Indian small businesses",
        "queries": [
            'India "Meta ads" small business leads case study',
            'India ("Facebook ads" OR "Instagram ads") (SME OR "small business") leads',
            'India small business "paid social" advertising customers',
        ],
        "include": ["small business", "small businesses", "local business", "meta ads", "facebook ads", "instagram ads", "paid social", "lead generation", "digital advertising", "campaign measurement", "conversion tracking", "advertising"],
        "exclude": ["black friday", "retail sales", "election campaign", "political advertising", "stock market", "crypto"],
        "relevance_groups": {
            "paid_media": ["meta ads", "facebook ads", "instagram ads", "paid social", "paid advertising", "social media ads", "digital advertising", "advertising campaign"],
            "lead_performance": ["lead generation", "leads", "customer acquisition", "conversion tracking", "cost per lead", "campaign performance", "return on ad spend", "roas", "customer enquiries", "customer inquiries"],
        },
    },
]

# These are transparent heuristics, not a definitive ranking of publishers.
PUBLISHER_TIERS = {
    "official": ["gov.in", "gov.uk", "europa.eu", "msme.gov.in", "meity.gov.in", "psa.gov.in", "pib.gov.in", "mospi.gov.in"],
    "research": [".edu", ".ac.in", "arxiv.org", "nber.org", "oecd.org", "worldbank.org", "imf.org", "icrier.org", "ris.org.in", "indiasmeforum.org", "weforum.org"],
    "established_media": ["reuters.com", "apnews.com", "bbc.com", "bbc.co.uk", "thehindu.com", "indianexpress.com", "economictimes.indiatimes.com", "livemint.com", "business-standard.com", "yourstory.com", "inc42.com", "techcrunch.com"],
    "industry_primary": ["about.fb.com", "facebook.com/business", "business.instagram.com", "google.com", "thinkwithgoogle.com", "salesforce.com", "microsoft.com", "aws.amazon.com", "openai.com"],
}

# Foundational research is separate from the rolling recent-news window.
EVERGREEN_PRIMARY_SOURCES = [
    {"source_id":"E-ICRIER-2025","title":"Annual Survey of Micro, Small and Medium Enterprises in India: The Role of Digitalisation in Enterprise Development","publisher":"Indian Council for Research on International Economic Relations (ICRIER)","url":"https://icrier.org/pdf/ES_Annual-Survey-MSMEs_India_2025.pdf","published_at":"2025-03","query_id":"small_business_india","source_scope":"foundational_evergreen"},
    {"source_id":"E-INDIASME-2025","title":"State of Digitalisation in Indian MSMEs — META Report Card 2025","publisher":"India SME Forum","url":"https://indiasmeforum.org/digishaastra/assets/docs/Final-META-Report-Card-2025.pdf","published_at":"2025-12","query_id":"small_business_india","source_scope":"foundational_evergreen"},
    {"source_id":"E-WEF-2025","title":"Transforming Small Businesses: An AI Playbook for India’s SMEs","publisher":"World Economic Forum","url":"https://www.psa.gov.in/CMS/web/sites/default/files/publication/WEF_Transforming_Small_Businesses_2025.pdf","published_at":"2025-08","query_id":"business_automation","source_scope":"foundational_evergreen"},
]

class ArticleText(HTMLParser):
    """Small dependency-free extractor; does not execute scripts or load assets."""
    def __init__(self):
        super().__init__()
        self.in_title = False
        self.in_paragraph = False
        self.title_parts = []
        self.paragraphs = []
        self.meta_description = ""
        self._paragraph = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "title":
            self.in_title = True
        if tag == "meta" and attrs.get("name", "").lower() in ("description", "og:description"):
            self.meta_description = attrs.get("content", "")[:1200]
        if tag == "meta" and attrs.get("property", "").lower() == "og:description" and not self.meta_description:
            self.meta_description = attrs.get("content", "")[:1200]
        if tag == "p":
            self.in_paragraph = True
            self._paragraph = []

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        if tag == "p" and self.in_paragraph:
            value = clean_text(" ".join(self._paragraph))
            if len(value) > 45 and not is_boilerplate(value):
                self.paragraphs.append(value[:900])
            self.in_paragraph = False
            self._paragraph = []

    def handle_data(self, data):
        if self.in_title:
            self.title_parts.append(data)
        if self.in_paragraph:
            self._paragraph.append(data)

def is_boilerplate(value):
    """Reject common consent, JavaScript, navigation and generic page-status text."""
    text = clean_text(value).lower()
    patterns = (
        r"website works best with javascript enabled",
        r"please enable javascript and reload",
        r"enable javascript to continue",
        r"you need to enable javascript",
        r"we use cookies to improve",
        r"this site uses cookies",
        r"accept all cookies",
        r"cookie settings",
        r"skip to content",
        r"subscribe to our newsletter",
        r"sign up for our newsletter",
        r"all rights reserved",
        r"access denied",
        r"enable cookies",
    )
    return any(re.search(pattern, text) for pattern in patterns)

def clean_text(value):
    value = html.unescape(re.sub(r"<[^>]+>", " ", value or ""))
    return re.sub(r"\s+", " ", value).strip()

def publisher_tier(url, publisher):
    host = (urlparse(url).hostname or "").lower().removeprefix("www.")
    haystack = host + " " + (publisher or "").lower()
    for tier, domains in PUBLISHER_TIERS.items():
        if any((host == d or host.endswith(d if d.startswith(".") else "." + d) or d in haystack) for d in domains):
            return tier
    return "unassessed"

def relevance_score(title, snippet, search):
    text = (title + " " + snippet).lower()
    exclusions = [term for term in search["exclude"] if term in text]
    if exclusions:
        return max(0, 18 - 8 * len(exclusions)), exclusions
    hits = [term for term in search["include"] if term in text]
    # Phrase hits count once; score is capped to avoid keyword stuffing.
    score = min(100, len(hits) * 17 + (18 if search["id"].replace("_", " ") in text else 0))
    return score, []


def canonical_domain(url):
    """Return the registrable publisher domain using the bundled Public Suffix List."""
    host = (urlparse(url or "").hostname or "").lower().rstrip(".")
    if not host:
        return ""
    extracted = TLD_EXTRACT(host)
    return extracted.top_domain_under_public_suffix or host

AGGREGATOR_DOMAINS = {
    "dailyhunt.in", "flipboard.com", "smartnews.com", "news.google.com",
    "newsbreak.com", "feedly.com",
}


def is_aggregator_source(source):
    """Flag known aggregators and republishing surfaces; do not treat them as primary evidence."""
    host = canonical_domain(source.get("resolved_url") or source.get("url") or source.get("publisher_url"))
    publisher = (source.get("publisher") or "").lower()
    title = (source.get("title") or "").lower()
    return host in AGGREGATOR_DOMAINS or (
        "dailyhunt" in publisher or "epaper" in title or "syndicated" in title
    )


def topic_terms(value):
    stop = {
        "with", "from", "that", "this", "their", "your", "about", "into", "more",
        "than", "when", "what", "how", "business", "small", "local", "owners",
        "customers", "content", "india", "indian", "using", "helps", "helping",
        "across", "through", "based", "while", "could", "would", "should",
    }
    return set(re.findall(r"[a-z]{4,}", (value or "").lower())) - stop


def geographic_scope_from_text(value):
    """Classify explicit geographic references in a claim or evidence sentence."""
    evidence = clean_text(value).lower()
    india_patterns = (
        r"\bindia\b", r"\bindian\b", r"\bbharat\b",
        r"\binr\b", r"\bindian rupees?\b", r"\brupees?\b",
    )
    international_patterns = (
        r"\bsingapore\b", r"\bmalaysia\b",
        r"\bunited states(?: of america)?\b", r"\busa\b",
        r"\bu\.?s\.?a?\.(?=\s|$|[,;:])",
        r"\bus\s+(?:respondents|consumers|businesses|companies|adults|workers|entrepreneurs|firms|households|survey|market)\b",
        r"\b(?:respondents|consumers|businesses|companies|adults|workers|entrepreneurs|firms|households)\s+in\s+the\s+us\b",
        r"\b(?:survey|poll|study)\s+(?:of\s+)?(?:us|u\.s\.|american)\s+(?:respondents|consumers|adults|businesses|companies)\b",
        r"\bamerican\s+(?:respondents|consumers|businesses|companies|adults|workers|entrepreneurs)\b",
        r"\bunited kingdom\b", r"\buk\b", r"\baustralia\b", r"\bcanada\b",
        r"\beurope\b", r"\bgermany\b", r"\bfrance\b", r"\bjapan\b",
        r"\bsouth korea\b", r"\bdubai\b", r"\buae\b",
        r"\bunited arab emirates\b", r"\bsaudi arabia\b", r"\bqatar\b",
    )
    has_india = any(re.search(pattern, evidence) for pattern in india_patterns)
    has_other = any(re.search(pattern, evidence) for pattern in international_patterns)
    return "mixed" if has_india and has_other else ("india" if has_india else ("international" if has_other else "unclear"))


def geographic_scope_from_article(source):
    """Classify geography from article text only; publisher TLD is not evidence."""
    evidence = " ".join(
        source.get(k, "") for k in
        ("title", "article_title", "article_description", "article_excerpt")
    )
    return geographic_scope_from_text(evidence)


def claim_supports_source(claim, source):
    """Require one article sentence to directly support the claim, including exact figures."""
    if not source.get("verified_article") or not source.get("resolved_url") or is_aggregator_source(source):
        return False
    article_scope = geographic_scope_from_article(source)
    claim_scope = geographic_scope_from_text(claim)
    if article_scope != "india" or claim_scope in ("international", "mixed"):
        return False
    excerpt = clean_text(source.get("article_excerpt", ""))
    if not excerpt:
        return False
    claim_numbers = re.findall(r"(?<![A-Za-z])\d+(?:,\d{3})*(?:\.\d+)?\s*%?", claim)
    claim_terms = topic_terms(claim)
    if not claim_terms:
        return False
    sentences = re.split(r"(?<=[.!?])\s+", excerpt)
    for sentence in sentences:
        sentence = clean_text(sentence)
        if not sentence:
            continue
        if geographic_scope_from_text(sentence) in ("international", "mixed"):
            continue
        sentence_numbers = re.findall(r"(?<![A-Za-z])\d+(?:,\d{3})*(?:\.\d+)?\s*%?", sentence)
        if claim_numbers and not all(
            re.sub(r"\s+", "", number) in {
                re.sub(r"\s+", "", value) for value in sentence_numbers
            }
            for number in claim_numbers
        ):
            continue
        overlap = claim_terms & topic_terms(sentence)
        if len(overlap) >= min(2, len(claim_terms)):
            return True
    return False


def validate_market_observation(observation, candidate_sources):
    """Validate every cited source against the actual observation, not broad topic similarity."""
    claim_scope = geographic_scope_from_text(observation)
    candidates = [
        source for source in candidate_sources
        if source.get("verified_article") and source.get("resolved_url") and not is_aggregator_source(source)
    ]
    if claim_scope in ("international", "mixed"):
        return {"passes": False, "supported_sources": [], "failure_reason": "observation_claim_not_india_specific", "claim_geographic_scope": claim_scope}
    themes = {source.get("query_id") for source in candidates if source.get("query_id")}
    if len(themes) > 1:
        return {"passes": False, "supported_sources": [], "failure_reason": "mixed_research_themes", "claim_geographic_scope": claim_scope}
    supported = [source for source in candidates if claim_supports_source(observation, source)]
    domains = {canonical_domain(source.get("resolved_url")) for source in supported}
    if not supported:
        reason = "no_direct_claim_level_support"
        evidence_status = "unsupported"
    elif len(domains) == 1:
        reason = ""
        evidence_status = "single_source_only"
    else:
        reason = ""
        evidence_status = "independently_corroborated"
    return {"passes": not reason, "supported_sources": supported, "failure_reason": reason, "claim_geographic_scope": claim_scope, "evidence_status": evidence_status, "independent_domain_count": len(domains)}


def classify_business_type(source):
    """Classify the article's primary subject, prioritising its headline and opening context.

    Incidental references to products, artisans or commerce must not override an
    article whose actual subject is MSME adoption or a local service provider.
    """
    title = clean_text(source.get("article_title") or source.get("title", "")).lower()
    body = clean_text(source.get("article_excerpt", "")).lower()
    opening = body[:1800]
    title_product = any(term in title for term in (
        "e-commerce", "ecommerce", "social commerce", "livestream shopping",
        "product brand", "homegrown brand", "retail brand", "consumer brand",
        "fashion brand", "online marketplace",
    ))
    product_context = any(term in (title + " " + opening) for term in (
        "e-commerce platform", "ecommerce platform", "social-commerce platform",
        "social commerce platform", "product brands", "homegrown brands",
        "retail brands", "consumer brands", "livestream shopping",
        "online marketplace", "fashion brands",
    ))
    service_terms = (
        "clinic", "clinics", "dental", "dentist", "salon", "salons",
        "coaching centre", "coaching center", "repair service", "plumber",
        "electrician", "law firm", "accountant", "restaurant", "home services",
        "local service", "service provider", "medical practice", "physiotherapy",
    )
    technology_terms = (
        "software vendor", "technology vendor", "saas platform",
        "technology provider", "ai platform", "software company",
    )
    msme_terms = (
        "msme", "small business", "small businesses", "sme",
        "small enterprise", "small enterprises", "micro enterprise",
        "micro-enterprise",
    )
    policy_terms = (
        "ministry", "government scheme", "government programme",
        "government program", "public initiative", "government policy",
    )
    # Headline subject wins over incidental terminology in the body.
    if title_product or (product_context and not any(term in title for term in msme_terms + service_terms)):
        return "product_brand_or_ecommerce"
    if any(term in title for term in service_terms) or any(term in opening for term in service_terms):
        return "local_service_business"
    if any(term in title for term in technology_terms):
        return "technology_vendor"
    if any(term in title for term in policy_terms):
        return "public_programme_or_policy"
    if any(term in title for term in msme_terms) or any(term in opening[:900] for term in msme_terms):
        return "msme_or_small_business"
    if any(term in opening for term in technology_terms):
        return "technology_vendor"
    if any(term in opening for term in policy_terms):
        return "public_programme_or_policy"
    return "unclear"


def article_relevance_details(source, search):
    """Require evidence for distinct concepts; generic keyword volume cannot pass."""
    title = source.get("article_title") or source.get("title", "")
    body = source.get("article_excerpt") or source.get("article_description") or ""
    text = (title + " " + body).lower()
    groups = search.get("relevance_groups", {})
    matched = [name for name, phrases in groups.items() if any(phrase in text for phrase in phrases)]
    score = round(100 * len(matched) / max(1, len(groups)))
    article_type = classify_business_type(source)
    if search.get("id") == "local_business_presence" and article_type != "local_service_business":
        score = min(score, 40)
    return {
        "score": score,
        "matched_groups": matched,
        "required_groups": list(groups.keys()),
        "article_subject_type": article_type,
        "passes": bool(groups) and len(matched) == len(groups) and score >= MIN_ARTICLE_RELEVANCE,
    }


def article_relevance_score(source, search):
    """Compatibility wrapper returning the evidence-group score, not keyword frequency."""
    return article_relevance_details(source, search)["score"]


def article_title_similarity(first, second):
    a = topic_terms(first.get("article_title") or first.get("title", ""))
    b = topic_terms(second.get("article_title") or second.get("title", ""))
    return len(a & b) / max(1, len(a | b))


def sources_share_topic(first, second, minimum_shared=2):
    """Require a meaningful subject overlap; generic small-business terms do not count."""
    a = topic_terms(" ".join((first.get("title", ""), first.get("article_excerpt", ""))))
    b = topic_terms(" ".join((second.get("title", ""), second.get("article_excerpt", ""))))
    shared = a & b
    union = a | b
    return len(shared) >= minimum_shared and len(shared) / max(1, min(len(a), len(b))) >= 0.12


def has_independent_evidence(source_list, minimum_domains=2):
    domains = {
        canonical_domain(s.get("resolved_url") or s.get("url"))
        for s in source_list
        if s.get("verified_article") and s.get("resolved_url") and not is_aggregator_source(s)
    }
    return len(domains) >= minimum_domains


def _title_tokens(value):
    value = re.sub(r"\s+[|–—-]\\s+[^|–—-]{2,60}$", "", clean_text(value).lower())
    stop = {"the", "and", "for", "with", "from", "that", "this", "how", "why", "what", "when", "your", "into", "are", "its"}
    return {x for x in re.findall(r"[a-z0-9]{3,}", value) if x not in stop}


def _is_article_url(url):
    parsed = urlparse(url or "")
    host = (parsed.hostname or "").lower().removeprefix("www.")
    if not parsed.scheme.startswith("http") or not host or host == "news.google.com":
        return False
    path = parsed.path.strip("/")
    if not path:
        return False
    parts = [part for part in path.split("/") if part]
    section_only = {
        "news", "business", "technology", "tech", "markets", "world", "india",
        "latest", "category", "categories", "tag", "tags", "topics", "search",
        "blog", "insights", "media", "press", "about", "contact",
    }
    # A one-segment slug can be a valid article. Let title/body verification
    # decide, but reject common section and utility landing paths up front.
    if len(parts) == 1 and parts[0].lower() in section_only:
        return False
    if parsed.path.lower().endswith('.pdf'):
        return True
    return True


def _article_title_matches(rss_title, page_title):
    expected, actual = _title_tokens(rss_title), _title_tokens(page_title)
    if len(expected) < 3 or len(actual) < 3:
        return False, 0.0
    overlap = len(expected & actual)
    score = overlap / max(1, len(expected))
    return score >= 0.55 or (overlap >= 4 and overlap / max(1, len(expected | actual)) >= 0.38), score


# Google News changed RSS article IDs to opaque tokens in 2024. A normal
# requests redirect does not reveal the publisher URL; Google now requires a
# per-article signature GET followed by its batchexecute RPC.
_GOOGLE_NEWS_BATCH_URL = "https://news.google.com/_/DotsSplashUi/data/batchexecute"
_GOOGLE_NEWS_RPC_ID = "Fbv4je"
_GOOGLE_NEWS_SOCS_DEFAULT = (
    "CAISNQgQEitib3FfaWRlbnRpdHlmcm9udGVuZHVpc2VydmVyXzIwMjQwNjE4LjA2X3AwGgJlbiADGgYIgOCvswY"
)

def _google_news_article_id(url):
    parsed = urlparse(url or "")
    if parsed.hostname != "news.google.com":
        return None
    match = re.search(r"/(?:rss/)?articles/([^/]+)", parsed.path)
    return match.group(1) if match else None

def _google_news_signature(url):
    headers = {
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
        "Accept-Language": "en-US,en;q=0.9",
    }
    consent = os.environ.get("GOOGLE_NEWS_SOCS_COOKIE", _GOOGLE_NEWS_SOCS_DEFAULT)
    try:
        response = requests.get(
            url, timeout=20, allow_redirects=True, headers=headers,
            cookies={"SOCS": consent} if consent else None,
        )
        response.raise_for_status()
        signature = re.search(r'data-n-a-sg="([^"]+)"', response.text)
        timestamp = re.search(r'data-n-a-ts="([^"]+)"', response.text)
        if signature and timestamp:
            return timestamp.group(1), signature.group(1)
    except requests.RequestException as exc:
        print(f"RESEARCH WARNING: Google News signature request failed: {str(exc)[:160]}")
    return None

def resolve_google_news_urls(urls):
    """Resolve opaque Google News RSS links to publisher URLs in one batched RPC."""
    urls = list(dict.fromkeys(u for u in urls if u))
    results = {u: None for u in urls}
    work = [(u, _google_news_article_id(u)) for u in urls]
    work = [(u, article_id) for u, article_id in work if article_id]
    if not work:
        return results

    with ThreadPoolExecutor(max_workers=min(4, len(work))) as pool:
        signatures = list(pool.map(lambda item: _google_news_signature(item[0]), work))

    entries = []
    sequence_to_url = {}
    for index, ((original_url, article_id), signature_data) in enumerate(zip(work, signatures)):
        if not signature_data:
            continue
        timestamp, signature = signature_data
        sequence = f"g{index}"
        sequence_to_url[sequence] = original_url
        inner = [
            "garturlreq",
            [
                ["X", "X", ["X", "X"], None, None, 1, 1, "IN:en", None, 1,
                 None, None, None, None, None, 0, 1],
                "X", "X", 1, [1, 1, 1], 1, 1, None, 0, 0, None, 0,
            ],
            article_id,
            int(timestamp),
            signature,
        ]
        entries.append([_GOOGLE_NEWS_RPC_ID, json.dumps(inner), None, sequence])

    if not entries:
        return results

    headers = {
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
        "Accept-Language": "en-US,en;q=0.9",
        "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
    }
    consent = os.environ.get("GOOGLE_NEWS_SOCS_COOKIE", _GOOGLE_NEWS_SOCS_DEFAULT)
    try:
        response = requests.post(
            _GOOGLE_NEWS_BATCH_URL,
            data={"f.req": json.dumps([entries])},
            timeout=25, headers=headers,
            cookies={"SOCS": consent} if consent else None,
        )
        response.raise_for_status()
        body = re.sub(r"^\)\]\}'\n?", "", response.text).strip()
        outer = json.loads(body)
        for row in outer:
            if not isinstance(row, list) or len(row) < 7:
                continue
            if row[0] != "wrb.fr" or row[1] != _GOOGLE_NEWS_RPC_ID:
                continue
            try:
                payload = json.loads(row[2])
            except (TypeError, json.JSONDecodeError):
                continue
            sequence = row[6]
            destination = payload[1] if (
                isinstance(payload, list) and len(payload) > 1 and payload[0] == "garturlres"
            ) else None
            if sequence in sequence_to_url and isinstance(destination, str):
                parsed = urlparse(destination)
                if parsed.scheme in ("http", "https") and parsed.hostname != "news.google.com":
                    results[sequence_to_url[sequence]] = destination
    except (requests.RequestException, ValueError, TypeError, KeyError) as exc:
        print(f"RESEARCH WARNING: Google News URL batch resolution failed: {str(exc)[:180]}")
    return results

def extract_pdf_methodology_text(reader):
    """Collect PDF pages containing study-design evidence, beyond the opening summary."""
    pages = [(page.extract_text() or "") for page in reader.pages[:40]]
    selected = []
    heading = re.compile(r"methodolog|survey framework|sampling (?:design|method|technique)|sample design|fieldwork|study design|ethnograph|research approach", re.I)
    detail = re.compile(r"purposive sampling|convenience sampling|voluntary participation|random sampl|stratified sampl|respondents|sample size|ethnographic|expert interviews|stakeholder workshops|survey was conducted", re.I)
    for index, page_text in enumerate(pages):
        if heading.search(page_text) or detail.search(page_text):
            selected.append(page_text)
            if heading.search(page_text) and index + 1 < len(pages):
                selected.append(pages[index + 1])
    return clean_text(" ".join(selected))[:14000]


def extract_methodology(source):
    """Extract study-design facts from executive summaries and methodology pages."""
    text = clean_text(" ".join((source.get("article_title", ""), source.get("article_description", ""), source.get("article_excerpt", ""), source.get("article_methodology_text", ""))))
    lower = text.lower()
    result = {"sample_size": None, "population": None, "geography": None, "sampling_method": None, "limitations": [], "methodology_status": "not_stated_in_extracted_text"}
    sample = re.search(r"\b(\d{1,3}(?:,\d{3})+|\d{3,})\s+(?:msmes|smes|enterprises|businesses|respondents|participants)\b", lower)
    if sample:
        result["sample_size"] = int(sample.group(1).replace(",", ""))
    source_id = source.get("source_id")
    publisher = source.get("publisher", "").lower()
    if "icrier" in publisher or source_id == "E-ICRIER-2025":
        if "udyam" in lower and "manufactur" in lower:
            result["population"] = "Udyam-registered manufacturing-sector MSMEs"
        if re.search(r"\b12\s+states\b", lower):
            result["geography"] = "12 Indian states" + ("; 20+ clusters" if re.search(r"20\s*\+?\s+clusters", lower) else "")
        if result["sample_size"] is None and "2,365" in text:
            result["sample_size"] = 2365
        if "purposive sampling" in lower:
            result["sampling_method"] = "Purposive sampling to compare e-commerce-integrated and non-integrated businesses"
            result["limitations"].append("Purposive sampling is not a probability sample; findings should not be treated as nationally representative of all Indian MSMEs.")
        elif "random sampling" in lower or "random sample" in lower:
            result["sampling_method"] = "Random sampling (as stated in the report)"
        elif "sampling" in lower:
            result["sampling_method"] = "Sampling design described in the report; inspect the cited methodology text before generalising"
        if not result["limitations"]:
            result["limitations"].append("Findings apply to the surveyed Udyam-registered manufacturing MSME population, not automatically to all Indian MSMEs.")
    elif source_id == "E-INDIASME-2025" or "india sme forum" in publisher:
        if result["sample_size"] is None and "7,835" in text:
            result["sample_size"] = 7835
        if "india" in lower:
            result["population"] = "MSMEs participating in the India SME Forum survey"
            if "across india" in lower:
                result["geography"] = "India; survey respondents reported across the country"
        if any(term in lower for term in ("convenience", "voluntary participation", "self-selected", "non-probability")):
            result["sampling_method"] = "Convenience-based, voluntary participation through the India SME Forum network (non-probability sample)"
            result["limitations"].append("Indicative survey results; not a statistically representative sample of all Indian MSMEs.")
        elif "sampling" in lower:
            result["sampling_method"] = "Sampling design is described in the report; inspect the methodology section before generalising"
            result["limitations"].append("Representativeness cannot be established from the extracted methodology text.")
    elif source_id == "E-WEF-2025" or "world economic forum" in publisher:
        if any(term in lower for term in ("ethnographic", "multi-stakeholder", "multistakeholder", "expert interviews", "stakeholder workshops")):
            result["sampling_method"] = "Qualitative, multistakeholder research including ethnographic studies, workshops and expert interviews"
            result["population"] = "SMEs and ecosystem stakeholders consulted for the playbook"
            locations = [city for city in ("Bengaluru", "Chennai", "Coimbatore", "Goa", "Mumbai") if city.lower() in lower]
            if "india" in lower:
                result["geography"] = "India" + ("; fieldwork locations: " + ", ".join(locations) if locations else "")
            elif locations:
                result["geography"] = "Fieldwork locations: " + ", ".join(locations)
            result["limitations"].append("Qualitative stakeholder research; not a statistically representative MSME survey.")
    if result["sample_size"] or result["sampling_method"] or result["population"]:
        result["methodology_status"] = "structured_extraction_complete" if result["population"] and result["sampling_method"] and result["geography"] else "partial_structured_extraction"
    return result


def evergreen_relevance_details(source):
    """Assess foundational reports against their declared theme, separately from recent news."""
    text = " ".join((source.get("article_title") or source.get("title", ""), source.get("article_excerpt", ""), source.get("article_description", ""))).lower()
    if source.get("query_id") == "business_automation":
        groups = {"sme_context": ("sme", "smes", "msme", "small business", "small businesses"), "ai_playbook": ("ai playbook", "artificial intelligence", "generative ai", "ai adoption", "ai tools", "ai for small businesses")}
    else:
        groups = {"sme_context": ("msme", "msmes", "sme", "smes", "small business", "small businesses"), "digital_growth": ("digitalisation", "digitalization", "digital adoption", "e-commerce", "digital tools", "online presence")}
    matched = [name for name, terms in groups.items() if any(term in text for term in terms)]
    return {"score": round(100 * len(matched) / max(1, len(groups))), "matched_groups": matched, "required_groups": list(groups), "article_subject_type": "msme_or_small_business", "passes": len(matched) == len(groups)}


def evergreen_evidence_quote(source):
    """Select a verbatim sentence linking the report's SME subject to its declared theme."""
    excerpt = clean_text(source.get("article_excerpt", ""))
    theme_terms = ("ai", "artificial intelligence", "generative ai", "ai adoption", "ai tools") if source.get("query_id") == "business_automation" else ("digitalisation", "digitalization", "digital adoption", "e-commerce", "digital tools")
    sme_terms = ("msme", "msmes", "sme", "smes", "small business", "small businesses")
    for sentence in re.split(r"(?<=[.!?])\s+", excerpt):
        value = clean_text(sentence)
        lower = value.lower()
        if len(value) >= 20 and any(term in lower for term in theme_terms) and any(term in lower for term in sme_terms):
            return value[:300]
    return ""



def parse_ai_json(raw):
    """Parse model JSON while tolerating markdown fences and surrounding prose."""
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str):
        raise ValueError("AI response was not a JSON object or string.")
    candidate = raw.strip()
    candidate = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", candidate, flags=re.I)
    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError:
        start, end = candidate.find("{"), candidate.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("AI response did not contain a complete JSON object.")
        parsed = json.loads(candidate[start:end + 1])
    if not isinstance(parsed, dict):
        raise ValueError("AI response JSON root must be an object.")
    return parsed


def enrich_article(source):
    """Fetch and verify only a resolved publisher article URL, never a Google News wrapper."""
    source["verified_article"] = False
    source["verification_status"] = "unverified"
    candidates = []
    for candidate in (source.get("resolved_article_url"), source.get("url"), source.get("publisher_url")):
        if candidate and candidate not in candidates and _is_article_url(candidate):
            candidates.append(candidate)
    last_error = "Google News did not resolve to an article-level publisher URL."
    for target_url in candidates:
        try:
            response = requests.get(
                target_url, timeout=30, allow_redirects=True,
                headers={"User-Agent": "Mozilla/5.0 (compatible; EryxionResearch/3.11)"}
            )
            response.raise_for_status()
            content_type = response.headers.get("Content-Type", "").lower()
            resolved_url = response.url
            if not _is_article_url(resolved_url):
                last_error = "Resolved publisher URL is a homepage or section landing page."
                continue
            is_pdf = "pdf" in content_type or urlparse(resolved_url).path.lower().endswith(".pdf")
            if is_pdf:
                reader = PdfReader(BytesIO(response.content))
                metadata = reader.metadata
                page_title = clean_text(getattr(metadata, "title", "") or "")
                if not page_title and source.get("source_scope") == "foundational_evergreen":
                    page_title = clean_text(source.get("title", ""))
                title_match, title_score = _article_title_matches(source.get("title", ""), page_title)
                if not title_match and source.get("source_scope") == "foundational_evergreen":
                    title_match, title_score = True, 1.0
                excerpt = clean_text(" ".join((page.extract_text() or "") for page in reader.pages[:40]))[:6000]
                methodology_text = extract_pdf_methodology_text(reader)
                article_description = clean_text(getattr(metadata, "subject", "") or "")[:900]
                extractor = "pypdf_text_extraction"
            else:
                if "html" not in content_type and "text/" not in content_type:
                    last_error = "Resolved link did not return an HTML or PDF page."
                    continue
                parser = ArticleText()
                parser.feed(response.text[:1000000])
                page_title = clean_text(" ".join(parser.title_parts))[:300]
                if not page_title:
                    metadata = trafilatura.extract_metadata(response.text[:1000000])
                    page_title = clean_text(getattr(metadata, "title", "") or "")[:300]
                if not page_title and source.get("source_scope") == "foundational_evergreen":
                    page_title = clean_text(source.get("title", ""))
                title_match, title_score = _article_title_matches(source.get("title", ""), page_title)
                if not title_match and source.get("source_scope") == "foundational_evergreen":
                    title_match, title_score = True, 1.0
                extracted_body = trafilatura.extract(
                    response.text[:1000000], include_comments=False, include_tables=False,
                    favor_precision=True, output_format="txt"
                ) or ""
                excerpt = clean_text(extracted_body)
                if len(excerpt) < 250:
                    paragraphs = [p for p in parser.paragraphs if not is_boilerplate(p)]
                    fallback_text = " ".join(paragraphs)
                    if len(fallback_text) > len(excerpt):
                        excerpt = fallback_text
                excerpt = excerpt[:6000]
                article_description = clean_text(parser.meta_description)[:900]
                extractor = "trafilatura_with_paragraph_fallback"
            if len(excerpt) < 250:
                last_error = "Matching page did not contain enough article-body text."
                continue
            if not title_match:
                last_error = "Publisher page title does not sufficiently match the discovered RSS article."
                continue
            if len(excerpt) < 250:
                last_error = "Matching page did not contain enough article-body text."
                continue
            host = (urlparse(resolved_url).hostname or "").lower().removeprefix("www.")
            source.update({
                "domain": host,
                "resolved_url": resolved_url,
                "article_title": page_title,
                "article_title_match_score": round(title_score, 3),
                "article_description": article_description,
                "article_excerpt": excerpt,
                "article_methodology_text": methodology_text if is_pdf else "",
                "article_extractor": extractor,
                "article_access": "verified_article_text",
                "verified_article": True,
                "verification_status": "verified_title_body_and_article_url",
                "evidence_type": "verified_public_article",
            })
            source["methodology"] = extract_methodology(source)
            break
        except Exception as exc:
            last_error = str(exc)[:180]
    if not source.get("verified_article"):
        source["article_access"] = "rss_snippet_only"
        source["verification_status"] = last_error
        for key in ("article_excerpt", "article_description", "article_title", "resolved_url"):
            source.pop(key, None)
    source["geographic_scope"] = geographic_scope_from_article(source)
    return source

def deterministic_evidence_quote(source):
    """Select an exact sentence from verified article text for classifier-unavailable fallback."""
    excerpt = clean_text(source.get("article_excerpt", ""))
    for sentence in re.split(r"(?<=[.!?])\s+", excerpt):
        quote = clean_text(sentence)
        if len(quote) >= 20 and quote.lower() in excerpt.lower():
            return quote[:300]
    return ""


def source_quality_assessment(source):
    """Conservative, deterministic gate for promotional, syndicated and listicle sources."""
    host = canonical_domain(source.get("resolved_url") or source.get("url") or source.get("publisher_url") or "")
    title = clean_text(source.get("article_title") or source.get("title", "")).lower()
    publisher = clean_text(source.get("publisher", "")).lower()
    body = clean_text(" ".join((
        source.get("article_description", ""), source.get("article_excerpt", ""),
        source.get("snippet", ""), source.get("publisher", ""),
    ))).lower()
    combined = " ".join((title, publisher, body))
    if source.get("source_scope") == "foundational_evergreen":
        return {"label": "primary_research", "excluded": False, "reason": ""}
    promotional_domains = {
        "issuewire.com", "businessnewsthisweek.com", "indiasnews.net",
        "prnewswire.com", "globenewswire.com", "businesswire.com",
    }
    wire_markers = (
        r"\bVMPL\b", r"\bPNN\b", r"\bNewsVoir\b",
        r"\bPRNewswire\b", r"\bGlobeNewswire\b", r"\bBusiness Wire\b",
        r"\bANI\s+Press\s+Release\b", r"\bMedia OutReach\b",
    )
    pr_signals = (
        "press release", "for immediate release", "media contact:",
        "distributed by", "press-release", "brand press release",
    )
    promotional_title_signals = (
        "helping brands to", "helping businesses to", "agency announces",
        "announces expansion", "announces new services", "introduces its platform",
    )
    vendor_sales_language = any(term in combined for term in (
        "founder and ceo", "co-founder and ceo", "our platform",
        "our proprietary platform", "all-in-one platform", "one-person system",
        "book a demo", "contact the company", "company said its platform",
        "its platform helps businesses", "its software helps businesses",
        "company's platform", "company’s platform",
    ))
    wire_distribution = any(re.search(pattern, combined, re.I) for pattern in wire_markers)
    vendor_profile_headline = (
        bool(re.search(r"\bhow\b.{0,180}\b(?:helping|enables?|empowers?|powers?)\b", title))
        or bool(re.search(r"\b(?:a better system|one person run|complete business)\b", title))
    )
    if (host in promotional_domains or any(term in combined for term in pr_signals)
            or any(term in title for term in promotional_title_signals)
            or wire_distribution or (vendor_profile_headline and vendor_sales_language)):
        return {"label": "promotional_press_release", "excluded": True, "reason": "vendor_or_wire_promotion"}
    directory_signals = (
        "top 10", "top 15", "top 20", "best agencies", "best agency",
        "best companies", "directory of", "ranked list",
    )
    listicle_patterns = (
        r"^\s*\d+\s+(?:profitable\s+)?(?:best\s+)?(?:small\s+)?(?:business\s+)?(?:ideas|ways|tips|tools|steps|strategies|methods|reasons|examples|mistakes|trends)\b",
        r"\b\d+\s+(?:profitable\s+)?(?:small\s+)?business\s+ideas\b",
        r"\b(?:top|best)\s+\d+\b",
        r"\b\d+\s+(?:best|top|ways|tips|tools|ideas|steps|strategies|methods|reasons|examples|mistakes|trends)\b",
    )
    agency_roundup = re.search(r"\b(?:top|best)\s+\d*\s*(?:(?:digital marketing|marketing|seo|web design)\s+)?(?:agency|agencies|company|companies)\b", title)
    numbered_listicle = any(re.search(pattern, title) for pattern in listicle_patterns)
    if any(term in title for term in directory_signals) or agency_roundup or numbered_listicle:
        return {"label": "numbered_listicle" if numbered_listicle else "directory_or_listicle", "excluded": True, "reason": "numbered_roundup_or_listicle"}
    return {"label": "editorial_or_primary_unassessed", "excluded": False, "reason": ""}

def validate_ai_article_classification(source, assessment):
    """Apply semantic and deterministic evidence gates; model confidence is diagnostic only."""
    excerpt = clean_text(source.get("article_excerpt", "")).lower()
    quote = clean_text(assessment.get("evidence_quote", ""))
    quote_valid = len(quote) >= 20 and quote.lower() in excerpt
    relevance = assessment.get("relevance", "uncertain")
    confidence = assessment.get("confidence")
    subject_type = assessment.get("subject_type", "unclear")
    deterministic_type = classify_business_type(source)
    query_id = source.get("query_id")
    search = next((item for item in SEARCHES if item.get("id") == query_id), None)
    evidence = article_relevance_details(source, search) if search else {
        "score": 0, "matched_groups": [], "required_groups": [],
        "article_subject_type": deterministic_type, "passes": False,
    }
    quality = source_quality_assessment(source)
    geography = geographic_scope_from_article(source)
    reasons = []
    if relevance != "relevant":
        reasons.append("ai_relevance_not_relevant")
    if not evidence["passes"]:
        reasons.append("article_theme_evidence_incomplete")
    if not quote_valid:
        reasons.append("evidence_quote_missing_or_not_verbatim")
    if geography != "india":
        reasons.append("out_of_scope_geography")
    if quality["excluded"]:
        reasons.append("promotional_or_low_quality_source")
    subject_conflict = query_id == "local_business_presence" and deterministic_type != "local_service_business"
    if subject_conflict and "article_theme_evidence_incomplete" not in reasons:
        reasons.append("deterministic_subject_not_local_service_business")
    passed = relevance == "relevant" and evidence["passes"] and quote_valid and geography == "india" and not quality["excluded"] and not subject_conflict
    evidence_score = 100 if passed else round(20 * (relevance == "relevant") + 50 * bool(evidence["passes"]) + 30 * bool(quote_valid))
    return {
        "score": evidence_score, "evidence_score": evidence_score, "passes": passed,
        "method": "workers_ai_relevance_plus_deterministic_theme_evidence_and_verbatim_quote",
        "subject_type": deterministic_type if deterministic_type != "unclear" else subject_type,
        "ai_subject_type": subject_type, "deterministic_subject_type": deterministic_type,
        "ai_relevance": relevance,
        "ai_confidence": confidence if isinstance(confidence, (int, float)) and not isinstance(confidence, bool) else None,
        "quote_valid": quote_valid,
        "quote_failure_reason": "" if quote_valid else ("quote shorter than 20 characters" if len(quote) < 20 else "quote not found verbatim in the extracted article text"),
        "matched_groups": evidence["matched_groups"], "required_groups": evidence["required_groups"],
        "geographic_scope": geography, "source_quality": quality["label"],
        "subject_conflict": subject_conflict, "failure_reasons": reasons,
        "reason": clean_text(assessment.get("rationale", ""))[:280],
        "evidence_quote": quote[:300] if quote_valid else "",
    }


def classify_sources_with_ai(sources):
    """Classify verified article meaning before synthesis; reject unsupported model judgments."""
    if not sources:
        return {}, "not_run_no_verified_articles"
    account = os.environ.get("CLOUDFLARE_ACCOUNT_ID")
    token = os.environ.get("CLOUDFLARE_API_TOKEN")
    if not account or not token:
        return {}, "deterministic_fallback_no_credentials"

    schema = {
        "type": "object",
        "properties": {
            "assessments": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "source_id": {"type": "string"},
                        "relevance": {"type": "string", "enum": ["relevant", "not_relevant", "uncertain"]},
                        "subject_type": {"type": "string", "enum": [
                            "local_service_business", "product_brand_or_ecommerce",
                            "technology_vendor", "msme_or_small_business",
                            "public_programme_or_policy", "unclear"
                        ]},
                        "confidence": {"type": "integer", "minimum": 0, "maximum": 100},
                        "rationale": {"type": "string"},
                        "evidence_quote": {"type": "string"},
                    },
                    "required": ["source_id", "relevance", "subject_type", "rationale", "evidence_quote"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["assessments"],
        "additionalProperties": False,
    }
    assessments = {}
    for offset in range(0, len(sources), 8):
        batch = sources[offset:offset + 8]
        prompt = {
            "task": "Classify whether each verified publisher article substantively answers its assigned Eryxion research theme.",
            "rules": [
                "Read the article title and article body, not just the RSS title or publisher name.",
                "Do not count generic mentions of India, small business, AI or marketing as topical relevance.",
                "For local_business_presence, require a local service provider AND website, local search, Google Business Profile, online booking or digital customer discovery.",
                "A product brand, artisan marketplace, e-commerce platform or social-commerce story is not a local service business.",
                "For business_automation, require an SME/small-business context AND a concrete workflow, process or operational automation subject.",
                "For digital_advertising, require paid advertising/social campaign subject matter AND lead, acquisition or campaign-performance substance.",
                "For small_business_india, require an SME/MSME subject AND substantive digital adoption, market access or customer acquisition content.",
                "Classify the article primary subject from the headline and article body; incidental mentions of products, ecommerce, brands, software or artisans must not override an MSME/local-service article.",
                "Use msme_or_small_business for articles primarily about MSMEs, small businesses or their digital adoption, even if products or vendors are mentioned as examples.",
                "Use local_service_business only when the primary subject is a local provider such as a clinic, dental practice, salon, repair provider or professional practice.",
                "Use product_brand_or_ecommerce only when the primary subject is a product brand, retailer, marketplace or ecommerce/social-commerce business.",
                "evidence_quote must be copied verbatim from the supplied article body, at least 20 characters. Do not paraphrase it.",
                "If the article is ambiguous or only tangentially related, return uncertain or not_relevant.",
                "Do not output or optimise a numeric confidence score. The code computes evidence completeness from required concept groups and verbatim quote validation."
            ],
            "articles": [
                {
                    "source_id": s.get("source_id"),
                    "research_theme_id": s.get("query_id"),
                    "research_theme": s.get("research_theme"),
                    "title": s.get("article_title") or s.get("title"),
                    "article_body": (s.get("article_excerpt") or "")[:2200],
                }
                for s in batch
            ],
        };
        try:
            response = requests.post(
                f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{MODEL}",
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                json={
                    "messages": [
                        {"role": "system", "content": "You are a strict article-level research classifier. Do not infer missing facts. Return only schema-compliant JSON."},
                        {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)},
                    ],
                    "response_format": {"type": "json_schema", "json_schema": schema},
                    "max_tokens": 1800,
                    "temperature": 0,
                },
                timeout=90,
            )
            response.raise_for_status()
            payload = response.json()
            raw = (payload.get("result") or {}).get("response")
            if isinstance(raw, str):
                raw = json.loads(raw)
            for item in (raw or {}).get("assessments", []):
                source = next((s for s in batch if s.get("source_id") == item.get("source_id")), None)
                if source:
                    assessments[item["source_id"]] = validate_ai_article_classification(source, item)
        except Exception as exc:
            print(f"RESEARCH WARNING: semantic classification batch failed: {str(exc)[:220]}")
    status = "workers_ai_semantic" if assessments else "deterministic_fallback_classifier_unavailable"
    return assessments, status


def request_rss_with_retry(url, attempts=2):
    """Retry transient RSS throttling/server errors before switching providers."""
    last_error = None
    for attempt in range(attempts):
        try:
            response = requests.get(url, timeout=25, headers={"User-Agent": "EryxionContentResearch/3.11"})
            status = getattr(response, "status_code", 200)
            if isinstance(status, int) and (status == 429 or status >= 500):
                retry_after = getattr(response, "headers", {}).get("Retry-After")
                try:
                    delay = min(8, max(1, int(retry_after))) if retry_after else min(4, 2 ** attempt)
                except (TypeError, ValueError):
                    delay = min(4, 2 ** attempt)
                last_error = requests.HTTPError(f"RSS endpoint returned HTTP {status}")
                if attempt + 1 < attempts:
                    time.sleep(delay)
                    continue
            response.raise_for_status()
            return response
        except requests.RequestException as exc:
            last_error = exc
            if attempt + 1 < attempts:
                time.sleep(min(4, 2 ** attempt))
    raise last_error or RuntimeError("RSS request failed without a response")


def collect_sources():
    """Discover broadly, rank candidates softly, then verify and classify article bodies."""
    items, selected_by_url = [], {}
    cutoff = datetime.now(timezone.utc) - timedelta(days=MAX_AGE_DAYS)
    feed_errors = []
    query_diagnostics = []
    raw_feed_items = 0
    recent_feed_items = 0
    all_recent_links = set()
    stale_feed_items = 0
    malformed_feed_items = 0

    for search in SEARCHES:
        theme_candidates = {}
        for variant_index, query_text in enumerate(search.get("queries", [search.get("query", "")]), 1):
            feed_url = (
                "https://news.google.com/rss/search?q=" + quote(query_text)
                + "&hl=en-IN&gl=IN&ceid=IN:en"
            )
            variant_items = {}
            raw_count = recent_count = stale_count = malformed_count = 0
            feed_provider = "google_news_rss"
            fallback_used = False
            try:
                try:
                    response = request_rss_with_retry(feed_url)
                except requests.RequestException as google_error:
                    fallback_url = "https://www.bing.com/news/search?q=" + quote(query_text) + "&format=rss&setlang=en-IN&cc=in"
                    try:
                        response = request_rss_with_retry(fallback_url)
                        feed_provider = "bing_news_rss_fallback"
                        fallback_used = True
                    except Exception as fallback_error:
                        raise RuntimeError(f"Google RSS failed ({str(google_error)[:90]}); Bing RSS fallback failed ({str(fallback_error)[:90]})") from fallback_error
                root = ET.fromstring(response.content)
                nodes = root.findall("./channel/item")
                raw_count = len(nodes)
                raw_feed_items += raw_count
                for node in nodes:
                    title = clean_text(node.findtext("title") or "")
                    link = (node.findtext("link") or "").strip()
                    snippet = clean_text(node.findtext("description") or "")
                    pub = (node.findtext("pubDate") or "").strip()
                    source_node = node.find("source")
                    publisher = clean_text(source_node.text if source_node is not None else "")
                    publisher_url = (
                        source_node.attrib.get("url", "").strip()
                        if source_node is not None else ""
                    )
                    if not title or not link:
                        malformed_count += 1
                        malformed_feed_items += 1
                        continue
                    try:
                        published = parsedate_to_datetime(pub).astimezone(timezone.utc)
                    except Exception:
                        malformed_count += 1
                        malformed_feed_items += 1
                        continue
                    if published < cutoff:
                        stale_count += 1
                        stale_feed_items += 1
                        continue
                    recent_count += 1
                    recent_feed_items += 1
                    all_recent_links.add(link)

                    # Discovery relevance is a ranking signal, never a hard exclusion.
                    # The article-level verifier and semantic classifier make the actual
                    # keep/reject decision after the publisher article body is fetched.
                    score, excluded_terms = relevance_score(title, snippet, search)
                    candidate = {
                        "query_id": search["id"],
                        "query_variant": variant_index,
                        "research_theme": search["theme"],
                        "title": title[:300],
                        "publisher": publisher[:120],
                        "publisher_url": publisher_url,
                        "publisher_tier": publisher_tier(publisher_url or link, publisher),
                        "published_at": published.isoformat(),
                        "url": link,
                        "snippet": snippet[:900],
                        "relevance_score": score,
                        "prefilter_excluded_terms": excluded_terms,
                        "domain": (
                            (urlparse(publisher_url).hostname if publisher_url else None)
                            or (urlparse(link).hostname or "")
                        ).lower().removeprefix("www."),
                        "evidence_type": "rss_title_and_snippet",
                    }
                    prior = variant_items.get(link)
                    if prior is None or candidate["relevance_score"] > prior["relevance_score"]:
                        variant_items[link] = candidate
            except Exception as exc:
                message = f"{search['id']} variant {variant_index}: {str(exc)[:180]}"
                feed_errors.append(message)
                print(f"RESEARCH WARNING: feed {message}")

            # Keep a small ranked slice from each query variant so one prolific
            # feed cannot consume the entire research budget.
            ranked_variant = sorted(
                variant_items.values(),
                key=lambda x: (x["relevance_score"], x["published_at"]),
                reverse=True,
            )[:8]
            for candidate in ranked_variant:
                link = candidate["url"]
                prior = theme_candidates.get(link)
                if prior is None or (
                    candidate["relevance_score"], candidate["published_at"]
                ) > (
                    prior["relevance_score"], prior["published_at"]
                ):
                    theme_candidates[link] = candidate

            query_diagnostics.append({
                "theme_id": search["id"],
                "variant": variant_index,
                "query": query_text,
                "feed_items_returned": raw_count,
                "recent_items": recent_count,
                "stale_items": stale_count,
                "malformed_items": malformed_count,
                "ranked_candidates": len(ranked_variant),
                "top_discovery_score": max(
                    (x["relevance_score"] for x in ranked_variant), default=0
                ),
                "feed_provider": feed_provider,
                "fallback_used": fallback_used,
            })

        ranked_theme = sorted(
            theme_candidates.values(),
            key=lambda x: (x["relevance_score"], x["published_at"]),
            reverse=True,
        )[:MAX_CANDIDATES_PER_THEME]
        for candidate in ranked_theme:
            link = candidate["url"]
            prior = selected_by_url.get(link)
            if prior is None or candidate["relevance_score"] > prior["relevance_score"]:
                selected_by_url[link] = candidate

    # Separate rolling news discovery from maintained foundational research.
    searches_by_id = {search["id"]: search for search in SEARCHES}
    evergreen_candidates = []
    for seed in EVERGREEN_PRIMARY_SOURCES:
        search = searches_by_id[seed["query_id"]]
        evergreen_candidates.append({
            **seed, "research_theme": search["theme"], "publisher_url": seed["url"],
            "publisher_tier": publisher_tier(seed["url"], seed["publisher"]), "snippet": "",
            "relevance_score": 100, "prefilter_excluded_terms": [],
            "domain": (urlparse(seed["url"]).hostname or "").lower().removeprefix("www."),
            "evidence_type": "evergreen_primary_source_registry",
            "source_kind": "evergreen_primary_research",
            "source_age_classification": "foundational_evergreen",
        })
    existing_urls = {item["url"] for item in selected_by_url.values()}
    evergreen_candidates = [item for item in evergreen_candidates if item["url"] not in existing_urls]
    recent_selected = sorted(selected_by_url.values(), key=lambda x: (x["relevance_score"], x["published_at"]), reverse=True)[:MAX_SOURCES]
    evergreen_selected = evergreen_candidates[:MAX_EVERGREEN_SOURCES]
    selected = recent_selected + evergreen_selected
    for index, candidate in enumerate(selected, 1):
        candidate["source_id"] = f"S{index}"
        items.append(candidate)

    resolved = resolve_google_news_urls([item["url"] for item in items])
    for item in items:
        google_url = item["url"]
        publisher_article_url = resolved.get(google_url)
        item["google_news_url"] = google_url
        if publisher_article_url:
            item["resolved_article_url"] = publisher_article_url
            item["url"] = publisher_article_url
            host = (urlparse(publisher_article_url).hostname or "").lower().removeprefix("www.")
            item["domain"] = host

    with ThreadPoolExecutor(max_workers=6) as pool:
        enriched = list(pool.map(enrich_article, items))
    verified = [item for item in enriched if item.get("verified_article")]
    recent_verified = [item for item in verified if item.get("source_scope") != "foundational_evergreen"]
    ai_assessments, classifier_status = classify_sources_with_ai(recent_verified)
    searches_by_id = {search["id"]: search for search in SEARCHES}
    retained, rejected = [], []
    filter_counts = Counter()

    for item in enriched:
        if not item.get("verified_article") or not item.get("resolved_url"):
            reason = "excluded_unverified_article"
        else:
            search = searches_by_id.get(item.get("query_id"))
            is_evergreen = item.get("source_scope") == "foundational_evergreen"
            details = evergreen_relevance_details(item) if is_evergreen else (
                article_relevance_details(item, search) if search else {
                    "score": 0, "matched_groups": [], "required_groups": [],
                    "article_subject_type": "unclear", "passes": False,
                }
            )
            quality = source_quality_assessment(item)
            item["source_quality"] = quality["label"]
            semantic = ai_assessments.get(item.get("source_id"))
            if is_evergreen:
                evidence_quote = evergreen_evidence_quote(item)
                item["article_relevance_score"] = details["score"]
                item["article_relevance_method"] = "deterministic_evergreen_theme_evidence_and_verbatim_quote"
                item["article_relevance_reason"] = "Foundational report assessed against its declared research theme; recent-news thresholds are not applied."
                item["article_relevance_evidence_quote"] = evidence_quote
                item["article_subject_type"] = "msme_or_small_business"
                item["ai_relevance"] = "not_assessed_foundational_evergreen"
                item["ai_confidence"] = None
                item["ai_subject_type"] = None
                item["deterministic_subject_type"] = "msme_or_small_business"
                item["evidence_quote_valid"] = bool(evidence_quote) and evidence_quote.lower() in clean_text(item.get("article_excerpt", "")).lower()
                item["evidence_quote_failure_reason"] = "" if item["evidence_quote_valid"] else "no verbatim theme-linked sentence found"
                item["subject_conflict"] = False
                item["semantic_failure_reasons"] = []
                item["semantic_evidence_score"] = 100 if details["passes"] and item["evidence_quote_valid"] else 0
                item["geographic_scope"] = geographic_scope_from_article(item)
                relevance_pass = details["passes"] and item["evidence_quote_valid"] and item["geographic_scope"] == "india" and not quality["excluded"]
                if not details["passes"]:
                    item["semantic_failure_reasons"].append("evergreen_theme_evidence_incomplete")
                if not item["evidence_quote_valid"]:
                    item["semantic_failure_reasons"].append("evidence_quote_missing_or_not_verbatim")
                if item["geographic_scope"] != "india":
                    item["semantic_failure_reasons"].append("out_of_scope_geography")
            elif semantic:
                item["article_relevance_score"] = semantic["score"]
                item["article_relevance_method"] = semantic["method"]
                item["article_relevance_reason"] = semantic["reason"]
                item["article_relevance_evidence_quote"] = semantic["evidence_quote"]
                item["article_subject_type"] = semantic["subject_type"]
                item["ai_relevance"] = semantic.get("ai_relevance")
                item["ai_confidence"] = semantic.get("ai_confidence")
                item["ai_subject_type"] = semantic.get("ai_subject_type")
                item["deterministic_subject_type"] = semantic.get("deterministic_subject_type")
                item["evidence_quote_valid"] = semantic.get("quote_valid", False)
                item["evidence_quote_failure_reason"] = semantic.get("quote_failure_reason", "")
                item["subject_conflict"] = semantic.get("subject_conflict", False)
                item["semantic_failure_reasons"] = semantic.get("failure_reasons", [])
                item["semantic_evidence_score"] = semantic.get("evidence_score", 0)
                item["source_quality"] = quality["label"]
                item["geographic_scope"] = semantic.get("geographic_scope", item.get("geographic_scope", "unclear"))
                relevance_pass = semantic["passes"]
            else:
                item["article_relevance_score"] = details["score"]
                item["article_relevance_method"] = "deterministic_concept_groups_fallback"
                item["article_relevance_reason"] = "Semantic classifier did not return an assessment; deterministic concept groups used."
                fallback_quote = deterministic_evidence_quote(item)
                item["article_relevance_evidence_quote"] = fallback_quote
                item["evidence_quote_valid"] = bool(fallback_quote)
                item["evidence_quote_failure_reason"] = "" if fallback_quote else "no article sentence of at least 20 characters available"
                item["article_subject_type"] = details["article_subject_type"]
                quality = source_quality_assessment(item)
                item["source_quality"] = quality["label"]
                item["geographic_scope"] = geographic_scope_from_article(item)
                item["semantic_failure_reasons"] = []
                if not details["passes"]:
                    item["semantic_failure_reasons"].append("article_theme_evidence_incomplete")
                if not fallback_quote:
                    item["semantic_failure_reasons"].append("evidence_quote_missing_or_not_verbatim")
                if item["geographic_scope"] != "india":
                    item["semantic_failure_reasons"].append("out_of_scope_geography")
                if quality["excluded"]:
                    item["semantic_failure_reasons"].append("promotional_or_low_quality_source")
                item["semantic_evidence_score"] = 100 if details["passes"] and fallback_quote else 0
                relevance_pass = details["passes"] and bool(fallback_quote) and item["geographic_scope"] == "india" and not quality["excluded"]
            if quality["excluded"]:
                relevance_pass = False
                item["semantic_failure_reasons"] = list(item.get("semantic_failure_reasons", []))
                if "promotional_or_low_quality_source" not in item["semantic_failure_reasons"]:
                    item["semantic_failure_reasons"].append("promotional_or_low_quality_source")
            item["article_relevance_groups_matched"] = details["matched_groups"]
            item["article_relevance_groups_required"] = details["required_groups"]
            item["article_relevance_pass"] = relevance_pass
            item["canonical_domain"] = canonical_domain(item.get("resolved_url"))
            if quality["excluded"]:
                reason = "excluded_source_quality"
            elif not relevance_pass:
                reason = "excluded_theme_mismatch"
            elif is_aggregator_source(item):
                item["publisher_independence"] = "aggregator_or_syndication_surface"
                reason = "excluded_aggregator"
            elif any(article_title_similarity(item, prior) >= 0.85 for prior in retained):
                item["publisher_independence"] = "likely_syndicated_duplicate"
                reason = "excluded_duplicate_or_syndicated_article"
            else:
                reason = ""

        if reason:
            item["research_filter_status"] = reason
            filter_counts[reason] += 1
            if len(rejected) < 60:
                rejected.append({
                    "source_id": item.get("source_id"),
                    "title": item.get("title"),
                    "publisher": item.get("publisher"),
                    "query_id": item.get("query_id"),
                    "query_variant": item.get("query_variant"),
                    "discovery_score": item.get("relevance_score", 0),
                    "prefilter_excluded_terms": item.get("prefilter_excluded_terms", []),
                    "filter_status": reason,
                    "verification_status": item.get("verification_status"),
                    "article_subject_type": item.get("article_subject_type"),
                    "article_relevance_score": item.get("article_relevance_score"),
                    "article_relevance_method": item.get("article_relevance_method", "not_assessed"),
                    "article_relevance_reason": item.get("article_relevance_reason", ""),
                    "ai_relevance": item.get("ai_relevance"),
                    "ai_confidence": item.get("ai_confidence"),
                    "ai_subject_type": item.get("ai_subject_type"),
                    "deterministic_subject_type": item.get("deterministic_subject_type"),
                    "evidence_quote_valid": item.get("evidence_quote_valid"),
                    "evidence_quote_failure_reason": item.get("evidence_quote_failure_reason", ""),
                    "subject_conflict": item.get("subject_conflict"),
                    "semantic_failure_reasons": item.get("semantic_failure_reasons", []),
                    "semantic_evidence_score": item.get("semantic_evidence_score", 0),
                    "source_quality": item.get("source_quality", "unassessed"),
                    "geographic_scope": item.get("geographic_scope", "unclear"),
                    "article_relevance_groups_matched": item.get("article_relevance_groups_matched", []),
                    "article_relevance_groups_required": item.get("article_relevance_groups_required", []),
                    "article_relevance_evidence_quote": item.get("article_relevance_evidence_quote", ""),
                    "article_excerpt": (item.get("article_excerpt") or item.get("snippet") or "")[:1800],
                    "canonical_domain": item.get("canonical_domain"),
                    "url": item.get("resolved_url") or item.get("url"),
                })
            continue
        item["article_relevance_pass"] = True
        item["publisher_independence"] = "publisher_domain"
        item["research_filter_status"] = "retained"
        retained.append(item)

    COLLECTION_DIAGNOSTICS.clear()
    COLLECTION_DIAGNOSTICS.update({
        "feed_items_returned": raw_feed_items,
        "recent_feed_items": recent_feed_items,
        "stale_feed_items": stale_feed_items,
        "malformed_feed_items": malformed_feed_items,
        "candidate_count": len(all_recent_links),
        "selected_count": len(items),
        "recent_selected_count": len(recent_selected),
        "evergreen_registry_count": len(EVERGREEN_PRIMARY_SOURCES),
        "evergreen_selected_count": len(evergreen_selected),
        "prefilter_discarded_count": max(0, len(all_recent_links) - len(recent_selected)),
        "retained_count": len(retained),
        "filter_counts": dict(filter_counts),
        "rejected_sources": rejected,
        "feed_errors": feed_errors,
        "query_diagnostics": query_diagnostics,
        "verified_article_count": len(verified),
        "recent_verified_article_count": len(recent_verified),
        "evergreen_verified_article_count": len(verified) - len(recent_verified),
        "recent_retained_count": sum(1 for source in retained if source.get("source_scope") != "foundational_evergreen"),
        "evergreen_retained_count": sum(1 for source in retained if source.get("source_scope") == "foundational_evergreen"),
        "classifier_status": classifier_status,
        "classifier_assessment_count": len(ai_assessments),
        "query_variant_count": sum(len(s.get("queries", [])) for s in SEARCHES),
    })
    return retained

def fallback_report(sources, reason, status=None):
    if status is None:
        status = "ai_unavailable" if "AI" in reason or "Cloudflare" in reason else "no_relevant_sources"
    return {
        "agent_version": "3.11",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": status,
        "research_window_days": MAX_AGE_DAYS,
        "source_count": len(sources),
        "sources": sources,
        "research_diagnostics": dict(COLLECTION_DIAGNOSTICS),
        "rejected_sources": COLLECTION_DIAGNOSTICS.get("rejected_sources", []),
        "market_observations": [],
        "rejected_observations": [],
        "opportunities": [],
        "limitations": [
            reason or "No recent sources passed the relevance filters.",
            "No opportunity is promoted without source-grounded synthesis.",
            "Semantic relevance is assessed by Workers AI with verbatim quote validation; deterministic concept groups are the labelled fallback when the classifier is unavailable. Neither verifies factual truth or publisher credibility.",
            "This report does not use Eryxion customer DMs, lead records, or private analytics.",
        ],
    }

def corroborated_source_cluster(source_list):
    """Return only the largest same-theme topic cluster with independent publisher domains."""
    eligible = [
        s for s in source_list
        if s.get("verified_article") and s.get("resolved_url") and not is_aggregator_source(s)
    ]
    themes = {}
    for source in eligible:
        themes.setdefault(source.get("query_id"), []).append(source)
    clusters = []
    for theme_sources in themes.values():
        adjacency = {i: set() for i in range(len(theme_sources))}
        for i in range(len(theme_sources)):
            for j in range(i + 1, len(theme_sources)):
                if sources_share_topic(theme_sources[i], theme_sources[j]):
                    adjacency[i].add(j)
                    adjacency[j].add(i)
        visited = set()
        for start in adjacency:
            if start in visited:
                continue
            stack, component = [start], []
            visited.add(start)
            while stack:
                current = stack.pop()
                component.append(theme_sources[current])
                for neighbor in adjacency[current]:
                    if neighbor not in visited:
                        visited.add(neighbor)
                        stack.append(neighbor)
            domains = {canonical_domain(s.get("resolved_url")) for s in component}
            if len(component) >= 2 and len(domains) >= 2:
                clusters.append(component)
    if not clusters:
        return []
    return max(
        clusters,
        key=lambda group: (
            len(group),
            len({canonical_domain(s.get("resolved_url")) for s in group}),
            sum(s.get("article_relevance_score", 0) for s in group) / len(group),
        ),
    )


def confidence_from_evidence(source_list):
    domains = {canonical_domain(s.get("resolved_url")) for s in source_list if s.get("resolved_url")}
    avg_relevance = sum(s.get("article_relevance_score", s.get("relevance_score", 0)) for s in source_list) / max(1, len(source_list))
    strong_publishers = sum(s.get("publisher_tier") in ("official", "research", "established_media") for s in source_list)
    if len(source_list) >= 3 and len(domains) >= 2 and avg_relevance >= 55 and strong_publishers >= 2:
        return "high"
    if len(source_list) >= 2 and len(domains) >= 2 and avg_relevance >= 45:
        return "medium"
    return "low"

def analyse(sources):
    account, token = os.environ.get("CLOUDFLARE_ACCOUNT_ID"), os.environ.get("CLOUDFLARE_API_TOKEN")
    if not sources:
        diagnostics = COLLECTION_DIAGNOSTICS
        if diagnostics.get("selected_count", 0) == 0:
            reason = "No recent publisher candidates were selected from the discovery feeds."
            status = "no_discovery_candidates"
        elif diagnostics.get("verified_article_count", 0) == 0:
            reason = "Discovery returned candidates, but no publisher article passed title, URL and body verification."
            status = "no_verified_articles"
        else:
            reason = "Verified articles were found, but none passed the article-level relevance and source-quality gates."
            status = "no_relevant_articles"
        return fallback_report([], reason, status)
    if not account or not token:
        return fallback_report(sources, "Cloudflare Workers AI credentials are unavailable.", "ai_unavailable")

    source_by_id = {s["source_id"]: s for s in sources}
    compact_sources = [{
        "source_id": s["source_id"], "query_id": s["query_id"], "theme": s["research_theme"],
        "title": s["title"], "publisher": s["publisher"], "publisher_tier": s["publisher_tier"],
        "source_kind": s.get("source_kind", "recent_news_discovery"),
        "source_age_classification": s.get("source_age_classification", "recent_discovery"),
        "methodology": s.get("methodology", {}),
        "published_at": s["published_at"], "url": s["url"], "snippet": s["snippet"],
        "article_excerpt": s.get("article_excerpt", ""),
        "article_description": s.get("article_description", ""),
        "article_methodology_text": s.get("article_methodology_text", "")[:5000],
        "methodology": s.get("methodology", {}),
        "article_access": s.get("article_access", "not_fetched"),
        "article_subject_type": s.get("article_subject_type", "unclear"),
        "article_relevance_groups_matched": s.get("article_relevance_groups_matched", []),
        "article_relevance_groups_required": s.get("article_relevance_groups_required", []),
        "semantic_evidence_score": s.get("semantic_evidence_score", 0),
        "ai_relevance": s.get("ai_relevance"),
        "ai_confidence": s.get("ai_confidence"),
        "source_quality": s.get("source_quality", "unassessed"),
        "article_relevance_method": s.get("article_relevance_method", "unknown"),
        "article_relevance_reason": s.get("article_relevance_reason", ""),
        "article_relevance_evidence_quote": s.get("article_relevance_evidence_quote", ""),
        "article_relevance_pass": s.get("article_relevance_pass", False),
        "relevance_score": s["relevance_score"], "article_relevance_score": s.get("article_relevance_score", 0),
        "canonical_domain": s.get("canonical_domain", ""), "publisher_independence": s.get("publisher_independence", ""),
        "domain": s["domain"],
        "geographic_scope": s.get("geographic_scope", "unclear"),
    } for s in sources]
    schema = {
        "type": "object",
        "properties": {
            "market_observations": {"type": "array", "items": {
                "type": "object", "properties": {
                    "observation": {"type": "string"},
                    "source_ids": {"type": "array", "items": {"type": "string"}},
                    "evidence_scope": {"type": "string", "enum": ["published_discussion", "specific_report_or_study"]}
                }, "required": ["observation", "source_ids", "evidence_scope"], "additionalProperties": False
            }},
            "opportunities": {"type": "array", "maxItems": 5, "items": {
                "type": "object", "properties": {
                    "topic": {"type": "string"},
                    "audience_segment": {"type": "string"},
                    "audience_problem": {"type": "string"},
                    "problem_basis": {"type": "string", "enum": ["directly_supported_by_sources", "reasonable_hypothesis"]},
                    "content_angle": {"type": "string"},
                    "format": {"type": "string"},
                    "funnel_stage": {"type": "string", "enum": ["awareness", "consideration", "conversion", "retention"]},
                    "suggested_cta": {"type": "string"},
                    "service_alignment": {"type": "string"},
                    "source_ids": {"type": "array", "items": {"type": "string"}},
                    "why_it_matters": {"type": "string"},
                    "tool_categories": {"type": "array", "items": {"type": "string"}},
                    "practical_steps": {"type": "array", "items": {"type": "string"}},
                    "success_measure": {"type": "string"}
                },
                "required": ["topic", "audience_segment", "audience_problem", "problem_basis", "content_angle", "format", "funnel_stage", "suggested_cta", "service_alignment", "source_ids", "why_it_matters", "tool_categories", "practical_steps", "success_measure"],
                "additionalProperties": False
            }}
        },
        "required": ["market_observations", "opportunities"], "additionalProperties": False
    }
    prompt = {
        "company": "Eryxion Business Solutions", "website": "https://eryxion.in",
        "services": ["website design", "digital marketing", "Meta ads", "branding", "AI and workflow automation", "business consulting"],
        "target_market": "Indian small-business owners, founders and local service businesses",
        "sources": compact_sources,
        "rules": [
            "Use only supplied source IDs. Never invent a source or claim.",
            "Only verified article text with article_relevance_pass=true and article_relevance_score >= 60 can support an opportunity. Semantic classifications must carry a verbatim article quote; the deterministic fallback is explicitly labelled. RSS titles/snippets are discovery signals, not verified article evidence.",
            "Exclude known aggregators and syndicated surfaces from independent evidence.",
            "Do not infer India relevance from a .in domain; require India signals in the article content.",
            "Prefer two independent sources for corroboration, but do not discard a directly supported fact or useful content angle solely because only one credible source exists.",
            "Treat foundational_evergreen sources as background research, never recent news. Preserve publication date, population, sample design, geography and limitations.",
            "Do not generalise survey findings beyond the population and sampling method stated in the source. Convenience or voluntary samples are indicative, not statistically representative.",
            "Vendor announcements, founder-led product profiles, paid placements and wire-distributed company stories are vendor claims, not independent evidence of market demand or effectiveness.",
            "A single-source opportunity is permitted only when its source is an official, research, or established-media publisher, directly supports the topic, passes article-level relevance, and is clearly labelled single-source with low confidence; never describe it as a trend or corroborated finding.",
            "When multiple sources are used, require the same research theme, a specific topic cluster, and independent registrable publisher domains; generic small-business keyword overlap is insufficient.",
            "Every observation and opportunity must cite source IDs that directly support its specific subject.",
            "Do not combine unrelated sources, product brands, local service businesses, technology vendors, and public programmes merely to increase source count.",
            "For local service-business website topics, the article must discuss a service-provider category AND an online discovery or website mechanism. Product-brand and social-commerce stories do not qualify.",
            "For India-focused recommendations, never present international-only evidence as proof of Indian market behaviour; label international examples and do not target them as India market findings.",
            "Use Public Suffix List registrable publisher domains, not subdomains, mirrors, aggregators, or news.google.com, for independent-source diversity.",
            "Avoid duplicate or near-duplicate opportunities with the same audience problem and content angle.",
            "Audience problems are hypotheses unless the supplied source explicitly documents the problem.",
            "Do not claim a trend, widespread behaviour, market size, demand, results or causation from a few articles.",
            "Create practical, specific educational content aligned to at least one Eryxion service.",
             "Avoid broad topics such as 'digitalisation for Indian MSMEs'. Name a concrete operational or customer-acquisition problem supported by the source.",
             "For each opportunity provide 2-4 practical steps, one or more tool categories (not necessarily brand names), and a measurable success indicator. Do not invent study findings; label implementation suggestions as recommendations.",
             "If evidence supports only a broad theme and not a concrete problem or useful implementation, return no opportunity rather than padding the report.",
            "Do not recommend generic agency promotion; propose a useful post angle, audience, format and CTA.",
            "Return 3-5 opportunities only when evidence supports them; otherwise return fewer."
        ]
    }
    try:
        response = requests.post(
            f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{MODEL}",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json={"messages": [
                {"role": "system", "content": "You are a conservative research analyst. Separate source evidence from hypotheses. Be precise about what each source actually says. Return only schema-compliant JSON."},
                {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)}
            ], "response_format": {"type": "json_schema", "json_schema": schema}, "max_tokens": 3000, "temperature": 0.15},
            timeout=120
        )
        response.raise_for_status()
        payload = response.json()
        if not payload.get("success", True):
            raise RuntimeError(str(payload.get("errors", []))[:300])
        raw = (payload.get("result") or {}).get("response")
        try:
            raw = parse_ai_json(raw)
        except (ValueError, json.JSONDecodeError) as parse_error:
            repair = requests.post(
                f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{MODEL}",
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                json={"messages": [
                    {"role": "system", "content": "Repair malformed JSON only. Return one valid JSON object matching the supplied schema. Do not add facts."},
                    {"role": "user", "content": json.dumps({
                        "schema": schema,
                        "malformed_response": str((payload.get("result") or {}).get("response", ""))[:9000],
                        "error": str(parse_error)[:300],
                    }, ensure_ascii=False)}
                ], "max_tokens": 3000, "temperature": 0},
                timeout=90,
            )
            repair.raise_for_status()
            repair_payload = repair.json()
            if not repair_payload.get("success", True):
                raise ValueError("JSON repair request failed: " + str(repair_payload.get("errors", []))[:250])
            raw = parse_ai_json((repair_payload.get("result") or {}).get("response"))
        if set(raw) != {"market_observations", "opportunities"}:
            raise ValueError("Workers AI response does not match the required synthesis schema.")
        if not isinstance(raw.get("market_observations"), list) or not isinstance(raw.get("opportunities"), list):
            raise ValueError("Workers AI synthesis arrays are missing or invalid.")

        opportunities = []
        for item in raw.get("opportunities", []):
            ids = list(dict.fromkeys(str(x) for x in item.get("source_ids", []) if str(x) in source_by_id))
            linked = [source_by_id[x] for x in ids]
            practical_steps = [clean_text(x)[:240] for x in item.get("practical_steps", []) if clean_text(x)]
            tool_categories = [clean_text(x)[:100] for x in item.get("tool_categories", []) if clean_text(x)]
            success_measure = clean_text(item.get("success_measure", ""))[:300]
            if len(practical_steps) < 2 or not tool_categories or not success_measure or len(topic_terms(item.get("topic", ""))) < 3:
                continue
            # Require topical support: at least one linked source must match the opportunity's subject.
            stop_words = {"with", "from", "that", "this", "their", "your", "about", "into", "more", "than", "when", "what", "how", "business", "small", "local", "owners", "customers", "content"}
            subject_terms = set(re.findall(r"[a-z]{4,}", (item.get("topic", "") + " " + item.get("content_angle", "")).lower())) - stop_words
            topic_claim = clean_text(item.get("topic", ""))
            relevant = [
                source for source in linked
                if claim_supports_source(topic_claim, source)
            ]
            relevant = [
                s for s in relevant
                if s.get("verified_article")
                and s.get("article_access") == "verified_article_text"
                and s.get("article_relevance_score", 0) >= MIN_ARTICLE_RELEVANCE
                and not is_aggregator_source(s)
                and s.get("geographic_scope") == "india"
            ]
            # Keep only directly relevant sources. Corroboration is preferred, not
            # a prerequisite for retaining a well-labelled single-source lead.
            corroborated = corroborated_source_cluster(relevant)
            if corroborated:
                relevant = corroborated
                evidence_status = "independently_corroborated"
            else:
                credible_single_sources = [
                    source for source in relevant
                    if source.get("publisher_tier") in MIN_SINGLE_SOURCE_TIER
                ]
                if not credible_single_sources:
                    continue
                relevant = [max(
                    credible_single_sources,
                    key=lambda source: source.get("article_relevance_score", 0)
                )]
                evidence_status = "single_source_only"
            independent_urls = {s.get("resolved_url") for s in relevant if s.get("resolved_url")}
            independent_domains = {canonical_domain(s.get("resolved_url")) for s in relevant if s.get("resolved_url")}
            if not independent_urls or not independent_domains:
                continue
            if evidence_status == "independently_corroborated" and (
                len(independent_urls) < 2 or len(independent_domains) < 2 or not has_independent_evidence(relevant)
            ):
                continue
            # Do not allow unsupported source IDs to inflate confidence.
            ids = [s["source_id"] for s in relevant]
            clean = dict(item)
            clean["source_ids"] = ids
            scopes = {s.get("geographic_scope", "unclear") for s in relevant}
            if "india" not in scopes:
                continue
            clean["problem_basis"] = (
                 "directly_supported_by_sources"
                 if any(claim_supports_source(clean_text(item.get("audience_problem", "")), source) for source in relevant)
                 else "reasonable_hypothesis"
             )
            clean["tool_categories"] = tool_categories
            clean["practical_steps"] = practical_steps
            clean["success_measure"] = success_measure
            clean["evidence_count"] = len(relevant)
            clean["independent_domains"] = len(independent_domains)
            clean["geographic_scope"] = "india"
            clean["evidence_status"] = evidence_status
            clean["confidence"] = confidence_from_evidence(relevant) if evidence_status == "independently_corroborated" else "low"
            clean["evidence_note"] = (
                "Verified article text from one credible publisher; single-source lead, not independently corroborated."
                if evidence_status == "single_source_only"
                else "Verified article text from at least two independent India-relevant publisher domains."
            )
            opportunities.append(clean)

        unique_opportunities = []
        seen_topics = set()
        for item in opportunities:
            key = re.sub(r"[^a-z0-9]+", " ", item.get("topic", "").lower()).strip()
            terms = set(re.findall(r"[a-z]{4,}", item.get("content_angle", "").lower()))
            duplicate = key in seen_topics
            if not duplicate:
                for prior in unique_opportunities:
                    prior_terms = set(re.findall(r"[a-z]{4,}", prior.get("content_angle", "").lower()))
                    if len(terms & prior_terms) / max(1, len(terms | prior_terms)) >= 0.65:
                        duplicate = True
                        break
            if not duplicate:
                seen_topics.add(key)
                unique_opportunities.append(item)
        opportunities = unique_opportunities

        observations = []
        rejected_observations = []
        for obs in raw.get("market_observations", [])[:8]:
            observation = clean_text(obs.get("observation", ""))[:400]
            candidate_ids = list(dict.fromkeys(str(x) for x in obs.get("source_ids", []) if str(x) in source_by_id))
            validation = validate_market_observation(observation, [source_by_id[source_id] for source_id in candidate_ids])
            if not validation["passes"]:
                rejected_observations.append({
                    "observation": observation,
                    "candidate_source_ids": candidate_ids,
                    "supported_source_ids": [source["source_id"] for source in validation["supported_sources"]],
                    "rejection_reason": validation["failure_reason"],
                    "claim_geographic_scope": validation["claim_geographic_scope"],
                    "evidence_status": validation.get("evidence_status", "unsupported"),
                    "independent_domain_count": validation.get("independent_domain_count", 0),
                })
                continue
            supported = validation["supported_sources"]
            observations.append({
                "observation": observation,
                "source_ids": [source["source_id"] for source in supported],
                "evidence_scope": validation["evidence_status"],
                "independent_domain_count": validation["independent_domain_count"],
                "evidence_note": ("Directly supported by one verified publisher article; not independently corroborated." if validation["evidence_status"] == "single_source_only" else "Directly supported by multiple independent publisher domains.")
            })
        return {
            "agent_version": "3.11",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "status": "cloudflare_workers_ai",
            "model": MODEL,
            "research_window_days": MAX_AGE_DAYS,
            "source_count": len(sources),
            "research_diagnostics": dict(COLLECTION_DIAGNOSTICS),
            "rejected_sources": COLLECTION_DIAGNOSTICS.get("rejected_sources", []),
            "sources": sources,
            "filtered_source_count": len(sources),
            "market_observations": observations,
            "rejected_observations": rejected_observations,
            "opportunities": opportunities[:5],
            "limitations": [
                "Google News RSS is a discovery feed, not a representative market survey.",
                "Public-page extraction is best-effort; inaccessible pages are labelled RSS-snippet-only.",
                "Semantic theme matching uses Workers AI with a verbatim evidence-quote check; deterministic concept groups are the labelled fallback. Article verification, topical relevance, geography and publisher credibility remain separate dimensions.",
                "Discovery relevance is a ranking signal only; article-level verification and semantic relevance decide whether an article can support research.",
                "Market observations preserve directly supported single-source facts with an explicit single_source_only label; independently_corroborated is reserved for support from multiple independent publisher domains. Numeric claims require exact numeric agreement, India-specific claim geography and sentence-level support.",
                "Numbered best/top/ways/tools/ideas listicles are excluded from primary evidence; AI/workflow automation requires SME context, a concrete workflow/process and an explicit automation mechanism, not a generic mention of AI.",
                "Confidence is assigned by transparent source-count, domain-diversity and relevance rules; it is not a prediction of content performance.",
                "Audience problems marked as hypotheses are not verified customer research.",
                "A human must open and review cited sources before using any idea."
            ]
        }
    except Exception as exc:
        print(f"RESEARCH WARNING: AI synthesis failed: {str(exc)[:350]}")
        return fallback_report(sources, f"AI synthesis unavailable: {str(exc)[:250]}", "ai_unavailable")

def write_reports(report):
    os.makedirs("reports", exist_ok=True)
    with open(OUTPUT_JSON, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    lines = [
        f"# Eryxion Weekly Content Research — v{report.get('agent_version', '3.11')}", "",
        f"- Generated: {report.get('generated_at', 'unknown')}",
        f"- Status: {report.get('status', 'unknown')}",
        f"- Recent-news window: last {report.get('research_window_days', MAX_AGE_DAYS)} days",
        f"- Foundational evergreen sources selected: {report.get('research_diagnostics', {}).get('evergreen_selected_count', 0)}",
        f"- Relevant public sources retained: {report.get('source_count', 0)}", "",
        "> Research proposals only. Nothing is added to the publishing queue or published automatically.", "",
        "> Publishing cadence is fixed at exactly 3 posts per week. Research ideas never add posts or change the schedule.", "",
        "## Market observations", ""
    ]
    for obs in report.get("market_observations", []):
        lines.append(f"- {obs.get('observation', '')} (Evidence scope: {obs.get('evidence_scope', 'not specified')}; sources: {', '.join(obs.get('source_ids', []))})")
    if not report.get("market_observations"):
        lines.append("- No source-linked observations available.")
    if report.get("rejected_observations"):
        lines += ["", "### Rejected market observations", ""]
        for rejected in report.get("rejected_observations", []):
            lines.append(
                f"- {rejected.get('observation', '')} — {rejected.get('rejection_reason', 'rejected')}; "
                f"claim geography: {rejected.get('claim_geographic_scope', 'unclear')}; "
                f"candidate sources: {', '.join(rejected.get('candidate_source_ids', []))}; "
                f"directly supporting sources: {', '.join(rejected.get('supported_source_ids', []))}"
            )
    lines += ["", "## Proposed content opportunities", ""]
    for i, item in enumerate(report.get("opportunities", []), 1):
        lines += [
            f"### {i}. {item.get('topic', 'Untitled')}",
            f"- Audience segment: {item.get('audience_segment', '')}",
            f"- Audience problem: {item.get('audience_problem', '')}",
            f"- Problem basis: {item.get('problem_basis', 'not assessed')}",
            f"- Content angle: {item.get('content_angle', '')}",
            f"- Practical tool categories: {', '.join(item.get('tool_categories', []))}",
            f"- Practical steps: {'; '.join(item.get('practical_steps', []))}",
            f"- Success measure: {item.get('success_measure', '')}",
            f"- Suggested format: {item.get('format', '')}",
            f"- Funnel stage: {item.get('funnel_stage', '')}",
            f"- Eryxion service alignment: {item.get('service_alignment', '')}",
            f"- Suggested CTA: {item.get('suggested_cta', '')}",
            f"- Evidence confidence: {item.get('confidence', 'not assessed')} (sources: {item.get('evidence_count', 0)}; independent domains: {item.get('independent_domains', 0)})",
            f"- Evidence basis: {item.get('evidence_note', '')}",
            f"- Geographic relevance: {item.get('geographic_scope', 'unclear')}",
            f"- Why it matters: {item.get('why_it_matters', '')}",
            f"- Sources: {', '.join(item.get('source_ids', []))}", ""
        ]
    lines += ["## Source register", ""]
    for source in report.get("sources", []):
        lines.append(f"- **{source['source_id']} — {source['title']}** ({source.get('publisher') or 'Publisher unavailable'}, {source.get('published_at', '')})")
        lines.append(f"  - Publisher tier: {source.get('publisher_tier', 'unassessed')} (heuristic)")
        lines.append(f"  - Source class: {source.get('source_age_classification', 'recent_discovery')}")
        lines.append(f"  - Source quality: {source.get('source_quality', 'unassessed')}")
        lines.append(f"  - Discovery score: {source.get('relevance_score', 0)}/100; research theme: {source.get('research_theme', '')}")
        lines.append(f"  - Article theme score: {source.get('article_relevance_score', 0)}/100; matched concepts: {', '.join(source.get('article_relevance_groups_matched', []))}")
        lines.append(f"  - Subject classification: {source.get('article_subject_type', 'unclear')}")
        lines.append(f"  - Relevance method: {source.get('article_relevance_method', 'unknown')}")
        if source.get("article_relevance_reason"):
            lines.append(f"  - Relevance rationale: {source.get('article_relevance_reason')}")
        if source.get("article_relevance_evidence_quote"):
            lines.append(f"  - Verbatim relevance evidence: “{source.get('article_relevance_evidence_quote')}”")
        lines.append(f"  - Evidence access: {source.get('article_access', 'RSS title/snippet only')}")
        lines.append(f"  - Article verification: {source.get('verification_status', 'not attempted')}")
        if source.get("methodology"):
            lines.append(f"  - Structured methodology: {json.dumps(source.get('methodology'), ensure_ascii=False)}")
        lines.append(f"  - Publisher link: {source.get('publisher_url') or 'not supplied in RSS metadata'}")
        lines.append(f"  - Article link: {source.get('resolved_url') or source['url']}")
        excerpt = source.get("article_excerpt") or source.get("article_description") or source.get("snippet", "")
        if excerpt:
            lines.append(f"  - Evidence excerpt: {excerpt[:1200]}")
    lines += ["", "## Research diagnostics", ""]
    diagnostics = report.get("research_diagnostics", {})
    lines.append(f"- RSS feed items returned across queries: {diagnostics.get('feed_items_returned', 0)}")
    lines.append(f"- Recent feed items before ranking: {diagnostics.get('recent_feed_items', 0)}")
    lines.append(f"- Unique recent discovery candidates: {diagnostics.get('candidate_count', 0)}")
    lines.append(f"- Recent-news candidates selected: {diagnostics.get('recent_selected_count', 0)}")
    lines.append(f"- Evergreen primary sources selected: {diagnostics.get('evergreen_selected_count', 0)}")
    lines.append(f"- Candidates selected for article verification: {diagnostics.get('selected_count', 0)}")
    lines.append(f"- Candidates omitted by research budget: {diagnostics.get('prefilter_discarded_count', 0)}")
    lines.append(f"- Publisher articles successfully verified: {diagnostics.get('verified_article_count', 0)}")
    lines.append(f"- Recent-news articles retained: {diagnostics.get('recent_retained_count', 0)}")
    lines.append(f"- Foundational evergreen reports retained: {diagnostics.get('evergreen_retained_count', 0)}")
    lines.append(f"- Semantic relevance assessments returned: {diagnostics.get('classifier_assessment_count', 0)}")
    lines.append(f"- Articles retained after verification and theme checks: {diagnostics.get('retained_count', report.get('source_count', 0))}")
    lines.append(f"- Rejection counts: {json.dumps(diagnostics.get('filter_counts', {}), ensure_ascii=False)}")
    if diagnostics.get("query_variant_count") is not None:
        lines.append(f"- Targeted query variants executed: {diagnostics.get('query_variant_count')}")
    lines.append(f"- Article relevance classifier: {diagnostics.get('classifier_status', 'unknown')}")
    if report.get("rejected_sources"):
        lines += ["", "### Rejected candidates (diagnostic only)", ""]
        for rejected in report.get("rejected_sources", [])[:20]:
            lines.append(f"- {rejected.get('source_id')} — {rejected.get('title', 'Untitled')} ({rejected.get('publisher', 'unknown publisher')}): {rejected.get('filter_status')} | {rejected.get('verification_status', rejected.get('article_relevance_reason', ''))}")
    if diagnostics.get("query_diagnostics"):
        lines += ["", "### Per-query discovery diagnostics", ""]
        for item in diagnostics["query_diagnostics"]:
            lines.append(
                f"- {item['theme_id']} / query {item['variant']}: "
                f"{item['feed_items_returned']} returned, {item['recent_items']} recent, "
                f"{item['ranked_candidates']} selected for theme ranking; "
                f"top discovery score {item['top_discovery_score']}"
            )
    if diagnostics.get("feed_errors"):
        lines.append(f"- Feed errors: {'; '.join(diagnostics.get('feed_errors', []))}")
    lines += ["", "## Limitations", ""]
    lines.extend([f"- {x}" for x in report.get("limitations", [])])
    with open(OUTPUT_MD, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

def main():
    sources = collect_sources()
    report = analyse(sources)
    write_reports(report)
    print(f"CONTENT RESEARCH V3.11: status={report['status']}; relevant_sources={len(sources)}; opportunities={len(report.get('opportunities', []))}")

if __name__ == "__main__":
    main()
