import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

ROOT = Path(__file__).resolve().parents[1]
QUEUE_PATH = ROOT / "content/queue.json"
API_VERSION = os.environ.get("META_GRAPH_API_VERSION", "v27.0")
BASE = f"https://graph.facebook.com/{API_VERSION}"
IG_TOKEN = os.environ.get("META_IG_ACCESS_TOKEN", "").strip()
PAGE_TOKEN = os.environ.get("META_PAGE_ACCESS_TOKEN", "").strip()
PAGE_ID = os.environ.get("META_PAGE_ID", "").strip()
IG_ID = os.environ.get("META_IG_USER_ID", "").strip()


class MetaPublishError(RuntimeError):
    """Meta returned a definite API response indicating that the request failed."""

    def __init__(self, message, status_code=None, payload=None, attempts=None):
        super().__init__(message)
        self.status_code = status_code
        self.payload = payload or {}
        self.attempts = attempts or []


class MetaPublishUncertain(RuntimeError):
    """The request may have reached Meta; never automatically try another token."""

    def __init__(self, message, attempts=None):
        super().__init__(message)
        self.attempts = attempts or []


def post_form(url, data):
    try:
        response = requests.post(url, data=data, timeout=60)
    except requests.RequestException as exc:
        raise MetaPublishUncertain(
            f"Network/timeout error; Meta may have received the request: {exc}"
        ) from exc

    try:
        payload = response.json()
    except ValueError as exc:
        if response.status_code >= 500:
            raise MetaPublishUncertain(
                f"Meta returned HTTP {response.status_code} without a readable response."
            ) from exc
        raise MetaPublishError(
            f"Meta returned HTTP {response.status_code}: {response.text[:500]}",
            response.status_code,
        ) from exc

    if not response.ok or "error" in payload:
        message = f"Meta API error HTTP {response.status_code}: {payload}"
        if response.status_code >= 500 or response.status_code in (408, 429):
            raise MetaPublishUncertain(
                f"{message}. Do not retry automatically because publication state is uncertain."
            )
        raise MetaPublishError(message, response.status_code, payload)

    return payload


def publish_instagram(image_url, caption):
    container = post_form(f"{BASE}/{IG_ID}/media", {
        "image_url": image_url,
        "caption": caption,
        "access_token": IG_TOKEN
    })
    creation_id = container.get("id")
    if not creation_id:
        raise MetaPublishError(f"Instagram did not return a container ID: {container}")

    for _ in range(12):
        try:
            r = requests.get(f"{BASE}/{creation_id}", params={
                "fields": "status_code",
                "access_token": IG_TOKEN
            }, timeout=30)
            payload = r.json()
        except (requests.RequestException, ValueError) as exc:
            raise MetaPublishUncertain(
                f"Could not verify Instagram media container status: {exc}"
            ) from exc
        if not r.ok or "error" in payload:
            raise MetaPublishError(f"Instagram container status error: {payload}", r.status_code, payload)
        status = payload.get("status_code")
        if status == "FINISHED":
            break
        if status == "ERROR":
            raise MetaPublishError(f"Instagram media processing failed: {payload}")
        time.sleep(5)
    else:
        raise MetaPublishUncertain("Instagram media container was not ready after 60 seconds.")

    result = post_form(f"{BASE}/{IG_ID}/media_publish", {
        "creation_id": creation_id,
        "access_token": IG_TOKEN
    })
    media_id = result.get("id")
    if not media_id:
        raise MetaPublishUncertain(
            f"Instagram publish returned no media ID; verify before retrying: {result}"
        )
    return media_id


def publish_facebook_with_token(image_url, caption, token):
    result = post_form(f"{BASE}/{PAGE_ID}/photos", {
        "url": image_url,
        "caption": caption,
        "published": "true",
        "access_token": token
    })
    post_id = result.get("post_id") or result.get("id")
    if not post_id:
        raise MetaPublishUncertain(
            f"Facebook returned success without a post/photo ID; verify before retrying: {result}"
        )
    return post_id


