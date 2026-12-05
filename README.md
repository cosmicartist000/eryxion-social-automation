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

## 10. AI content research agent (v3.8)

The content intelligence workflow runs `generator/content_research.py` to discover public articles relevant to Eryxion's Indian small-business audience and services.

Version 3.8 preserves directly supported single-source evidence while reserving the term independently corroborated for claims supported by multiple independent publishers:
- Retains the v3.6 deterministic article gates: model confidence is diagnostic only; acceptance requires semantic relevance, a verbatim article quote, all theme-specific evidence groups, India article scope and source-quality checks.
- Detects explicit US/U.S./USA and respondent-location wording. An Indian edition or an article mentioning India cannot convert a US-only survey result into Indian market evidence; mixed-geography article evidence is rejected from India-only research.
- Validates every market-observation source against the actual claim at sentence level. Numeric claims require the exact same numeric value in each supporting source; a second article that merely discusses AI or small businesses cannot corroborate a statistic.
- Keeps a directly supported fact when one verified article supports it, but labels it `single_source_only`; it is never described as independently corroborated. A claim supported by multiple independent registrable publisher domains is labelled `independently_corroborated`. Unsupported claims are rejected with `no_direct_claim_level_support`, distinct from single-source evidence.
- Excludes numbered best/top/ways/tips/tools/ideas listicles from primary evidence, including headlines such as “15 Best AI Tools” and “15 Ways to Start”.
- Requires practical AI/workflow automation evidence to include SME context, a concrete business workflow/process and an automation mechanism. Generic AI tool roundups and AI startup-idea lists cannot satisfy this theme.
- Allows a clearly labelled single-source content lead only when it is directly supported by a verified article from an official, research, or established-media publisher; it is marked low confidence and not corroborated. Multi-source leads still require independent domains and a same-theme topic cluster.
- Preserves article URL/title/body verification, aggregator and syndication checks, local-service subject/evidence requirements, transparent diagnostics and human review.
- Keeps discovery broad: RSS title/snippet matches rank candidates but do not replace article-level verification and evidence gates. No opportunity is fabricated to fill a quota; zero remains a valid result.

It creates:
- `reports/content_research.md` — readable research brief with evidence notes and source register.
- `reports/content_research.json` — structured source and opportunity data.

Important limitations: Google News RSS is a discovery feed, not a representative market survey. Public-page extraction is best-effort and does not bypass paywalls or access controls. Semantic relevance does not verify factual truth; publisher/source-quality exclusions are transparent heuristics, not a universal credibility ranking. Review each linked source before using an idea.

The discovery queries include targeted searches for primary Indian MSME research, including ICRIER's 2025 annual survey, India SME Forum's 2025 digitalisation survey, and the Government/WEF AI playbook for Indian SMEs. These are discovery targets, not hardcoded findings: each result must still resolve to and pass article-level verification.

This remains a research-only workflow. It does not change topics.json, the publishing queue, captions, images, approval states, schedules or Meta publishing. Eryxion's publishing cadence remains exactly three posts per week; research opportunities are suggestions, not extra posts. A human must review and approve ideas before they are used.
