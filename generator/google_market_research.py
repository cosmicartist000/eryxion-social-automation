"""Google-only market intelligence research for Eryxion.

Discovers trends, business developments, customer questions and market signals
through Google Search HTML results and Google's People also ask panel. Search
results are discovery records; publisher articles are fetched and verified
before their text is used as supporting evidence. No alternate search engine,
RSS feed, social-platform scraping or private customer data is used.
"""
import json
import os
import re
import time
import html
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import parse_qs, unquote, urlparse

import sys
from urllib.parse import quote_plus, urljoin

import requests
import content_research as legacy

OUTPUT_JSON = "reports/content_research.json"
OUTPUT_MD = "reports/content_research.md"
AGENT_VERSION = "4.0-google-market-intelligence"
GOOGLE_SEARCH_URL = "https://www.google.com/search"
MAX_RESULTS_PER_QUERY = 10
MAX_ARTICLES_TO_VERIFY = 35
REQUEST_TIMEOUT = 25
REQUEST_DELAY_SECONDS = 1.2
SERPER_URL = "https://google.serper.dev/search"
SERPER_RETRIES = 2
# A run is only trusted if at least this share of queries returned results.
MIN_QUERY_SUCCESS_RATIO = 0.5
# Social/video pages can never be verified as article text and crowd out real publishers.
# Google wraps result links as google.com/goto?url=CAES... ; Serper resolves only the top few and
# says the rest work ~30s after the search. We follow those redirects ourselves, after a delay.
GOTO_SETTLE_SECONDS = 35
GOTO_RESOLVE_DELAY = 0.4
GOTO_MAX_HOPS = 5
MAX_GOTO_PER_QUERY = 6
EXCLUDED_RESULT_DOMAINS = ("instagram.com", "facebook.com", "fb.com", "youtube.com", "youtu.be",
                           "tiktok.com", "twitter.com", "x.com", "pinterest.com")

RESEARCH_AREAS = [
    {"id":"social_media_trends","label":"Social media trends","freshness":"last_30_days",
     "queries":["India Instagram trends for businesses creators brands 2026","Instagram Reels trends small businesses India latest","Meta Ads Instagram advertising updates businesses latest India","social media consumer behaviour trends India small businesses 2026"],
     "services":["Digital marketing","Meta ads","Advertising creatives","Branding"]},
    {"id":"current_affairs","label":"Current affairs affecting businesses","freshness":"last_30_days",
     "queries":["India latest business policy economy consumer news MSME digital business","India latest government announcements affecting small businesses advertising digital services","India technology regulation data privacy AI policy latest business impact"],
     "services":["Business consulting","Digital marketing","AI automation"]},
    {"id":"business_trends","label":"Business and technology trends","freshness":"last_12_months",
     "queries":["India small business trends customer acquisition digital marketing 2026","Indian SMEs AI automation adoption business operations 2026","local service businesses India website online booking WhatsApp customer trends","small business branding website digital presence India trends"],
     "services":["Web design","Digital marketing","AI automation","Branding","Business consulting"]},
    {"id":"customer_demands","label":"Customer demands and questions","freshness":"any",
     "queries":["how do small businesses get more customers online in India","how much should a small business spend on Meta Facebook Instagram ads India","do local service businesses need a website to get customers India","how can businesses automate customer enquiries WhatsApp appointments India","how to choose a digital marketing agency for a small business India"],
     "services":["Digital marketing","Meta ads","Web design","AI automation","Business consulting"]},
    {"id":"market_status","label":"Market status and demand signals","freshness":"last_12_months",
     "queries":["India digital advertising market growth 2026 small business Meta ads","India social media advertising spend market report 2026","India website design demand small businesses local services 2026","India AI automation market small and medium businesses adoption 2026","India digital marketing services demand small businesses competition 2026"],
     "services":["Digital marketing","Meta ads","Web design","AI automation","Business consulting"]},
]

GOOGLE_HOSTS = {"google.com","www.google.com","google.co.in","www.google.co.in"}

def clean_text(value):
    value = html.unescape(re.sub(r"<[^>]+>", " ", value or ""))
    return re.sub(r"\s+", " ", value).strip()

