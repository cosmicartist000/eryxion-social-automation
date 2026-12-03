# Eryxion Social Automation (starter)

This starter generates three Eryxion-branded 1080x1350 feed creatives per week, stores a review queue in `content/queue.json`, and publishes approved/due posts to Instagram Business and a Facebook Page using Meta Graph API.

## Important visibility warning

This starter is designed for a **public GitHub repository** so GitHub Pages can serve the approved image URLs without another hosting service. The generated images in `docs/media/` and the queue/captions are therefore publicly viewable. Do not put confidential client information, private campaign plans, or credentials in this repository. Never commit access tokens.

## 1. Repository setup

1. Upload this package's files into the root of your existing repository.
2. Upload the original Eryxion logo to `brand/logo.png` (PNG recommended, transparent background preferred).
3. Set the repository default branch to `main`.
4. In **Settings → Actions → General → Workflow permissions**, enable **Read and write permissions**.
5. In **Settings → Pages**, choose **Deploy from a branch**, branch `main`, folder `/docs`, then Save.
6. Confirm the repository is public if you want GitHub Pages on the free plan.

## 2. GitHub Actions secrets

In **Settings → Secrets and variables → Actions**, create:

- `META_PAGE_ACCESS_TOKEN` — Page access token authorised for the connected Page and Instagram account.
- `META_PAGE_ID` — Facebook Page ID.
- `META_IG_USER_ID` — Instagram professional account ID.
- `CLOUDFLARE_ACCOUNT_ID` — Cloudflare account ID used for Workers AI and the existing creative workflow.
- `CLOUDFLARE_API_TOKEN` — Cloudflare API token with Workers AI Read and Edit permissions for text generation and image-generation access used by the repository.

Do not paste tokens into source files, issues, or chat. Use a Page access token obtained through the Meta app's Facebook Login flow. For Instagram publishing, the app must have `instagram_basic`, `instagram_content_publish`, and `pages_read_engagement`. For Page photo publishing, it also needs `pages_manage_posts` and `pages_show_list`, and the token user must have Page content-creation permission.

## 3. Meta setup

Use https://developers.facebook.com/ and create an app. Add the Instagram API / Instagram Platform product and configure Facebook Login for the connected Facebook Page. The Instagram Business account must be linked to the Page.

Use Meta Graph API Explorer to authorise the required permissions, retrieve the Page ID and Page access token, and retrieve the connected Instagram professional account ID. The exact screens may vary by Meta app configuration. If Meta requires app review, business verification, or Page Publishing Authorization, complete those steps before expecting publishing to work.

## 4. First test

1. Open `content/queue.json`.
2. Wait for the Sunday generation workflow, or run **Actions → Generate weekly content → Run workflow**.
3. Open `content/queue.json`, inspect the generated headline/caption and image URL.
4. Change `approval_status` from `pending_review` to `approved` for exactly one test post. Commit the change.
5. Ensure the image URL opens in a private/incognito browser and displays the actual JPG.
6. Run **Actions → Publish approved posts → Run workflow**. The publisher only publishes posts whose `scheduled_at` is due. For an immediate test, change that post's `scheduled_at` to a time in the past, commit, then manually run the workflow.
7. Verify both platforms. The script records each platform's status separately and does not re-publish a platform already marked `published`.

## 5. Weekly schedule

- Sunday 09:00 India time: generate the next three posts.
- Monday, Wednesday, Friday 18:30 India time: check and publish approved posts.

GitHub Actions scheduled runs use UTC and can be delayed. The publisher checks for posts that are due, so a delayed run should publish an overdue approved post on its next execution.

## 6. Approving posts

Edit `content/queue.json` in GitHub's web interface. For a post, change:

```json
"approval_status": "pending_review"
```

to:

```json
"approval_status": "approved"
```

You can edit the caption, hashtags, and scheduled time before approving. To reject a post, set `approval_status` to `rejected`.

## 7. Cost and limitations

- Python image generation uses Pillow; no paid image-generation API is used.
- The weekly strategist/copywriter uses Cloudflare Workers AI (`@cf/meta/llama-3.1-8b-instruct`) to create a campaign theme, distinct post angles, headlines, subheadlines, captions and hashtags. It receives recent queue headlines to reduce repetition and writes strategy metadata into each queue item.
- If Workers AI is unavailable or returns invalid content, the generator logs a warning and falls back to the curated topic library in `generator/topics.json`; check the Actions log for `CONTENT AGENT: AI strategy and copy generated` versus `CONTENT AGENT WARNING`.
- Workers AI usage is subject to Cloudflare account limits and any applicable usage charges. Review the Cloudflare dashboard before increasing generation volume.
- GitHub Actions and Pages have plan/usage limits and availability conditions. Public-repository standard runners and public Pages are the intended no-card setup, but review GitHub's current usage policy.
- Meta API access is subject to Meta permissions, token validity, account eligibility, rate limits, and possible app review.
- This starter publishes single-image feed posts only. It does not publish Stories, Reels, carousels, or Instagram comments/DMs.

## Troubleshooting

- `OAuthException` / permission error: check token, Page role, permissions, app mode and token expiry.
- Instagram says account not found: confirm the Instagram Business account is connected to the Page and `META_IG_USER_ID` is the professional account ID, not the username.
- Image URL fetch fails: verify Pages deployment completed and the image URL returns the JPG without login.
- Nothing publishes: the post must be `approved`, `scheduled_at` must be due, and the platform status must not already be `published`.

