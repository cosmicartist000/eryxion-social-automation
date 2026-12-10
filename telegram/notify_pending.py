import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
QUEUE_PATH = ROOT / "content/queue.json"
API = "https://api.telegram.org"


def telegram_call(token, method, payload):
    response = requests.post(
        f"{API}/bot{token}/{method}",
        json=payload,
        timeout=30,
    )
    try:
        data = response.json()
    except ValueError:
        raise RuntimeError(f"Telegram {method} returned HTTP {response.status_code}.")
    if not response.ok or not data.get("ok"):
        raise RuntimeError(f"Telegram {method} failed: {data.get('description', data)}")
    return data["result"]


def main():
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("TELEGRAM: credentials not configured; review notifications skipped.")
        return

    queue = json.loads(QUEUE_PATH.read_text(encoding="utf-8"))
    posts = queue.get("posts", [])
    sent = 0

    for post in posts:
        if post.get("approval_status") != "pending_review":
            continue
        if post.get("qa_status") != "passed":
            print(f"TELEGRAM: not sending {post.get('post_id')}; QA is not passed.")
            continue
        if post.get("telegram_notification_status") == "sent":
            continue
        try:
            scheduled_dt = datetime.fromisoformat(str(post.get("scheduled_at", "")))
            if scheduled_dt.tzinfo is None or scheduled_dt <= datetime.now(scheduled_dt.tzinfo):
                print(f"TELEGRAM: skipping {post.get('post_id')}; its scheduled time is missing or has passed.")
                continue
        except Exception:
            print(f"TELEGRAM: skipping {post.get('post_id')}; scheduled_at is invalid.")
            continue

        post_id = str(post.get("post_id", ""))
        image_url = str(post.get("image_url", ""))
        caption = str(post.get("caption", ""))
        scheduled = str(post.get("scheduled_at", "Not scheduled"))
        text = (
            f"NEW POST READY FOR REVIEW\n"
            f"Post: {post_id}\n"
            f"Topic: {post.get('headline', 'Untitled')}\n"
            f"Category: {post.get('category', 'N/A')}\n"
            f"Platforms: Instagram + Facebook\n"
            f"Scheduled: {scheduled}\n\n"
            f"{caption}"
        )
        keyboard = {
            "inline_keyboard": [[
                {"text": "Approve", "callback_data": f"approve:{post_id}"},
                {"text": "Reject", "callback_data": f"reject:{post_id}"},
            ]]
        }

        try:
            message_payload = {
                "chat_id": chat_id,
                "text": text + (f"\\n\\nCreative: {image_url}" if image_url else ""),
                "reply_markup": keyboard,
                "disable_web_page_preview": False,
            }
            if image_url.startswith("https://") and len(text) <= 1000:
                try:
                    result = telegram_call(token, "sendPhoto", {
                        "chat_id": chat_id,
                        "photo": image_url,
                        "caption": text,
                        "reply_markup": keyboard,
                    })
                except Exception as photo_error:
                    print(f"TELEGRAM: photo preview unavailable for {post_id}; sending text fallback: {photo_error}")
                    result = telegram_call(token, "sendMessage", message_payload)
            elif image_url.startswith("https://"):
                try:
                    telegram_call(token, "sendPhoto", {
                        "chat_id": chat_id,
                        "photo": image_url,
                        "caption": f"POST READY FOR REVIEW\\n{post_id}\\n{post.get('headline', '')}",
                    })
                except Exception as photo_error:
                    print(f"TELEGRAM: photo preview unavailable for {post_id}; sending text fallback: {photo_error}")
                result = telegram_call(token, "sendMessage", message_payload)
            else:
                result = telegram_call(token, "sendMessage", message_payload)

            post["telegram_notification_status"] = "sent"
            post["telegram_message_id"] = result.get("message_id")
            post["telegram_notified_at"] = datetime.now(timezone.utc).isoformat()
            sent += 1
            print(f"TELEGRAM: sent review request for {post_id}.")
        except Exception as exc:
            post["telegram_notification_status"] = "failed"
            post["telegram_notification_error"] = str(exc)[:1000]
            print(f"TELEGRAM: notification failed for {post_id}: {exc}", file=sys.stderr)

    QUEUE_PATH.write_text(json.dumps(queue, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"TELEGRAM: sent {sent} review notification(s).")


if __name__ == "__main__":
    main()