def unwrap_google_url(href):
    href = html.unescape(href or "").strip()
    parsed_href = urlparse(href)
    if href.startswith("/url?") or ((parsed_href.hostname or "").lower() in GOOGLE_HOSTS and parsed_href.path == "/url"):
        query = parse_qs(parsed_href.query)
        href = (query.get("q") or query.get("url") or [""])[0]
    if href.startswith("//"):
        href = "https:" + href
    parsed = urlparse(href)
    if parsed.scheme not in ("http", "https"):
        return ""
    host = (parsed.hostname or "").lower()
    if host in GOOGLE_HOSTS or host.endswith(".google.com") or host.endswith(".google.co.in"):
        return ""
    if host.endswith("gstatic.com") or host.endswith("googleusercontent.com"):
        return ""
    return href

class GoogleResultsParser(HTMLParser):
    """Extract organic result links/snippets and PAA questions from Google HTML."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.results, self.questions = [], []
        self._anchor = None
        self._anchor_depth = 0
        self._snippet_depth = 0
        self._snippet_parts = []
        self._question_depth = 0
        self._result_depth = 0
        self._current_result = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = set((attrs.get("class") or "").split())
        if tag == "div" and ("MjjYud" in classes or "g" in classes):
            if self._current_result is None:
                self._current_result = {"url":"","title":"","snippet":""}
            self._result_depth += 1
        question = attrs.get("data-q") or attrs.get("data-question")
        if question:
            question = clean_text(question)
            if len(question) > 12 and "?" in question:
                self.questions.append(question[:300])
        aria = clean_text(attrs.get("aria-label", ""))
        if aria.lower().startswith(("people also ask","related questions")):
            self._question_depth += 1
        if tag == "a" and attrs.get("href"):
            url = unwrap_google_url(attrs["href"])
            if url and self._anchor is None:
                self._anchor = {"url":url,"parts":[]}
                self._anchor_depth = 1
        elif self._anchor is not None:
            self._anchor_depth += 1
        if tag in ("div","span") and ({"VwiC3b","IsZvec","s3v9rd"} & classes):
            self._snippet_depth += 1
            self._snippet_parts = []

    def handle_endtag(self, tag):
        if self._anchor is not None:
            self._anchor_depth -= 1
            if tag == "a" or self._anchor_depth <= 0:
                title = clean_text(" ".join(self._anchor["parts"]))
                if len(title) >= 8 and self._current_result is not None and not self._current_result.get("url"):
                    self._current_result.update({"url":self._anchor["url"],"title":title[:300]})
                self._anchor = None
                self._anchor_depth = 0
        if tag in ("div","span") and self._snippet_depth:
            self._snippet_depth -= 1
            if self._snippet_depth == 0:
                snippet = clean_text(" ".join(self._snippet_parts))
                if snippet and self._current_result is not None and not self._current_result.get("snippet"):
                    self._current_result["snippet"] = snippet[:900]
                self._snippet_parts = []
        if tag == "div" and self._result_depth:
            self._result_depth -= 1
            if self._result_depth == 0 and self._current_result is not None:
                if self._current_result.get("url"):
                    self.results.append(self._current_result)
                self._current_result = None
        if tag == "div" and self._question_depth:
            self._question_depth -= 1

    def handle_data(self, data):
        if self._anchor is not None:
            self._anchor["parts"].append(data)
        if self._snippet_depth:
            self._snippet_parts.append(data)
        if self._question_depth:
            value = clean_text(data)
            if len(value) > 12 and "?" in value:
                self.questions.append(value[:300])

def parse_google_results(document):
    """Parse organic result anchors and PAA data attributes without relying on CSS layout."""
    document = document or ""
    anchor_pattern = re.compile(
        r"""<a\b[^>]*href=["']([^"']+)["'][^>]*>(.*?)</a>""",
        re.I | re.S,
    )
    results, seen = [], set()
    for href, raw_title in anchor_pattern.findall(document):
        url = unwrap_google_url(href)
        title = clean_text(raw_title)
        if url and len(title) >= 8 and url not in seen:
            seen.add(url)
            results.append({"url": url, "title": title[:300], "snippet": ""})

    snippet_pattern = re.compile(
        r"""<(?:div|span)\b[^>]*class=["'][^"']*(?:VwiC3b|IsZvec|s3v9rd)[^"']*["'][^>]*>(.*?)</(?:div|span)>""",
        re.I | re.S,
    )
    snippets = [clean_text(value)[:900] for value in snippet_pattern.findall(document)]
    for index, snippet in enumerate(snippets):
        if index < len(results) and snippet:
            results[index]["snippet"] = snippet

    question_pattern = re.compile(r"""\bdata-(?:q|question)=["']([^"']+\?)["']""", re.I)
    questions = []
    for raw_question in question_pattern.findall(document):
        question = clean_text(raw_question)
        if len(question) > 12:
            questions.append(question[:300])
    # Some Google layouts expose PAA questions as button/heading text without data-q.
    paa_blocks = re.findall(
        r'<(?:div|span)[^>]*(?:related-question-pair|Cpkphb)[^>]*>(.*?)</(?:div|span)>',
        document, re.I | re.S,
    )
    for block in paa_blocks:
        for candidate in re.findall(r'>([^<>]{12,220}\?)<', block):
            question = clean_text(candidate)
            if question:
                questions.append(question[:300])
    return results, list(dict.fromkeys(q for q in questions if q.endswith("?")))

