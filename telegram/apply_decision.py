import json
import os
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
QUEUE_PATH = ROOT / "content/queue.json"


def apply_decision(queue, post_id, decision, user_id, chat_id, allowed_user_id, allowed_chat_id):
    decision = str(decision).strip().lower()
    if decision not in {"approve", "reject"}:
        raise ValueError("DECISION must be approve or reject.")
    if not post_id or not user_id or not chat_id:
        raise ValueError("Missing post or Telegram identity input.")
    if not allowed_user_id or user_id != allowed_user_id:
        raise PermissionError("Telegram user is not authorised.")
    if not allowed_chat_id or chat_id != allowed_chat_id:
        raise PermissionError("Telegram chat is not authorised.")

    post = next((item for item in queue.get("posts", []) if item.get("post_id") == post_id), None)
    if post is None:
        raise ValueError(f"Post {post_id} was not found.")
    if post.get("qa_status") != "passed":
        raise ValueError("Approval blocked: creative QA has not passed.")
    if post.get("instagram_status") == "published" or post.get("facebook_status") == "published":
        raise ValueError("This post has already been published; its approval cannot be changed.")

    target = "approved" if decision == "approve" else "rejected"
    current = post.get("approval_status", "pending_review")
    if current == target:
        return False
    if current != "pending_review":
        raise ValueError(f"Decision blocked: current approval status is {current}.")

    post["approval_status"] = target
    post["approval_channel"] = "telegram"
    post["approved_or_rejected_by_telegram_user_id"] = user_id
    post["approval_decided_at"] = datetime.now(timezone.utc).isoformat()
    post["telegram_notification_status"] = post.get("telegram_notification_status", "sent")
    return True


def main():
    post_id = os.environ.get("POST_ID", "").strip()
    decision = os.environ.get("DECISION", "").strip().lower()
    user_id = os.environ.get("TELEGRAM_USER_ID", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

    queue = json.loads(QUEUE_PATH.read_text(encoding="utf-8"))
    changed = apply_decision(
        queue,
        post_id,
        decision,
        user_id,
        chat_id,
        os.environ.get("TELEGRAM_ALLOWED_USER_ID", "").strip(),
        os.environ.get("TELEGRAM_ALLOWED_CHAT_ID", "").strip(),
    )
    if changed:
        QUEUE_PATH.write_text(json.dumps(queue, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"{post_id}: approval status changed to {'approved' if decision == 'approve' else 'rejected'}.")
    else:
        print(f"{post_id} already has the requested decision; no change required.")


if __name__ == "__main__":
    main()
