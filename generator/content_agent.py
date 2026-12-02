"""Weekly AI marketing strategy and copywriting for Eryxion.

One Workers AI request plans the requested batch. If the API is unavailable or
returns invalid content, the caller receives a deterministic library fallback.
"""
import json
import os
import re
import requests

MODEL = "@cf/meta/llama-3.1-8b-instruct"
ALLOWED_FUNNEL = {"awareness", "consideration", "conversion", "retention"}


def _normalise_post(post, allowed_categories):
    if not isinstance(post, dict):
        raise ValueError("Each planned post must be an object.")

    category = str(post.get("category", "")).strip()
    if category not in allowed_categories:
        raise ValueError(f"Unsupported category: {category}")

    headline = re.sub(r"\s+", " ", str(post.get("headline", "")).strip()).upper()
    subheadline = re.sub(r"\s+", " ", str(post.get("subheadline", "")).strip())
    caption = str(post.get("caption", "")).strip()
    angle = str(post.get("strategic_angle", "")).strip()
    audience = str(post.get("target_audience", "")).strip()
    funnel = str(post.get("funnel_stage", "awareness")).strip().lower()
    rationale = str(post.get("rationale", "")).strip()

    if not 12 <= len(headline) <= 68:
        raise ValueError("Headline must be between 12 and 68 characters.")
    if not 12 <= len(subheadline) <= 110:
        raise ValueError("Subheadline must be between 12 and 110 characters.")
    if not 100 <= len(caption) <= 900:
        raise ValueError("Caption must be between 100 and 900 characters.")
    if not angle or not audience or funnel not in ALLOWED_FUNNEL:
        raise ValueError("Missing strategy angle, target audience, or valid funnel stage.")
    if re.search(r"\b(guaranteed|100% results|number one|no\. ?1|instant riches)\b", caption, re.I):
        raise ValueError("Copy contains an unsupported or misleading claim.")

    raw_tags = post.get("hashtags", [])
    if not isinstance(raw_tags, list):
        raise ValueError("Hashtags must be a list.")
    tags = []
    for item in raw_tags[:8]:
        tag = re.sub(r"[^A-Za-z0-9_]", "", str(item).lstrip("#"))
        if tag:
            tags.append("#" + tag)
    if "#Eryxion" not in tags:
        tags.insert(0, "#Eryxion")
    tags = list(dict.fromkeys(tags))[:8]
    if len(tags) < 4:
        raise ValueError("At least four relevant hashtags are required.")

    return {
        "category": category,
        "headline": headline,
        "subheadline": subheadline,
        "caption": caption,
        "hashtags": tags,
        "strategic_angle": angle[:240],
        "target_audience": audience[:160],
        "funnel_stage": funnel,
        "rationale": rationale[:240],
    }


def _fallback_plan(topic_library, recent_posts, count):
    recent_headlines = {
        str(p.get("headline", "")).strip().casefold()
        for p in recent_posts[-12:]
    }
    recent_categories = [
        str(p.get("category", "")).strip()
        for p in recent_posts[-4:]
    ]
    ranked = sorted(
        enumerate(topic_library),
        key=lambda pair: (
            pair[1]["headline"].strip().casefold() in recent_headlines,
            recent_categories.count(pair[1]["category"]),
            pair[0],
        ),
    )
    result = []
    for _, topic in ranked:
        if len(result) >= count:
            break
        result.append({
            "topic": dict(topic),
            "strategy": {
                "campaign_theme": "Practical digital growth for business owners",
                "strategic_angle": "Explain one practical business improvement without exaggerated promises.",
                "target_audience": "Small business owners and founders",
                "funnel_stage": "awareness",
                "rationale": "Curated fallback topic selected to avoid recent repetition.",
                "content_source": "library_fallback",
                "model": "",
            },
        })
    if len(result) != count:
        raise ValueError("Topic library does not contain enough entries for this schedule.")
    return result, "Curated topic library fallback"


