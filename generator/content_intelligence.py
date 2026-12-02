"""Weekly content intelligence report for Eryxion.

Reads the existing queue, optionally fetches Instagram media insights, and writes
an independent report. It never edits queue.json or publishes content.
"""
import json
import os
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
QUEUE_PATH = ROOT / "content/queue.json"
REPORT_DIR = ROOT / "reports"
API_VERSION = os.environ.get("META_GRAPH_API_VERSION") or "v27.0"
TOKEN = os.environ.get("META_PAGE_ACCESS_TOKEN", "")
GRAPH = f"https://graph.facebook.com/{API_VERSION}"
MEDIA_METRICS = ["reach", "likes", "comments", "shares", "saved", "total_interactions"]


def fetch_instagram_insights(media_id):
    """Return metrics or a clear per-post error; never fabricate missing values."""
    if not TOKEN:
        return None, "META_PAGE_ACCESS_TOKEN is not configured."
    try:
        response = requests.get(
            f"{GRAPH}/{media_id}/insights",
            params={"metric": ",".join(MEDIA_METRICS), "access_token": TOKEN},
            timeout=30,
        )
        payload = response.json()
        if not response.ok or payload.get("error"):
            error = payload.get("error", {})
            return None, f"Meta API {response.status_code}: {error.get('message', response.text[:400])}"
        values = {}
        for item in payload.get("data", []):
            name = item.get("name")
            raw = item.get("values", [{}])[0].get("value") if item.get("values") else item.get("value")
            if isinstance(raw, (int, float)):
                values[name] = raw
        return values, None
    except Exception as exc:
        return None, f"Insights request failed: {exc}"


def make_observations(posts, measured):
    observations = []
    if len(measured) < 3:
        observations.append(
            f"Only {len(measured)} published post(s) returned usable Instagram Insights. "
            "There is not enough evidence for reliable category, format, or timing comparisons. "
            "Collect at least 3-5 measured posts before treating a pattern as a performance trend."
        )
        return observations

    by_category = {}
    for item in measured:
        by_category.setdefault(item["category"], []).append(item["metrics"])
    category_totals = []
    for category, rows in by_category.items():
        category_totals.append((category, sum(r.get("total_interactions", 0) for r in rows) / len(rows), len(rows)))
    category_totals.sort(key=lambda x: x[1], reverse=True)
    if len(category_totals) > 1:
        best = category_totals[0]
        observations.append(
            f"{best[0]} currently has the highest average total interactions "
            f"({best[1]:.1f} across {best[2]} measured post(s)); treat this as directional until each category has more posts."
        )
    else:
        observations.append("Measured posts currently cover only one category; category comparisons are not possible.")
    return observations


def build_markdown(report):
    lines = [
        "# Eryxion — Weekly Content Intelligence",
        "",
        f"**Generated:** {report['generated_at']}",
        f"**Published posts in queue:** {report['summary']['published_posts']}",
        f"**Posts with usable Instagram Insights:** {report['summary']['measured_posts']}",
        "",
        "## Performance data",
        "",
        "| Post | Category | Reach | Likes | Comments | Shares | Saves | Total interactions |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for item in report["posts"]:
        m = item.get("metrics") or {}
        def cell(key):
            value = m.get(key)
            return str(value) if value is not None else "—"
        lines.append(
            f"| {item['post_id']} | {item['category']} | {cell('reach')} | {cell('likes')} | "
            f"{cell('comments')} | {cell('shares')} | {cell('saved')} | {cell('total_interactions')} |"
        )
    lines += ["", "## Observations", ""]
    lines.extend(f"- {x}" for x in report["observations"])
    lines += [
        "",
        "## Content mix in the queue",
        "",
        "| Category | Posts |",
        "|---|---:|",
    ]
    lines.extend(f"| {k} | {v} |" for k, v in report["summary"]["queue_categories"].items())
    lines += [
        "",
        "## Recommendations for human review",
        "",
        "- Continue the existing three-post weekly cadence while the measurement baseline is being established.",
        "- Review saves, shares, comments and profile actions alongside reach; do not optimise for likes alone.",
        "- Keep the current approval process: recommendations in this report do not change or approve queue items.",
        "- After at least 3–5 posts have usable Insights, compare categories and funnel stages using measured results.",
        "",
        "## Data limitations",
        "",
        "- Instagram metrics are included only when Meta returns them for the stored media ID.",
        "- A dash means unavailable/not returned, not zero.",
        "- This report does not claim website visits, leads, enquiries, or sales unless those are separately tracked.",
        "- Facebook publishing status is read from the queue; Facebook post Insights are not yet included.",
        "- Queue content and recommendations are not changed by this report.",
        "",
    ]
    return "\n".join(lines)


def main():
    queue = json.loads(QUEUE_PATH.read_text(encoding="utf-8"))
    posts = queue.get("posts", [])
    published = [
        p for p in posts
        if p.get("instagram_status") == "published" and p.get("instagram_media_id")
    ]
    report_posts = []
    measured = []
    for post in published:
        metrics, error = fetch_instagram_insights(post["instagram_media_id"])
        item = {
            "post_id": post.get("post_id", ""),
            "category": post.get("category", "Uncategorised"),
            "headline": post.get("headline", ""),
            "scheduled_at": post.get("scheduled_at", ""),
            "campaign_theme": post.get("campaign_theme", ""),
            "strategic_angle": post.get("strategic_angle", ""),
            "funnel_stage": post.get("funnel_stage", ""),
            "metrics": metrics,
            "insights_error": error,
        }
        report_posts.append(item)
        if metrics is not None:
            measured.append(item)

    categories = Counter(p.get("category", "Uncategorised") for p in posts)
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": "queue.json + Meta Instagram Graph API Insights",
        "summary": {
            "queue_posts": len(posts),
            "published_posts": len(published),
            "measured_posts": len(measured),
            "queue_categories": dict(sorted(categories.items())),
        },
        "posts": report_posts,
        "observations": make_observations(posts, measured),
    }
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    (REPORT_DIR / "weekly_content_intelligence.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (REPORT_DIR / "weekly_content_intelligence.md").write_text(
        build_markdown(report) + "\n", encoding="utf-8"
    )
    print(
        f"Content intelligence report created: {len(published)} published post(s), "
        f"{len(measured)} with usable Insights."
    )
    if len(measured) < 3:
        print("INSUFFICIENT PERFORMANCE SAMPLE: report will avoid claiming performance trends.")


if __name__ == "__main__":
    main()
