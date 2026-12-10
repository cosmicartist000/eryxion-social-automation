# Eryxion Telegram approval bot

This integration sends each new, quality-passed post to one authorised Telegram chat. The founder can approve or reject it with inline buttons. The buttons submit a GitHub Actions workflow dispatch; the workflow independently checks the Telegram user/chat IDs and the post's current state before changing the queue.

The bot does not publish directly. The existing scheduled publisher remains the only publishing path and continues to require `approval_status == "approved"` and a passed creative QA result.

## 1. Create the Telegram bot

1. In Telegram, open **@BotFather**.
2. Send `/newbot`, follow the prompts, and copy the bot token.
3. Open your new bot and send `/start`.

Do not paste the bot token into GitHub files, issues, or ChatGPT.

## 2. Obtain your Telegram IDs

Use the bot token locally (replace the placeholder; do not share the command or token publicly):

```bash
curl "https://api.telegram.org/bot<YOUR_BOT_TOKEN>/getUpdates"
```

In the latest `/start` update, record:
- `message.from.id` as your Telegram user ID.
- `message.chat.id` as your Telegram chat ID.

For a private one-to-one chat these are normally the same, but configure both values separately.

## 3. Add GitHub Actions secrets

In the repository, open **Settings → Secrets and variables → Actions → New repository secret** and add:

- `TELEGRAM_BOT_TOKEN` — token from BotFather.
- `TELEGRAM_CHAT_ID` — your private chat ID.
- `TELEGRAM_ALLOWED_USER_ID` — your Telegram user ID.
- `TELEGRAM_ALLOWED_CHAT_ID` — your Telegram chat ID.

The notification workflow skips Telegram delivery if the bot token/chat ID are not configured. Generation and publishing remain operational.

## 4. Deploy the Cloudflare Worker

The Worker receives Telegram button callbacks and securely requests the approval workflow. It does not store post content.

From the `telegram/` directory, with Wrangler installed and authenticated:

```bash
npx wrangler deploy
```

Set the Worker secrets (use the same user/chat IDs as above):

```bash
npx wrangler secret put TELEGRAM_BOT_TOKEN
npx wrangler secret put TELEGRAM_WEBHOOK_SECRET
npx wrangler secret put TELEGRAM_ALLOWED_USER_ID
npx wrangler secret put TELEGRAM_ALLOWED_CHAT_ID
npx wrangler secret put GITHUB_DISPATCH_TOKEN
```

For `GITHUB_DISPATCH_TOKEN`, create a fine-grained GitHub token restricted to this repository with **Actions: Read and write** permission. Do not grant Contents write; the GitHub Actions workflow uses its own short-lived `GITHUB_TOKEN` to update the queue.

Create a long random webhook secret containing only letters, numbers, underscores or hyphens. Keep it private.

## 5. Register the Telegram webhook

After deployment, copy the Worker URL (for example, `https://eryxion-telegram-approval.<your-subdomain>.workers.dev`). Register it with Telegram:

```bash
curl -X POST "https://api.telegram.org/bot<YOUR_BOT_TOKEN>/setWebhook" \
  -d "url=https://<YOUR-WORKER-URL>/telegram/webhook" \
  -d "secret_token=<YOUR_WEBHOOK_SECRET>"
```

The webhook URL and secret must match the deployed Worker. Verify the Worker health endpoint at `https://<YOUR-WORKER-URL>/health`.

## 6. Test safely

1. Add the four GitHub Actions secrets above.
2. Deploy the Worker and register its webhook.
3. Run **Actions → Generate weekly content → Run workflow** (or wait for the next Sunday run).
4. Confirm a quality-passed pending post arrives in Telegram with Approve/Reject buttons.
5. Approve one test post and confirm the GitHub Actions workflow updates only that post to `approved`.
6. Reject another test post and confirm it becomes `rejected`.
7. Confirm pending or rejected posts are never published.

## Security and operating rules

- Only the configured Telegram user ID and private chat ID can make decisions.
- The webhook validates Telegram's secret-token header.
- The GitHub workflow re-checks both IDs, creative QA, publication status and the current approval state.
- A decision is accepted only while the post is `pending_review`; repeated same decisions are harmless and conflicting decisions are blocked.
- Approval only changes the review state. It does not publish immediately.
- The existing Monday/Wednesday/Friday publisher schedule and three-post weekly generation cadence are unchanged.
- Never put bot tokens, webhook secrets or GitHub tokens in repository files.
