import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
QUEUE_PATH = ROOT / "content/queue.json"


def main():
    post_id = os.environ.get("POST_ID", "").strip()
    decision = os.environ.get("DECISION", "").strip().lower()
    user_id = os.environ.get("TELEGRAM_USER_ID", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

    if decision not in {"approve", "reject"}:
        raise SystemExit("DECISION must be approve or reject.")
    if not post_id or not user_id or not chat_id:
        raise SystemExit("Missing post or Telegram identity input.")
    if user_id != os.environ.get("TELEGRAM_ALLOWED_USER_ID", "").strip():
        raise SystemExit("Telegram user is not authorised.")
    if chat_id != os.environ.get("TELEGRAM_ALLOWED_CHAT_ID", "").strip():
        raise SystemExit("Telegram chat is not authorised.")

    queue = json.loads(QUEUE_PATH.read_text(encoding="utf-8"))
    post = next((item for item in queue.get("posts", []) if item.get("post_id") == post_id), None)
    if post is None:
        raise SystemExit(f"Post {post_id} was not found.")
    if post.get("qa_status") != "passed":
        raise SystemExit("Approval blocked: creative QA has not passed.")
    if post.get("instagram_status") == "published" or post.get("facebook_status") == "published":
        raise SystemExit("This post has already been published; its approval cannot be changed.")

    target = "approved" if decision == "approve" else "rejected"
    current = post.get("approval_status", "pending_review")
    if current == target:
        print(f"{post_id} is already {target}; no change required.")
        return
    if current != "pending_review":
        raise SystemExit(f"Decision blocked: current approval status is {current}.")

    post["approval_status"] = target
    post["approval_channel"] = "telegram"
    post["approved_or_rejected_by_telegram_user_id"] = user_id
    post["approval_decided_at"] = datetime.now(timezone.utc).isoformat()
    post["telegram_notification_status"] = post.get("telegram_notification_status", "sent")
    QUEUE_PATH.write_text(json.dumps(queue, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{post_id}: approval status changed to {target}.")


if __name__ == "__main__":
    main()
