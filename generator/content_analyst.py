"""AI performance analyst for Eryxion's weekly content intelligence.

Reads reports/weekly_content_intelligence.json and queue.json, then writes
recommendations for human review. It never edits the queue or publishes posts.
"""
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
REPORT_PATH = ROOT / "reports/weekly_content_intelligence.json"
QUEUE_PATH = ROOT / "content/queue.json"
OUT_JSON = ROOT / "reports/ai_content_recommendations.json"
OUT_MD = ROOT / "reports/ai_content_recommendations.md"
MODEL = "@cf/meta/llama-3.1-8b-instruct"


def fallback_analysis(data, queue):
    summary = data.get("summary", {})
    measured = summary.get("measured_posts", 0)
    published = summary.get("published_posts", 0)
    total = summary.get("queue_posts", 0)
    if measured == 0:
        evidence = (
            f"No published posts returned usable Instagram Insights ({published} published, "
            f"{measured} measured). Performance ranking, best category, best posting time, "
            "and engagement trends cannot be determined."
        )
        actions = [
            "Refresh the expired Meta Page access token and rerun the weekly report.",
            "Keep collecting post-level Insights for at least 3–5 published posts before comparing performance.",
            "Review the pending posts for audience relevance, clarity, useful value and a specific call to action.",
        ]
    else:
        evidence = (
            f"{measured} of {published} published posts returned usable Instagram Insights. "
            "Treat any early patterns as directional until the sample grows."
        )
        actions = [
            "Continue collecting comparable post-level Insights before changing the content mix.",
            "Review reach alongside saves, shares, comments and profile actions.",
            "Keep all suggested changes in review until a human approves them.",
        ]
    return {
        "analysis_status": "fallback_no_ai",
        "model": "",
        "evidence_summary": evidence,
        "what_is_working": ["The queue contains a mix of service and business-education categories."],
        "risks_and_gaps": [
            "Performance conclusions are limited by the current Insights sample.",
            "The current report does not measure leads, enquiries or sales."
        ],
        "recommendations": actions,
        "experiments_for_next_week": [
            "Test one educational problem/solution post and one service-explainer post, then compare their measured saves, shares and reach when available."
        ],
        "human_review_required": True,
    }