def google_search(query, freshness):
    # gbv=1 requests Google's simpler text-oriented results layout, which is
    # substantially more stable for this lightweight HTML parser than the
    # JavaScript-heavy default page.
    params = {"q":query,"hl":"en","gl":"in","num":str(MAX_RESULTS_PER_QUERY),"gbv":"1"}
    if freshness == "last_30_days":
        params["tbs"] = "qdr:m"
    elif freshness == "last_12_months":
        params["tbs"] = "qdr:y"
    response = requests.get(
        GOOGLE_SEARCH_URL, params=params, timeout=REQUEST_TIMEOUT,
        headers={"User-Agent":"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
                 "Accept-Language":"en-IN,en;q=0.9"},
    )
    response.raise_for_status()
    lowered = response.text.lower()
    if any(marker in lowered for marker in ("our systems have detected unusual traffic","sorry/index","unusual traffic from your computer network")):
        raise RuntimeError("Google returned an automated-traffic challenge.")
    page_title_match = re.search(r"<title[^>]*>(.*?)</title>", response.text, re.I | re.S)
    page_title = clean_text(page_title_match.group(1)) if page_title_match else ""
    page_markers = {
        "consent_page": any(marker in lowered for marker in ("before you continue to google", "consent.google.com")),
        "captcha_page": any(marker in lowered for marker in ("recaptcha", "unusual traffic", "automated queries")),
        # Google serves this interstitial to non-browser clients: no results, only
        # a "click here if you are not redirected" link to /httpservice/retry/enablejs.
        "javascript_shell": any(marker in lowered for marker in (
            "/httpservice/retry/enablejs", "enablejs?sei=",
            "if you are not redirected within a few seconds", "enable javascript")),
    }
    results, questions = parse_google_results(response.text)
    if not results and any(page_markers.values()):
        raise RuntimeError(f"Google did not return a usable search-results page (title={page_title!r}; markers={page_markers}).")

    # Keep a small, bounded sample of the actual response structure. This is
    # diagnostic evidence for parser failures, not research content.
    anchor_samples = []
    for href, raw_title in re.findall(
        r"""<a\b[^>]*href=["']([^"']+)["'][^>]*>(.*?)</a>""",
        response.text, re.I | re.S,
    )[:8]:
        anchor_samples.append({
            "href": html.unescape(href)[:500],
            "title": clean_text(raw_title)[:180],
        })
    body_preview = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", response.text, flags=re.I | re.S)
    body_preview = clean_text(body_preview)[:900]
    return results, questions, response.url, {
        "response_status": response.status_code,
        "response_bytes": len(response.content),
        "response_title": page_title[:180],
        "response_markers": page_markers,
        "parsed_result_count": len(results),
        "raw_anchor_count": len(re.findall(r"<a\b", response.text, re.I)),
        "anchor_samples": anchor_samples,
        "body_preview": body_preview,
    }