def build_weekly_plan(settings, topic_library, recent_posts, count=3):
    """Return validated topic + strategy records for the next publishing slots."""
    account_id = os.environ.get("CLOUDFLARE_ACCOUNT_ID")
    api_token = os.environ.get("CLOUDFLARE_API_TOKEN")
    categories = sorted({str(t["category"]) for t in topic_library})

    if not account_id or not api_token:
        print("CONTENT AGENT: Cloudflare credentials missing; using curated topic library.")
        return _fallback_plan(topic_library, recent_posts, count)

    schema = {
        "type": "object",
        "properties": {
            "campaign_theme": {"type": "string"},
            "posts": {
                "type": "array",
                "minItems": count,
                "maxItems": count,
                "items": {
                    "type": "object",
                    "properties": {
                        "category": {"type": "string", "enum": categories},
                        "strategic_angle": {"type": "string"},
                        "target_audience": {"type": "string"},
                        "funnel_stage": {"type": "string", "enum": sorted(ALLOWED_FUNNEL)},
                        "headline": {"type": "string"},
                        "subheadline": {"type": "string"},
                        "caption": {"type": "string"},
                        "hashtags": {"type": "array", "items": {"type": "string"}},
                        "rationale": {"type": "string"},
                    },
                    "required": [
                        "category", "strategic_angle", "target_audience", "funnel_stage",
                        "headline", "subheadline", "caption", "hashtags", "rationale"
                    ],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["campaign_theme", "posts"],
        "additionalProperties": False,
    }

    history = [
        {
            "category": p.get("category", ""),
            "headline": p.get("headline", ""),
        }
        for p in recent_posts[-12:]
    ]
    brand_context = {
        "company": settings.get("company_name", "Eryxion Business Solutions"),
        "website": settings.get("website", "https://eryxion.in"),
        "services": categories,
        "brand_voice": "Confident, practical, premium, clear, useful and credible. Avoid hype.",
        "audience": "Indian small and medium business owners, founders and local service businesses.",
    }
    system_prompt = (
        "You are the senior marketing strategist and conversion copywriter for Eryxion Business Solutions. "
        "Create useful organic social content, not generic agency slogans. First choose a coherent weekly "
        "campaign theme, then create the requested number of distinct posts. Each post must teach one useful "
        "idea, address a real business problem, or explain a practical decision. Vary the category, angle and "
        "funnel stage. Avoid repeating recent headlines or near-identical ideas. Do not invent client results, "
        "statistics, testimonials, awards, guarantees, prices, case studies or service capabilities. "
        "Use plain, natural English suitable for Indian business owners. Headlines must be concise and strong; "
        "subheadlines clarify the value. Captions should contain a useful explanation and a natural, low-pressure "
        "CTA to Eryxion. Do not add markdown headings or quote marks. Return only the required structured JSON."
    )
    user_prompt = {
        "brand": brand_context,
        "recent_posts_to_avoid_repeating": history,
        "number_of_posts": count,
        "task": (
            "Create a fresh weekly social content plan. Use only the listed service categories. "
            "Keep each post genuinely distinct. Do not use fabricated statistics or make factual claims "
            "that are not supported by the brief."
        ),
    }

    endpoint = (
        f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{MODEL}"
    )
    try:
        response = requests.post(
            endpoint,
            headers={
                "Authorization": f"Bearer {api_token}",
                "Content-Type": "application/json",
            },
            json={
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": json.dumps(user_prompt, ensure_ascii=False)},
                ],
                "response_format": {
                    "type": "json_schema",
                    "json_schema": schema,
                },
                "max_tokens": 2200,
                "temperature": 0.75,
            },
            timeout=120,
        )
        if not response.ok:
            raise RuntimeError(f"Workers AI returned HTTP {response.status_code}: {response.text[:400]}")
        payload = response.json()
        if not payload.get("success", True):
            raise RuntimeError(f"Workers AI API error: {str(payload.get('errors', []))[:400]}")
        result = payload.get("result") or {}
        raw = result.get("response") if isinstance(result, dict) else None
        if isinstance(raw, str):
            raw = json.loads(raw)
        if not isinstance(raw, dict):
            raise ValueError("Workers AI did not return a JSON object.")
        posts = raw.get("posts")
        if not isinstance(posts, list) or len(posts) != count:
            raise ValueError(f"Expected exactly {count} posts in AI response.")

        campaign_theme = str(raw.get("campaign_theme", "")).strip()
        if not campaign_theme:
            raise ValueError("AI response omitted the campaign theme.")

        plan = []
        seen_headlines = set()
        recent_headlines = {h.casefold() for h in [p["headline"] for p in history]}
        for item in posts:
            clean = _normalise_post(item, set(categories))
            folded = clean["headline"].casefold()
            if folded in seen_headlines or folded in recent_headlines:
                raise ValueError("AI returned a duplicate or recently used headline.")
            seen_headlines.add(folded)
            plan.append({
                "topic": {
                    "category": clean["category"],
                    "headline": clean["headline"],
                    "subheadline": clean["subheadline"],
                    "caption": clean["caption"],
                    "hashtags": clean["hashtags"],
                },
                "strategy": {
                    "campaign_theme": campaign_theme[:180],
                    "strategic_angle": clean["strategic_angle"],
                    "target_audience": clean["target_audience"],
                    "funnel_stage": clean["funnel_stage"],
                    "rationale": clean["rationale"],
                    "content_source": "cloudflare_workers_ai",
                    "model": MODEL,
                },
            })
        print(f"CONTENT AGENT: AI strategy and copy generated for {len(plan)} posts. Theme: {campaign_theme}")
        return plan, campaign_theme

    except Exception as exc:
        print(f"CONTENT AGENT WARNING: {exc}. Falling back to curated topic library.")
        return _fallback_plan(topic_library, recent_posts, count)