def call_analyst(data, queue):
    account_id = os.environ.get("CLOUDFLARE_ACCOUNT_ID")
    token = os.environ.get("CLOUDFLARE_API_TOKEN")
    if not account_id or not token:
        raise RuntimeError("Cloudflare Workers AI credentials are missing.")

    summary = data.get("summary", {})
    measured = int(summary.get("measured_posts", 0))
    prompt_data = {
        "report_summary": summary,
        "observations": data.get("observations", []),
        "published_post_data": data.get("posts", []),
        "queue_posts": [
            {
                "post_id": p.get("post_id"),
                "category": p.get("category"),
                "headline": p.get("headline"),
                "campaign_theme": p.get("campaign_theme"),
                "strategic_angle": p.get("strategic_angle"),
                "target_audience": p.get("target_audience"),
                "funnel_stage": p.get("funnel_stage"),
                "approval_status": p.get("approval_status"),
                "scheduled_at": p.get("scheduled_at"),
            }
            for p in queue.get("posts", [])
        ],
        "hard_evidence_rule": (
            "There are zero usable performance records. Do not claim that any category, post, "
            "format or time performs better. You may analyse only the queue's content mix and "
            "strategy metadata. Explicitly state that performance-based learning is blocked "
            "until Meta Insights access is restored."
            if measured == 0 else
            "Use only supplied numeric metrics for performance observations. Do not infer leads, "
            "sales, conversions or causality from engagement metrics."
        ),
    }
    schema = {
        "type": "object",
        "properties": {
            "evidence_summary": {"type": "string"},
            "what_is_working": {"type": "array", "items": {"type": "string"}},
            "risks_and_gaps": {"type": "array", "items": {"type": "string"}},
            "recommendations": {"type": "array", "items": {"type": "string"}},
            "experiments_for_next_week": {"type": "array", "items": {"type": "string"}},
        },
        "required": [
            "evidence_summary", "what_is_working", "risks_and_gaps",
            "recommendations", "experiments_for_next_week"
        ],
        "additionalProperties": False,
    }
    response = requests.post(
        f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{MODEL}",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json={
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are a cautious senior social media performance analyst for Eryxion Business Solutions. "
                        "Analyse only the supplied report and queue. Separate measured facts from hypotheses. "
                        "Never invent metrics, trends, results, customer outcomes or causal explanations. "
                        "When sample size is inadequate, say so directly and focus on data collection and "
                        "content-quality recommendations. Recommend experiments, not automatic changes. "
                        "All output is for a human reviewer; do not approve, schedule or publish content. "
                        "Return only the requested JSON."
                    ),
                },
                {"role": "user", "content": json.dumps(prompt_data, ensure_ascii=False)},
            ],
            "response_format": {"type": "json_schema", "json_schema": schema},
            "max_tokens": 1300,
            "temperature": 0.2,
        },
        timeout=120,
    )
    if not response.ok:
        raise RuntimeError(f"Workers AI HTTP {response.status_code}: {response.text[:400]}")
    payload = response.json()
    if not payload.get("success", True):
        raise RuntimeError(f"Workers AI error: {str(payload.get('errors', []))[:400]}")
    raw = (payload.get("result") or {}).get("response")
    if isinstance(raw, str):
        raw = json.loads(raw)
    if not isinstance(raw, dict):
        raise ValueError("AI analyst returned invalid JSON.")
    for key in schema["required"]:
        if not isinstance(raw.get(key), (str, list)):
            raise ValueError(f"AI analyst omitted valid field: {key}")
    for key in ("what_is_working", "risks_and_gaps", "recommendations", "experiments_for_next_week"):
        if not all(isinstance(x, str) and x.strip() for x in raw[key]):
            raise ValueError(f"AI analyst returned invalid list: {key}")
        raw[key] = raw[key][:5]
    raw["analysis_status"] = "cloudflare_workers_ai"
    raw["model"] = MODEL
    raw["human_review_required"] = True

    # Enforce the zero-sample warning outside the model so it cannot be omitted.
    if measured == 0:
        raw["evidence_summary"] = (
            "NO USABLE PERFORMANCE DATA. " + raw["evidence_summary"].strip()
            + " Performance-based conclusions are not possible until Meta Insights access is restored."
        )
        raw["risks_and_gaps"] = [
            "Meta Insights returned no usable metrics in the source report; refresh the expired Meta access token."
        ] + raw["risks_and_gaps"]
    return raw


def markdown(result, source):
    lines = [
        "# Eryxion — AI Content Performance Analysis",
        "",
        f"**Generated:** {datetime.now(timezone.utc).isoformat()}",
        f"**Analysis source:** {result.get('analysis_status')}",
        f"**Published posts:** {source.get('summary', {}).get('published_posts', 0)}",
        f"**Posts with usable Insights:** {source.get('summary', {}).get('measured_posts', 0)}",
        "",
        "## Evidence summary",
        "",
        result["evidence_summary"],
        "",
    ]
    for title, key in [
        ("What is working", "what_is_working"),
        ("Risks and gaps", "risks_and_gaps"),
        ("Recommendations for review", "recommendations"),
        ("Experiments to consider next week", "experiments_for_next_week"),
    ]:
        lines += [f"## {title}", ""]
        lines.extend(f"- {x}" for x in result[key])
        lines.append("")
    lines += [
        "## Approval boundary",
        "",
        "This is an advisory report only. It does not edit the content queue, rewrite captions, generate images, approve posts, change schedules or publish content.",
        "",
        "**Human review required before acting on any recommendation.**",
        "",
    ]
    return "\n".join(lines)


def main():
    if not REPORT_PATH.exists():
        raise SystemExit("Missing weekly_content_intelligence.json. Run the content intelligence report first.")
    source = json.loads(REPORT_PATH.read_text(encoding="utf-8"))
    queue = json.loads(QUEUE_PATH.read_text(encoding="utf-8"))
    try:
        result = call_analyst(source, queue)
    except Exception as exc:
        print(f"AI analyst unavailable; writing clearly labelled fallback analysis: {exc}")
        result = fallback_analysis(source, queue)
        result["analysis_error"] = str(exc)[:500]

    result["generated_at"] = datetime.now(timezone.utc).isoformat()
    result["source_report"] = "reports/weekly_content_intelligence.json"
    result["source_summary"] = source.get("summary", {})
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    OUT_MD.write_text(markdown(result, source) + "\n", encoding="utf-8")
    print(f"AI content analysis written ({result['analysis_status']}); human review required.")


if __name__ == "__main__":
    main()