_GOOGLE_HOST_RE = re.compile(r"(^|\.)google\.[a-z.]+$")

def is_google_host(host):
    return bool(_GOOGLE_HOST_RE.search((host or "").lower()))

def is_excluded_domain(host):
    host = (host or "").lower()
    return any(host == d or host.endswith("." + d) for d in EXCLUDED_RESULT_DOMAINS)

def is_goto_link(link):
    parsed = urlparse(link or "")
    return is_google_host(parsed.hostname) and parsed.path == "/goto"

def resolve_goto_url(url, session=None):
    """Follow a google.com/goto redirect by hand. Returns (real_url, reason)."""
    session = session or requests
    current = url
    for _ in range(GOTO_MAX_HOPS):
        try:
            response = session.get(current, allow_redirects=False, timeout=15, headers={
                "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
                "Accept-Language": "en-IN,en;q=0.9"})
        except requests.RequestException as exc:
            return "", f"request_error: {str(exc)[:80]}"
        location = response.headers.get("Location")
        if response.status_code in (301, 302, 303, 307, 308) and location:
            nxt = urljoin(current, location)
            parsed = urlparse(nxt)
            if parsed.scheme not in ("http", "https"):
                return "", "non_http_redirect"
            if is_google_host(parsed.hostname):
                current = nxt  # still inside Google (e.g. google.com -> google.com.hk); keep following
                continue
            return nxt, ""
        return "", f"no_redirect_http_{response.status_code}"
    return "", "too_many_google_hops"