## 8. Weekly content intelligence

A separate GitHub Actions workflow runs every Sunday at 10:00 India time and can also be started manually from **Actions → Eryxion content intelligence → Run workflow**.

It creates:
- `reports/weekly_content_intelligence.md` — readable weekly report.
- `reports/weekly_content_intelligence.json` — structured metrics and source data.

The report reads the existing queue and fetches Instagram media Insights for posts marked as published when a media ID is available. It does not modify `content/queue.json`, generate or refresh images, change approvals, or publish posts. Missing metrics are shown as unavailable, not zero. When fewer than three posts return usable Insights, it explicitly avoids claiming performance trends.

The workflow uses the existing `META_PAGE_ACCESS_TOKEN` secret. Meta may require the app/account to have the appropriate Instagram Insights permission (commonly `instagram_manage_insights`) and access level. If Insights access is unavailable, the report still runs and records the API error for diagnosis. Optionally set the repository Actions variable `META_GRAPH_API_VERSION`; otherwise it defaults to `v27.0`.

The first report is expected to have a small sample because the queue currently contains only one published Instagram post with a stored media ID. Treat early recommendations as operational guidance, not statistically reliable performance conclusions.

## 9. AI content performance analyst

The weekly content intelligence workflow also runs `generator/content_analyst.py` after collecting the Meta report. It uses the existing Cloudflare Workers AI secrets and creates:
- `reports/ai_content_recommendations.md` — readable analysis for the founder's review.
- `reports/ai_content_recommendations.json` — structured recommendations.

The analyst reviews available metrics, campaign metadata and the content queue. It separates evidence from hypotheses, recommends experiments, and explicitly blocks performance claims when no usable Insights are available. If Workers AI is unavailable, it writes a clearly labelled fallback report instead.

This is advisory only. It never changes queue items, captions, images, approvals, schedules or publishing status. Human review remains mandatory.

## 10. AI content research agent (v3.5)

The content intelligence workflow runs `generator/content_research.py` to discover public articles relevant to Eryxion's Indian small-business audience and services.

Version 3.4 fixes the research pipeline rather than loosening evidence thresholds:
- Expands each research theme into three concise India-focused discovery queries. RSS title/snippet keyword matches are used only to rank candidates, never to discard them before article verification; up to 12 candidates per theme and 64 overall can proceed to verification. The report distinguishes raw feed volume, recent unique candidates, selected candidates and verified articles.
- Separates discovery screening from article-level relevance. Workers AI semantically classifies verified article text before synthesis. Every accepted classification must include a verbatim evidence quote checked against the fetched article body; unsupported model judgments are rejected. A clearly labelled deterministic concept-group fallback is used if the classifier is unavailable.
- Requires both a local-service-business subject (such as clinics, dental practices, salons, coaching or repair providers) and an online-discovery/website mechanism for local-service website research. Product brands and social-commerce stories are classified separately and rejected from that theme.
- Uses article-focused extraction through Trafilatura, with a conservative paragraph fallback, rather than relying only on the first few HTML paragraph tags.
- Uses a bundled Public Suffix List via tldextract to identify registrable publisher domains correctly, including compound suffixes such as .com.sg, .co.za and .co.in.
- Keeps article verification, semantic topical relevance, business-subject classification, geography and publisher credibility as separate dimensions.
- Classifies the primary article subject using headline and opening context; incidental mentions of products, ecommerce or vendors must not override an MSME/local-service article.
- Treats the AI subject label as an auditable classification rather than a universal relevance gate. Local-service research still requires an independently classified local service provider plus deterministic website/discovery evidence.
- Records the AI relevance label, confidence, AI and deterministic subject types, verbatim-quote validation, quote failure reason, subject conflict, matched/required evidence groups and explicit semantic rejection reasons for every rejected article.
- Includes a larger rejected-article excerpt to make quote and subject decisions easier to audit.
- Requires corroborating articles to match the same research theme and specific topic, and to come from distinct registrable publisher domains.
- Adds per-query feed diagnostics, raw-versus-selected candidate counts, classifier assessment counts, article-level rejection reasons and evidence excerpts. Empty reports distinguish discovery failure, article-verification failure, relevance failure and AI unavailability.
- Keeps the two-independent-source evidence rule. It does not manufacture opportunities to fill a quota; zero remains a valid result.
It creates:
- `reports/content_research.md` — readable research brief with evidence notes and source register.
- `reports/content_research.json` — structured source and opportunity data.

Important limitations: Google News RSS is a discovery feed, not a representative market survey. Public-page extraction is best-effort and does not bypass paywalls or access controls. Semantic relevance uses Workers AI with verbatim quote validation and explicit gate diagnostics; deterministic concept groups are the fallback when the classifier is unavailable. Neither verifies factual truth or publisher credibility. Publisher credibility remains unassessed unless a transparent rule applies. Evidence confidence is not a prediction of post performance. Review each linked source before using an idea.

This remains a research-only workflow. It does not change topics.json, the publishing queue, captions, images, approval states, schedules or Meta publishing. Eryxion's publishing cadence remains exactly three posts per week; research opportunities are suggestions, not extra posts. A human must review and approve ideas before they are used.
