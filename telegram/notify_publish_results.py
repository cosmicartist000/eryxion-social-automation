import json
import os
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
QUEUE_PATH = ROOT / "content/queue.json"


def main():
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("TELEGRAM: credentials not configured; publishing notifications skipped.")
        return

    queue = json.loads(QUEUE_PATH.read_text(encoding="utf-8"))
    notified = 0
    for post in queue.get("posts", []):
        if not post.get("publish_attempted_at") or post.get("telegram_publish_notification_status") == "sent":
            continue
        post_id = post.get("post_id", "Unknown")
        ig = post.get("instagram_status", "pending")
        fb = post.get("facebook_status", "pending")
        lines = [
            "ERYXION PUBLISHING UPDATE",
            f"Post: {post_id}",
            f"Instagram: {ig}",
            f"Facebook: {fb}",
            f"Overall: {post.get('publishing_status', 'unknown')}",
        ]
        if post.get("instagram_error"):
            lines.append(f"Instagram error: {post['instagram_error'][:700]}")
        if post.get("facebook_error"):
            lines.append(f"Facebook error: {post['facebook_error'][:700]}")
        for attempt in post.get("facebook_attempts", []):
            credential = attempt.get("credential", "unknown credential")
            result = attempt.get("result", "unknown result")
            lines.append(f"Facebook attempt ({credential}): {result}")
            if attempt.get("http_status"):
                lines.append(f"  HTTP: {attempt['http_status']}")
            if attempt.get("error"):
                lines.append(f"  Error: {attempt['error'][:500]}")
        if post.get("last_error"):
            lines.append(f"Note: {post['last_error'][:500]}")

        response = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": "\n".join(lines)},
            timeout=30,
        )
        data = response.json()
        if not response.ok or not data.get("ok"):
            post["telegram_publish_notification_status"] = "failed"
            post["telegram_publish_notification_error"] = data.get("description", str(data))[:1000]
            continue
        post["telegram_publish_notification_status"] = "sent"
        post["telegram_publish_notified_at"] = datetime.now(timezone.utc).isoformat()
        notified += 1

    QUEUE_PATH.write_text(json.dumps(queue, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"TELEGRAM: sent {notified} publishing update(s).")


if __name__ == "__main__":
    main()
