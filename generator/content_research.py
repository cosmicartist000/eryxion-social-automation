"""Source-grounded weekly content research for Eryxion.

Collects recent public RSS search results, asks Workers AI to turn them into
reviewable content opportunities, and writes reports only. It never edits the
publishing queue or touches the creative/publishing pipeline.
"""
import json
import os
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote
import requests

MODEL = "@cf/meta/llama-3.1-8b-instruct"
OUTPUT_JSON = "reports/content_research.json"
OUTPUT_MD = "reports/content_research.md"
MAX_AGE_DAYS = 45
SEARCHES = [
    ("small_business_india", '"small businesses" India digital adoption customers online', "Small-business digital adoption and customer acquisition"),
    ("business_automation", 'SME business workflow automation AI operations', "Practical AI and workflow automation for SMEs"),
    ("local_business_presence", 'local businesses website online presence customer trust India', "Web presence and trust for local service businesses"),
    ("digital_advertising", 'small business Meta advertising lead generation measurement', "Paid social advertising and lead-generation practices"),
]

def collect_sources():
    items = []
    cutoff = datetime.now(timezone.utc) - timedelta(days=MAX_AGE_DAYS)
    seen = set()
    for query_id, query, theme in SEARCHES:
        url = "https://news.google.com/rss/search?q=" + quote(query) + "&hl=en-IN&gl=IN&ceid=IN:en"
        try:
            response = requests.get(url, timeout=25, headers={"User-Agent": "EryxionContentResearch/1.0"})
            response.raise_for_status()
            root = ET.fromstring(response.content)
            for node in root.findall("./channel/item"):
                title = (node.findtext("title") or "").strip()
                link = (node.findtext("link") or "").strip()
                description = re.sub(r"<[^>]+>", " ", node.findtext("description") or "")
                description = re.sub(r"\\s+", " ", description).strip()
                pub = (node.findtext("pubDate") or "").strip()
                source_node = node.find("source")
                source = (source_node.text or "").strip() if source_node is not None else ""
                if not title or not link or link in seen:
                    continue
                try:
                    published = parsedate_to_datetime(pub).astimezone(timezone.utc)
                except Exception:
                    continue
                if published < cutoff:
                    continue
                seen.add(link)
                items.append({
                    "source_id": f"S{len(items)+1}",
                    "query_id": query_id,
                    "research_theme": theme,
                    "title": title[:300],
                    "publisher": source[:120],
                    "published_at": published.isoformat(),
                    "url": link,
                    "snippet": description[:700],
                })
                if len(items) >= 24:
                    return items
        except Exception as exc:
            print(f"RESEARCH WARNING: feed {query_id} unavailable: {str(exc)[:220]}")
    return items

def fallback_report(sources, reason):
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "fallback_no_ai" if reason else "no_sources",
        "research_window_days": MAX_AGE_DAYS,
        "source_count": len(sources),
        "sources": sources,
        "opportunities": [],
        "limitations": [
            reason or "No recent RSS items were found in the configured searches.",
            "No content opportunities are promoted without source-grounded AI synthesis.",
            "This report does not use Eryxion customer DMs, lead records, or private analytics.",
        ],
    }