def serper_search(query, freshness):
    """Query Google via the Serper.dev API (real Google results as JSON, incl. People also ask).

    Returns the same tuple shape as google_search(): results, questions, search_url, diagnostics.
    """
    api_key = os.environ.get("SERPER_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("SERPER_API_KEY is not set.")
    # Search operators and date filters make Google drop People also ask, so question-style
    # queries (freshness "any") are sent plain and filtered afterwards.
    exclusions = "" if freshness == "any" else " " + " ".join(f"-site:{d}" for d in ("instagram.com", "facebook.com", "youtube.com"))
    payload = {"q": f"{query}{exclusions}", "gl": "in", "hl": "en", "num": MAX_RESULTS_PER_QUERY}
    if freshness == "last_30_days":
        payload["tbs"] = "qdr:m"
    elif freshness == "last_12_months":
        payload["tbs"] = "qdr:y"
    last_error = None
    for attempt in range(SERPER_RETRIES + 1):
        try:
            response = requests.post(
                SERPER_URL, json=payload, timeout=REQUEST_TIMEOUT,
                headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
            )
            if response.status_code in (401, 403):
                raise RuntimeError(f"Serper rejected the API key (HTTP {response.status_code}).")
            if response.status_code == 429 or response.status_code >= 500:
                last_error = RuntimeError(f"Serper HTTP {response.status_code}")
                time.sleep(2 * (attempt + 1))
                continue
            response.raise_for_status()
            data = response.json()
            break
        except RuntimeError:
            raise
        except (requests.RequestException, ValueError) as exc:
            last_error = exc
            time.sleep(2 * (attempt + 1))
    else:
        raise RuntimeError(f"Serper request failed after retries: {last_error}")

    results, dropped, pending = [], [], []
    organic = data.get("organic") or []
    for index, item in enumerate(organic, 1):
        link = (item.get("link") or "").strip()
        title = clean_text(item.get("title"))
        rank = item.get("position") or index
        if link and is_goto_link(link):
            if title and len(pending) < MAX_GOTO_PER_QUERY:
                pending.append({"goto_url": link, "title": title[:300],
                                "snippet": clean_text(item.get("snippet"))[:900], "rank": rank})
            else:
                dropped.append({"reason": "goto_not_resolved_limit", "link": link[:80], "title": title[:80]})
            continue
        url = unwrap_google_url(link)
        host = (urlparse(url).hostname or "").lower() if url else ""
        reason = ""
        if not url:
            reason = "no_usable_link"
        elif not title:
            reason = "no_title"
        elif is_excluded_domain(host):
            reason = "excluded_social_domain"
        if reason:
            dropped.append({"reason": reason, "link": link[:160], "title": title[:80]})
            continue
        results.append({"url": url, "title": title[:300], "snippet": clean_text(item.get("snippet"))[:900], "rank": rank})
    questions = []
    for item in data.get("peopleAlsoAsk") or []:
        question = clean_text(item.get("question"))
        if len(question) > 12:
            questions.append(question[:300])
    questions = list(dict.fromkeys(questions))
    search_url = f"https://www.google.com/search?q={quote_plus(query)}&gl=in&hl=en"
    return results, questions, search_url, {
        "response_status": response.status_code,
        "response_bytes": len(response.content),
        "response_title": "Serper (Google) JSON",
        "response_markers": {"consent_page": False, "captcha_page": False, "javascript_shell": False},
        "parsed_result_count": len(results),
        "raw_anchor_count": len(organic),
        "organic_count": len(organic),
        "dropped_count": len(dropped),
        "dropped_samples": dropped[:4],
        "goto_pending": pending,
        "goto_pending_count": len(pending),
        "response_keys": sorted(data.keys())[:12],
        "anchor_samples": [],
        "body_preview": "",
    }

def active_provider():
    return "Serper (Google Search API)" if os.environ.get("SERPER_API_KEY", "").strip() else "Google Search HTML (unreliable: blocked for non-browser clients)"

def run_search(query, freshness):
    """Use the Serper API when a key is configured; otherwise fall back to HTML scraping."""
    if os.environ.get("SERPER_API_KEY", "").strip():
        return serper_search(query, freshness)
    return google_search(query, freshness)

SERVICE_TERMS = {
    "Digital marketing":("digital marketing","online marketing","customer acquisition","online visibility","marketing strategy"),
    "Meta ads":("meta ads","facebook ads","instagram ads","paid social","social advertising","cost per lead"),
    "Advertising creatives":("ad creative","advertising creative","creative testing","reels","short-form video","ad design"),
    "Web design":("website","web design","web development","online booking","landing page","local search"),
    "Branding":("branding","brand identity","brand positioning","brand awareness"),
    "AI automation":("ai automation","workflow automation","business automation","generative ai","agentic ai","automate"),
    "Business consulting":("business consulting","business strategy","business growth","business operations","small business"),
}

def service_match(area, title, snippet):
    text = (title + " " + snippet).lower()
    matched = [service for service in area["services"] if any(term in text for term in SERVICE_TERMS.get(service,()))]
    return matched

def add_source(sources, seen, area, query, search_url, rank, result):
    url = result["url"]
    if url in seen:
        return
    host = (urlparse(url).hostname or "").lower().removeprefix("www.")
    title, snippet = clean_text(result.get("title", "")), clean_text(result.get("snippet", ""))
    if not title or not host:
        return
    seen.add(url)
    sources.append({"source_id": f"G{len(sources)+1:03d}", "area_id": area["id"],
                    "research_area": area["label"], "search_query": query, "google_search_url": search_url,
                    "google_rank": rank, "title": title[:300], "publisher": host, "publisher_url": f"https://{host}/",
                    "url": url, "snippet": snippet[:900], "services_relevant": service_match(area, title, snippet),
                    "discovery_source": "google_search_result", "article_verified": False,
                    "article_verification_status": "not_attempted", "article_excerpt": ""})

def collect_google_intelligence():
    """Search Google only; verify relevant publisher articles and retain PAA separately."""
    sources, questions, seen, deferred = [], [], set(), []
    started = time.time()
    diagnostics = {"goto_links_found":0,"goto_resolved":0,"goto_failed":0,"goto_failure_samples":[],"search_provider":active_provider(),"queries_with_results":0,"google_queries_attempted":0,"google_queries_succeeded":0,
                   "google_results_seen":0,"unique_result_urls":0,"people_also_ask_questions":0,
                   "articles_selected_for_verification":0,"articles_verified":0,"google_errors":[],"query_diagnostics":[]}
    for area in RESEARCH_AREAS:
        for query in area["queries"]:
            diagnostics["google_queries_attempted"] += 1
            qdiag = {"area":area["id"],"query":query,"freshness_filter":area["freshness"],"results":0,"paa_questions":0,"status":"not_run"}
            try:
                results, paa, search_url, response_diagnostics = run_search(query, area["freshness"])
                diagnostics["google_queries_succeeded"] += 1
                diagnostics["google_results_seen"] += len(results)
                if results:
                    diagnostics["queries_with_results"] += 1
                qdiag.update({"results":len(results),"paa_questions":len(paa),"status":"ok" if results else "empty_results",
                              "google_search_url":search_url,"response_diagnostics":response_diagnostics})
                for question in paa:
                    questions.append({"question":question,"area_id":area["id"],"area":area["label"],
                                      "search_query":query,"google_search_url":search_url,
                                      "signal_type":"Google People also ask"})
                for position, result in enumerate(results, 1):
                    add_source(sources, seen, area, query, search_url, result.get("rank") or position, result)
                for item in response_diagnostics.pop("goto_pending", []):
                    deferred.append((area, query, search_url, item))
                    diagnostics["goto_links_found"] += 1
            except Exception as exc:
                message = f"{area['id']} / {query}: {str(exc)[:220]}"
                diagnostics["google_errors"].append(message)
                qdiag.update({"status":"error","error":str(exc)[:220]})
            diagnostics["query_diagnostics"].append(qdiag)
            time.sleep(REQUEST_DELAY_SECONDS)

    if deferred:
        # Google only lets /goto links be followed a while after the results page was served.
        remaining = GOTO_SETTLE_SECONDS - (time.time() - started)
        if remaining > 0:
            time.sleep(remaining)
        session = requests.Session()
        for area, query, search_url, item in deferred:
            real_url, reason = resolve_goto_url(item["goto_url"], session)
            host = (urlparse(real_url).hostname or "").lower() if real_url else ""
            if real_url and not is_excluded_domain(host):
                diagnostics["goto_resolved"] += 1
                add_source(sources, seen, area, query, search_url, item["rank"],
                           {"url": real_url, "title": item["title"], "snippet": item["snippet"]})
            elif real_url:
                diagnostics["goto_resolved"] += 1  # resolved, but a social domain we deliberately skip
            else:
                diagnostics["goto_failed"] += 1
                if len(diagnostics["goto_failure_samples"]) < 5:
                    diagnostics["goto_failure_samples"].append(f"{item['title'][:60]}: {reason}")
            time.sleep(GOTO_RESOLVE_DELAY)
        for qd in diagnostics["query_diagnostics"]:
            qd.get("response_diagnostics", {}).pop("goto_pending", None)

    diagnostics["unique_result_urls"] = len(sources)
    diagnostics["people_also_ask_questions"] = len(questions)
    by_area = {}
    for item in sources:
        by_area.setdefault(item["area_id"],[]).append(item)
    selected = []
    for area in RESEARCH_AREAS:
        selected.extend(by_area.get(area["id"],[])[:8])
    selected = selected[:MAX_ARTICLES_TO_VERIFY]
    diagnostics["articles_selected_for_verification"] = len(selected)

    for item in selected:
        try:
            legacy.enrich_article(item)
            item["article_verified"] = bool(item.get("verified_article"))
            item["article_verification_status"] = item.get("verification_status","not_verified")
            item["article_excerpt"] = item.get("article_excerpt","")
            item["resolved_url"] = item.get("resolved_url") or item.get("url")
            quality = legacy.source_quality_assessment(item)
            item["source_quality"] = quality
            if quality.get("excluded"):
                item["article_verified"] = False
                item["article_verification_status"] = "excluded_promotional_or_listicle_source"
            if item["article_verified"]:
                diagnostics["articles_verified"] += 1
        except Exception as exc:
            item["article_verification_status"] = f"verification_error: {str(exc)[:160]}"
        item["geographic_scope"] = legacy.geographic_scope_from_article(item)
        item["publisher_domain"] = legacy.canonical_domain(item.get("resolved_url") or item.get("url"))
    return {
        "agent_version":AGENT_VERSION,"generated_at":datetime.now(timezone.utc).isoformat(),
        "status":("completed" if diagnostics["unique_result_urls"] else
                  "google_results_unavailable" if diagnostics["google_queries_succeeded"] else "google_search_unavailable"),
        "research_method":"Google Search results + Google People also ask + publisher article verification",
        "research_window":{"social_media_trends":"Google Search filtered to last 30 days",
                           "current_affairs":"Google Search filtered to last 30 days",
                           "business_trends":"Google Search filtered to last 12 months",
                           "customer_demands":"Google Search, no date filter (Google hides People also ask on date-filtered searches)",
                           "market_status":"Google Search filtered to last 12 months"},
        "research_areas":[{"id":a["id"],"label":a["label"],"services":a["services"],"query_count":len(a["queries"])} for a in RESEARCH_AREAS],
        "diagnostics":diagnostics,"source_count":len(sources),"verified_article_count":diagnostics["articles_verified"],
        "sources":sources,"people_also_ask":questions,
        "content_research_notes":[
            "Google Search result titles and snippets are discovery signals, not verified article evidence.",
            "Only sources marked article_verified have fetched publisher article text; inaccessible or mismatched pages remain unverified leads.",
            "Google People also ask questions are search-interest clues, not measured customer demand, survey results or proof of purchase intent.",
            "Search ranking is not a measure of source credibility, market size or popularity.",
            "Google may personalise, localise, rate-limit or change result layouts; missing PAA panels or blocked queries are reported, not replaced with another search engine.",
            "Publisher articles are opened only when discovered through Google Search. No independent web discovery, social-platform scraping, private account data or customer records are used.",
            "Research focuses on Eryxion's service categories and the Indian business market; globally relevant platform changes are retained when they affect those services.",
        ],
    }

def write_reports(report):
    os.makedirs("reports",exist_ok=True)
    with open(OUTPUT_JSON,"w",encoding="utf-8") as handle:
        json.dump(report,handle,ensure_ascii=False,indent=2)
    lines = [f"# Eryxion Market & Content Research — {report['agent_version']}","",
             f"- Generated: {report['generated_at']}",f"- Status: {report['status']}",
             f"- Research method: {report['research_method']}",f"- Unique Google Search results: {report['source_count']}",
             f"- Publisher articles verified: {report['verified_article_count']}",
             f"- Google People also ask questions captured: {len(report['people_also_ask'])}","",
             "> Research only. This agent does not create posts, change the queue, approve content or publish anything.","",
             "## Research coverage",""]
    for area in report["research_areas"]:
        lines.append(f"- **{area['label']}** — {area['query_count']} targeted Google queries; services: {', '.join(area['services'])}")
    lines += ["","## Google People also ask — customer question signals",""]
    if report["people_also_ask"]:
        for item in report["people_also_ask"]:
            lines.append(f"- **{item['question']}** — {item['area']} (Google query: '{item['search_query']}'; [Google results]({item['google_search_url']}))")
    else:
        lines.append("- No People also ask questions were exposed in the returned Google pages.")
    lines += ["","## Google Search sources and market signals",""]
    if not report["sources"]:
        lines.append("- No Google Search results were successfully parsed.")
    for area in report["research_areas"]:
        area_sources = [s for s in report["sources"] if s["area_id"] == area["id"]]
        lines += [f"### {area['label']}",""]
        if not area_sources:
            lines.append("- No results retained for this area.")
        for source in area_sources:
            status = "verified article" if source.get("article_verified") else "discovery lead only"
            lines.append(f"- **{source['source_id']} — [{source['title']}]({source.get('resolved_url') or source['url']})**")
            lines.append(f"  - Publisher/domain: {source.get('publisher_domain') or source['publisher']}")
            lines.append(f"  - Google query: '{source['search_query']}'; rank: {source['google_rank']}")
            lines.append(f"  - Research status: {status} — {source.get('article_verification_status','')}")
            lines.append(f"  - Eryxion service fit: {', '.join(source['services_relevant'])}")
            lines.append(f"  - Geography signal: {source.get('geographic_scope','unclear')}")
            excerpt = source.get("article_excerpt") or source.get("snippet")
            if excerpt:
                label = "Verified article excerpt" if source.get("article_verified") else "Google snippet (not verified article text)"
                lines.append(f"  - {label}: {excerpt[:700]}")
    lines += ["","## Google Search diagnostics",""]
    for key in ("google_queries_attempted","google_queries_succeeded","google_results_seen","unique_result_urls",
                "people_also_ask_questions","goto_links_found","goto_resolved","goto_failed","articles_selected_for_verification","articles_verified"):
        lines.append(f"- {key.replace('_',' ').capitalize()}: {report['diagnostics'].get(key,0)}")
    if report["diagnostics"].get("goto_failure_samples"):
        lines += ["", "### Google redirect (/goto) resolution failures", ""]
        lines.extend(f"- {sample}" for sample in report["diagnostics"]["goto_failure_samples"])
    if report["diagnostics"].get("google_errors"):
        lines += ["","### Google Search errors",""]
        lines.extend(f"- {error}" for error in report["diagnostics"]["google_errors"])
    lines += ["","### Per-query retrieval diagnostics",""]
    for item in report["diagnostics"].get("query_diagnostics", []):
        response = item.get("response_diagnostics", {})
        markers = response.get("response_markers", {})
        lines.append(
            f"- **{item.get('area','')} / {item.get('status','')}** — "
            f"{item.get('query','')} — HTTP {response.get('response_status','n/a')}; "
            f"{response.get('response_bytes','n/a')} bytes; "
            f"title: {response.get('response_title','n/a')!r}; "
            f"parsed results: {response.get('parsed_result_count', item.get('results',0))}; "
            f"raw anchors: {response.get('raw_anchor_count','n/a')}; "
            f"markers: {markers}"
        )
        if response.get("dropped_count"):
            lines.append(f"  - Dropped {response['dropped_count']} of {response.get('organic_count')} results: "
                         + "; ".join(f"{d['reason']} ({d['link'][:60]})" for d in response.get("dropped_samples", [])))
        for anchor in response.get("anchor_samples", [])[:4]:
            lines.append(f"  - Anchor sample: {anchor.get('title','')[:120]} — {anchor.get('href','')[:240]}")
        if response.get("body_preview"):
            lines.append(f"  - Response preview: {response['body_preview'][:420]}")
        if item.get("error"):
            lines.append(f"  - Error: {item['error']}")
    lines += ["","## Limitations and interpretation",""]
    lines.extend(f"- {note}" for note in report["content_research_notes"])
    with open(OUTPUT_MD,"w",encoding="utf-8") as handle:
        handle.write("\n".join(lines)+"\n")

def run_is_trustworthy(report):
    """A run only counts if enough queries actually returned results."""
    diag = report["diagnostics"]
    attempted = diag.get("google_queries_attempted", 0)
    return bool(attempted) and diag.get("queries_with_results", 0) / attempted >= MIN_QUERY_SUCCESS_RATIO

def main():
    report = collect_google_intelligence()
    diag = report["diagnostics"]
    print(f"GOOGLE MARKET RESEARCH: provider={diag['search_provider']}; status={report['status']}; "
          f"queries_with_results={diag['queries_with_results']}/{diag['google_queries_attempted']}; "
          f"sources={report['source_count']}; verified={report['verified_article_count']}; paa={len(report['people_also_ask'])}")
    if diag.get("goto_links_found") and not diag.get("goto_resolved"):
        print("WARNING: found Google /goto links but none could be resolved; results are limited to what Serper resolved itself.", file=sys.stderr)
    if not run_is_trustworthy(report):
        # Do not overwrite the last good report with an empty one.
        print("ERROR: too few Google queries returned results; keeping the previous report.", file=sys.stderr)
        for error in diag.get("google_errors", [])[:5]:
            print(f"  - {error}", file=sys.stderr)
        for qd in diag.get("query_diagnostics", [])[:3]:
            markers = qd.get("response_diagnostics", {}).get("response_markers")
            print(f"  - {qd['query']!r}: {qd['status']} markers={markers}", file=sys.stderr)
        if not os.environ.get("SERPER_API_KEY", "").strip():
            print("  Hint: set the SERPER_API_KEY secret; plain HTML scraping of Google is blocked.", file=sys.stderr)
        sys.exit(1)
    write_reports(report)

if __name__ == "__main__":
    main()
