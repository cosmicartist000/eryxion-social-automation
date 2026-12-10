const API = "https://api.telegram.org";

function safeEqual(a, b) {
  if (typeof a !== "string" || typeof b !== "string" || a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

async function telegram(env, method, payload) {
  const response = await fetch(`${API}/bot${env.TELEGRAM_BOT_TOKEN}/${method}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await response.json();
  if (!response.ok || !data.ok) throw new Error(data.description || `Telegram API ${response.status}`);
  return data.result;
}

async function reply(env, chatId, text) {
  return telegram(env, "sendMessage", { chat_id: chatId, text });
}

async function handleCallback(update, env) {
  const callback = update.callback_query;
  const userId = String(callback.from?.id ?? "");
  const chatId = String(callback.message?.chat?.id ?? "");
  const callbackId = callback.id;

  if (userId !== String(env.TELEGRAM_ALLOWED_USER_ID) ||
      chatId !== String(env.TELEGRAM_ALLOWED_CHAT_ID)) {
    await telegram(env, "answerCallbackQuery", {
      callback_query_id: callbackId,
      text: "This approval bot is private.",
      show_alert: true,
    });
    return;
  }

  const match = /^(approve|reject):([A-Za-z0-9_-]{1,40})$/.exec(callback.data || "");
  if (!match) {
    await telegram(env, "answerCallbackQuery", {
      callback_query_id: callbackId,
      text: "Invalid approval action.",
      show_alert: true,
    });
    return;
  }

  const decision = match[1];
  const postId = match[2];
  await telegram(env, "answerCallbackQuery", {
    callback_query_id: callbackId,
    text: decision === "approve" ? "Approval request received." : "Rejection request received.",
  });

  // Keep the target repository explicit so dashboard-based Worker deployments do not
  // silently omit the optional GITHUB_REPOSITORY Wrangler variable.
  const repository = env.GITHUB_REPOSITORY || "cosmicartist000/eryxion-social-automation";
  const endpoint = `https://api.github.com/repos/${repository}/actions/workflows/telegram-approval.yml/dispatches`;
  const dispatch = await fetch(endpoint, {
    method: "POST",
    headers: {
      "authorization": `Bearer ${env.GITHUB_DISPATCH_TOKEN}`,
      "accept": "application/vnd.github+json",
      "x-github-api-version": "2022-11-28",
      "user-agent": "Eryxion-Telegram-Approval-Bot",
      "content-type": "application/json",
    },
    body: JSON.stringify({
      ref: "main",
      inputs: {
        post_id: postId,
        decision,
        telegram_user_id: userId,
        telegram_chat_id: chatId,
      },
    }),
  });

  if (!dispatch.ok) {
    const detail = (await dispatch.text()).slice(0, 500);
    await reply(env, chatId, `Could not submit ${decision} for ${postId}. GitHub returned HTTP ${dispatch.status}. Please retry or review the GitHub Actions log.`);
    throw new Error(`GitHub workflow dispatch failed: HTTP ${dispatch.status}: ${detail}`);
  }

  await reply(env, chatId, `${decision === "approve" ? "Approval" : "Rejection"} submitted for ${postId}. I will confirm after GitHub updates the review queue.`);
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method === "GET" && url.pathname === "/health") {
      return new Response("Eryxion Telegram approval worker is running.", { status: 200 });
    }
    if (request.method !== "POST" || url.pathname !== "/telegram/webhook") {
      return new Response("Not found", { status: 404 });
    }

    const suppliedSecret = request.headers.get("X-Telegram-Bot-Api-Secret-Token") || "";
    const expectedSecret = env.TELEGRAM_WEBHOOK_SECRET || "";
    if (!expectedSecret || !safeEqual(suppliedSecret, expectedSecret)) {
      return new Response("Unauthorized", { status: 401 });
    }

    let update;
    try {
      update = await request.json();
    } catch {
      return new Response("Bad request", { status: 400 });
    }

    try {
      if (update.callback_query) {
        await handleCallback(update, env);
      } else if (update.message?.text?.startsWith("/start")) {
        const userId = String(update.message.from?.id ?? "");
        const chatId = String(update.message.chat?.id ?? "");
        if (userId === String(env.TELEGRAM_ALLOWED_USER_ID) &&
            chatId === String(env.TELEGRAM_ALLOWED_CHAT_ID)) {
          await reply(env, chatId, "Eryxion approval bot connected. New post previews and approval buttons will appear here.");
        } else {
          await reply(env, chatId, "This bot is private and is not authorised for this account.");
        }
      }
      return new Response("ok", { status: 200 });
    } catch (error) {
      return new Response(`Webhook processing failed: ${error.message}`, { status: 500 });
    }
  },
};
