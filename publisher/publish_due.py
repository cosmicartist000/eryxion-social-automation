import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
import requests

ROOT = Path(__file__).resolve().parents[1]
QUEUE_PATH = ROOT / "content/queue.json"
API_VERSION = os.environ.get("META_GRAPH_API_VERSION", "v27.0")
BASE = f"https://graph.facebook.com/{API_VERSION}"
IG_TOKEN = os.environ.get("META_IG_ACCESS_TOKEN", "")
PAGE_TOKEN = os.environ.get("META_PAGE_ACCESS_TOKEN", "")
PAGE_ID = os.environ.get("META_PAGE_ID", "")
IG_ID = os.environ.get("META_IG_USER_ID", "")

def post_form(url, data):
    response = requests.post(url, data=data, timeout=60)
    try:
        payload = response.json()
    except Exception:
        raise RuntimeError(f"Meta returned HTTP {response.status_code}: {response.text[:500]}")
    if not response.ok or "error" in payload:
        raise RuntimeError(f"Meta API error HTTP {response.status_code}: {payload}")
    return payload

def publish_instagram(image_url, caption):
    # Step 1: create an image media container.
    container = post_form(f"{BASE}/{IG_ID}/media", {
        "image_url": image_url,
        "caption": caption,
        "access_token": IG_TOKEN
    })
    creation_id = container.get("id")
    if not creation_id:
        raise RuntimeError(f"Instagram did not return a container ID: {container}")

    # Step 2: wait until the container is ready.
    for _ in range(12):
        r = requests.get(f"{BASE}/{creation_id}", params={
            "fields": "status_code",
            "access_token": IG_TOKEN
        }, timeout=30)
        payload = r.json()
        if not r.ok or "error" in payload:
            raise RuntimeError(f"Instagram container status error: {payload}")
        status = payload.get("status_code")
        if status == "FINISHED":
            break
        if status == "ERROR":
            raise RuntimeError(f"Instagram media processing failed: {payload}")
        time.sleep(5)
    else:
        raise RuntimeError("Instagram media container was not ready after 60 seconds.")

    # Step 3: publish the container.
    result = post_form(f"{BASE}/{IG_ID}/media_publish", {
        "creation_id": creation_id,
        "access_token": IG_TOKEN
    })
    return result.get("id", "")

def publish_facebook(image_url, caption):
    # Page Photos endpoint publishes a single image to the Page using a Page Access Token.
    result = post_form(f"{BASE}/{PAGE_ID}/photos", {
        "url": image_url,
        "caption": caption,
        "published": "true",
        "access_token": PAGE_TOKEN
    })
    return result.get("post_id") or result.get("id", "")

def main():
    missing = [k for k, v in {
        "META_IG_ACCESS_TOKEN": IG_TOKEN,
        "META_PAGE_ACCESS_TOKEN": PAGE_TOKEN,
        "META_PAGE_ID": PAGE_ID,
        "META_IG_USER_ID": IG_ID
    }.items() if not v]
    if missing:
        raise SystemExit("Missing GitHub Actions secrets: " + ", ".join(missing))

    queue = json.loads(QUEUE_PATH.read_text(encoding="utf-8"))
    now = datetime.now(ZoneInfo("Asia/Kolkata"))
    changed = False

    for post in queue.get("posts", []):
        if post.get("approval_status") != "approved":
            continue
        # Hard gate: approval alone cannot bypass automated creative inspection.
        if post.get("qa_status") != "passed":
            post["publishing_status"] = "blocked_quality_check"
            post["last_error"] = "Publishing blocked: creative has not passed automated QA. Regenerate/review the image before approval."
            changed = True
            print(f"Blocked {post.get('post_id')}: QA status is {post.get('qa_status', 'missing')}.")
            continue
        try:
            scheduled = datetime.fromisoformat(post["scheduled_at"])
            if scheduled.tzinfo is None:
                raise ValueError("scheduled_at must include a timezone offset, e.g. +05:30")
            if scheduled > now:
                continue
        except Exception as exc:
            post["last_error"] = f"Invalid scheduled_at: {exc}"
            changed = True
            continue

        image_url = post.get("image_url", "")
        caption = post.get("caption", "")
        if not image_url.startswith("https://"):
            post["last_error"] = "image_url must be a public HTTPS URL."
            changed = True
            continue

        # Publish only platforms still marked pending. Failed attempts require manual review/reset
        # to avoid accidental duplicate posts after an ambiguous network/API response.
        attempted = False
        if post.get("instagram_status", "pending") == "pending":
            attempted = True
            try:
                media_id = publish_instagram(image_url, caption)
                post["instagram_status"] = "published"
                post["instagram_media_id"] = media_id
                post["instagram_error"] = ""
            except Exception as exc:
                post["instagram_status"] = "failed"
                post["instagram_error"] = str(exc)[:1500]
            changed = True

        if post.get("facebook_status", "pending") == "pending":
            attempted = True
            try:
                post_id = publish_facebook(image_url, caption)
                post["facebook_status"] = "published"
                post["facebook_post_id"] = post_id
                post["facebook_error"] = ""
            except Exception as exc:
                post["facebook_status"] = "failed"
                post["facebook_error"] = str(exc)[:1500]
            changed = True

        if attempted:
            post["publish_attempted_at"] = datetime.now(timezone.utc).isoformat()
            changed = True

        if post.get("instagram_status") == "published" and post.get("facebook_status") == "published":
            post["publishing_status"] = "published"
        else:
            post["publishing_status"] = "partial_or_failed"

    if changed:
        QUEUE_PATH.write_text(json.dumps(queue, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("Publishing check completed.")

if __name__ == "__main__":
    main()
