import os
import requests


def main():
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    post_id = os.environ.get("POST_ID", "").strip()
    decision = os.environ.get("DECISION", "").strip().lower()
    if not token or not chat_id:
        print("TELEGRAM: credentials not configured; decision confirmation skipped.")
        return
    if decision not in {"approve", "reject"} or not post_id:
        raise SystemExit("Missing or invalid decision confirmation inputs.")

    word = "approved" if decision == "approve" else "rejected"
    response = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": chat_id, "text": f"Confirmed: {post_id} has been {word} in the Eryxion review queue. Publishing remains on the normal schedule."},
        timeout=30,
    )
    data = response.json()
    if not response.ok or not data.get("ok"):
        raise SystemExit(f"Telegram confirmation failed: {data.get('description', data)}")
    print(f"TELEGRAM: confirmed {word} for {post_id}.")


if __name__ == "__main__":
    main()