def analyse(sources):
    account = os.environ.get("CLOUDFLARE_ACCOUNT_ID")
    token = os.environ.get("CLOUDFLARE_API_TOKEN")
    if not sources:
        return fallback_report([], "No qualifying recent public RSS sources were collected.")
    if not account or not token:
        return fallback_report(sources, "Cloudflare Workers AI credentials are unavailable.")
    allowed_ids = {s["source_id"] for s in sources}
    schema = {
        "type": "object",
        "properties": {
            "market_observations": {"type": "array", "items": {"type": "string"}},
            "opportunities": {
                "type": "array", "minItems": 3, "maxItems": 6,
                "items": {
                    "type": "object",
                    "properties": {
                        "topic": {"type": "string"},
                        "audience_problem": {"type": "string"},
                        "content_angle": {"type": "string"},
                        "format": {"type": "string"},
                        "funnel_stage": {"type": "string", "enum": ["awareness", "consideration", "conversion", "retention"]},
                        "suggested_cta": {"type": "string"},
                        "source_ids": {"type": "array", "items": {"type": "string"}},
                        "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
                        "why_it_matters": {"type": "string"}
                    },
                    "required": ["topic", "audience_problem", "content_angle", "format", "funnel_stage", "suggested_cta", "source_ids", "confidence", "why_it_matters"],
                    "additionalProperties": False
                }
            }
        },
        "required": ["market_observations", "opportunities"],
        "additionalProperties": False
    }
    prompt = {
        "company": "Eryxion Business Solutions",
        "website": "https://eryxion.in",
        "services": ["website design", "digital marketing", "Meta ads", "branding", "AI and workflow automation", "business consulting"],
        "audience": "Indian small-business owners, founders and local service businesses",
        "sources": sources,
        "task": "Identify useful organic social content opportunities for the next few weeks. Use only source_ids supplied. Each opportunity must reference at least one supplied source. Do not invent statistics, market size, customer behaviour, case studies, results, product features or quotations. Treat article titles/snippets as evidence of published discussion, not proof that a trend is widespread. Keep market observations cautious. Recommend practical educational content, not generic agency promotion. Do not claim a source supports a detail it does not contain."
    }
    try:
        response = requests.post(
            f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{MODEL}",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json={"messages": [
                {"role": "system", "content": "You are a careful research analyst for a small Indian digital business agency. Produce conservative, source-grounded content ideas. Return only schema-compliant JSON. If evidence is thin, say so."},
                {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)}
            ], "response_format": {"type": "json_schema", "json_schema": schema}, "max_tokens": 2600, "temperature": 0.25},
            timeout=120
        )
        response.raise_for_status()
        payload = response.json()
        if not payload.get("success", True):
            raise RuntimeError(str(payload.get("errors", []))[:300])
        raw = (payload.get("result") or {}).get("response")
        if isinstance(raw, str):
            raw = json.loads(raw)
        if not isinstance(raw, dict) or not isinstance(raw.get("opportunities"), list):
            raise ValueError("Workers AI returned an invalid research object.")
        opportunities = []
        for item in raw["opportunities"]:
            ids = [str(x) for x in item.get("source_ids", []) if str(x) in allowed_ids]
            if not ids:
                continue
            clean = dict(item)
            clean["source_ids"] = ids
            opportunities.append(clean)
        if len(opportunities) < 3:
            raise ValueError("Fewer than three source-grounded opportunities passed validation.")
        return {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "status": "cloudflare_workers_ai",
            "model": MODEL,
            "research_window_days": MAX_AGE_DAYS,
            "source_count": len(sources),
            "market_observations": [str(x)[:350] for x in raw.get("market_observations", [])[:8]],
            "sources": sources,
            "opportunities": opportunities[:6],
            "limitations": [
                "Google News RSS search results are a discovery feed, not a representative market survey.",
                "This report does not prove that a topic is trending or that it will perform well for Eryxion.",
                "Ideas are proposals only; a human must review sources, accuracy and brand fit before use."
            ]
        }
    except Exception as exc:
        print(f"RESEARCH WARNING: AI synthesis failed: {str(exc)[:350]}")
        return fallback_report(sources, f"AI synthesis unavailable: {str(exc)[:250]}")

def write_reports(report):
    os.makedirs("reports", exist_ok=True)
    with open(OUTPUT_JSON, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    lines = [
        "# Eryxion Weekly Content Research",
        "",
        f"- Generated: {report.get('generated_at', 'unknown')}",
        f"- Status: {report.get('status', 'unknown')}",
        f"- Research window: last {report.get('research_window_days', MAX_AGE_DAYS)} days",
        f"- Public sources collected: {report.get('source_count', 0)}",
        "",
        "> Research proposals only. Nothing is added to the publishing queue or published automatically.",
        "",
        "## Market observations",
        ""
    ]
    observations = report.get("market_observations", [])
    lines.extend([f"- {x}" for x in observations] or ["- No AI-synthesised observations available."])
    lines += ["", "## Proposed content opportunities", ""]
    for i, item in enumerate(report.get("opportunities", []), 1):
        lines += [
            f"### {i}. {item.get('topic', 'Untitled')}",
            f"- Audience problem: {item.get('audience_problem', '')}",
            f"- Content angle: {item.get('content_angle', '')}",
            f"- Suggested format: {item.get('format', '')}",
            f"- Funnel stage: {item.get('funnel_stage', '')}",
            f"- Suggested CTA: {item.get('suggested_cta', '')}",
            f"- Confidence: {item.get('confidence', 'not assessed')}",
            f"- Why it matters: {item.get('why_it_matters', '')}",
            f"- Sources: {', '.join(item.get('source_ids', []))}",
            ""
        ]
    lines += ["## Source register", ""]
    for source in report.get("sources", []):
        lines.append(f"- **{source['source_id']} — {source['title']}** ({source.get('publisher') or 'Publisher unavailable'}, {source.get('published_at', '')})")
        lines.append(f"  - {source['url']}")
        if source.get("snippet"):
            lines.append(f"  - {source['snippet']}")
    lines += ["", "## Limitations", ""]
    lines.extend([f"- {x}" for x in report.get("limitations", [])])
    with open(OUTPUT_MD, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

def main():
    sources = collect_sources()
    report = analyse(sources)
    write_reports(report)
    print(f"CONTENT RESEARCH: status={report['status']}; sources={len(sources)}; opportunities={len(report.get('opportunities', []))}")

if __name__ == "__main__":
    main()