def publish_facebook(image_url, caption):
    """Try Page token first; use IG token only after a definite 4xx rejection."""
    attempts = []
    if not PAGE_TOKEN:
        raise MetaPublishError("META_PAGE_ACCESS_TOKEN is not configured.")

    try:
        post_id = publish_facebook_with_token(image_url, caption, PAGE_TOKEN)
        attempts.append({"credential": "page_access_token", "result": "published"})
        return post_id, attempts
    except MetaPublishUncertain as exc:
        attempts.append({
            "credential": "page_access_token",
            "result": "uncertain",
            "error": str(exc)[:1200],
        })
        raise MetaPublishUncertain(
            "Facebook Page-token attempt has an uncertain outcome. Fallback suppressed to prevent duplicates. "
            + str(exc), attempts=attempts
        ) from exc
    except MetaPublishError as exc:
        attempts.append({
            "credential": "page_access_token",
            "result": "rejected",
            "http_status": exc.status_code,
            "error": str(exc)[:1200],
        })
        # An explicit 4xx rejection is a definite refusal. Do not retry rate limits,
        # request timeouts, or server errors (those are classified as uncertain above).
        if exc.status_code is None or not (400 <= exc.status_code < 500):
            raise
        if not IG_TOKEN or IG_TOKEN == PAGE_TOKEN:
            raise MetaPublishError(
                f"Facebook Page-token attempt was rejected and no distinct fallback token is available: {exc}",
                exc.status_code,
                exc.payload,
                attempts,
            ) from exc

    try:
        post_id = publish_facebook_with_token(image_url, caption, IG_TOKEN)
        attempts.append({"credential": "ig_access_token_fallback", "result": "published"})
        return post_id, attempts
    except MetaPublishUncertain as exc:
        attempts.append({
            "credential": "ig_access_token_fallback",
            "result": "uncertain",
            "error": str(exc)[:1200],
        })
        raise MetaPublishUncertain(
            "Both Facebook credential attempts did not produce a safely confirmable result. "
            + str(exc), attempts=attempts
        ) from exc
    except MetaPublishError as exc:
        attempts.append({
            "credential": "ig_access_token_fallback",
            "result": "rejected",
            "http_status": exc.status_code,
            "error": str(exc)[:1200],
        })
        raise MetaPublishError(
            f"Facebook Page-token attempt and IG-token fallback both failed. "
            f"Fallback error: {exc}",
            exc.status_code,
            exc.payload,
            attempts,
        ) from exc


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
        if post.get("qa_status") != "passed":
            post["publishing_status"] = "blocked_quality_check"
            post["last_error"] = (
                "Publishing blocked: creative has not passed automated QA. "
                "Regenerate/review the image before approval."
            )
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

        attempted = False
        if post.get("instagram_status", "pending") == "pending":
            attempted = True
            try:
                media_id = publish_instagram(image_url, caption)
                post["instagram_status"] = "published"
                post["instagram_media_id"] = media_id
                post["instagram_error"] = ""
            except MetaPublishUncertain as exc:
                post["instagram_status"] = "uncertain"
                post["instagram_error"] = str(exc)[:1500]
            except Exception as exc:
                post["instagram_status"] = "failed"
                post["instagram_error"] = str(exc)[:1500]
            changed = True

        # Only a never-attempted/pending Facebook post is eligible. Existing failed,
        # uncertain, or published records require manual reconciliation before retry.
        if post.get("facebook_status", "pending") == "pending":
            attempted = True
            post["facebook_attempted_at"] = datetime.now(timezone.utc).isoformat()
            try:
                facebook_id, attempts = publish_facebook(image_url, caption)
                post["facebook_status"] = "published"
                post["facebook_post_id"] = facebook_id
                post["facebook_error"] = ""
                post["facebook_attempts"] = attempts
            except MetaPublishUncertain as exc:
                post["facebook_status"] = "uncertain"
                post["facebook_error"] = str(exc)[:1500]
                post["facebook_attempts"] = getattr(exc, "attempts", [])
            except Exception as exc:
                post["facebook_status"] = "failed"
                post["facebook_error"] = str(exc)[:1500]
                post["facebook_attempts"] = getattr(exc, "attempts", [])
            changed = True

        if attempted:
            post["publish_attempted_at"] = datetime.now(timezone.utc).isoformat()
            # Force a fresh Telegram publishing summary for this attempt.
            post["telegram_publish_notification_status"] = "pending"
            changed = True

        if post.get("instagram_status") == "published" and post.get("facebook_status") == "published":
            post["publishing_status"] = "published"
        elif post.get("facebook_status") == "uncertain" or post.get("instagram_status") == "uncertain":
            post["publishing_status"] = "needs_manual_verification"
        else:
            post["publishing_status"] = "partial_or_failed"

    if changed:
        QUEUE_PATH.write_text(json.dumps(queue, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("Publishing check completed.")


if __name__ == "__main__":
    main()
