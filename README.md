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

## 10. AI content research agent (v3.11)

The content intelligence workflow discovers and verifies public research relevant to Eryxion's Indian small-business audience.

Version 3.11 separates two evidence streams:
- **Recent news:** Google News RSS results from a rolling 45-day window. RSS is discovery only; publisher article text must be retrieved and verified.
- **Foundational evergreen research:** a maintained source registry independent of the 45-day window. It seeds ICRIER's 2025 MSME digitalisation survey, India SME Forum's 2025 META Report Card and the World Economic Forum's 2025 AI Playbook for India's MSMEs. These are not labelled as recent news and must pass article-body, geography and theme checks.
- PDF reports are extracted with pypdf. A registry URL is not evidence unless document text is retrieved and verified. Scanned/image-only PDFs remain unverified.
- Foundational evergreen reports use a separate theme-specific assessment and verbatim theme-linked evidence quote; they are not forced through recent-news classifier thresholds. The WEF AI Playbook is dated August 2025, matching the report cover.
- PDF extraction retains methodology-section pages separately from the opening excerpt so sample design, geography and stated limitations can be extracted from the relevant pages.
- Google News RSS requests retry transient HTTP 429/5xx responses and fall back to Bing News RSS when the primary feed remains unavailable. Per-query diagnostics identify the feed provider.
- Recent-news and evergreen retention counts are reported separately. Zero recent sources is shown transparently rather than hidden by evergreen sources.
- Opportunities must identify a concrete audience problem and include practical steps, tool categories and a measurable success indicator. Generic themes without actionable evidence are discarded.
- Survey claims preserve the study population, geography, sample design and stated limitations. Convenience/voluntary samples are indicative, not statistically representative.
- Vendor announcements, founder-led product profiles, paid placements and wire-distributed company stories are rejected by a deterministic source-quality gate before retention, even when the semantic model marks them relevant. Wire markers are checked across the full extracted text, not only its first 700 characters.
- Numbered listicles include profitable-business-ideas headlines and other numbered roundup formats; these are rejected before synthesis.
- Verified evergreen reports carry structured methodology fields (sample size, population, geography, sampling method and limitations) where the document text explicitly supports extraction. The India SME Forum's voluntary convenience sample is labelled indicative, not representative.
- AI synthesis JSON is parsed defensively and gets one constrained repair attempt. If it remains malformed, the report records a synthesis error rather than silently presenting an empty result as a successful run.
- Source quality, article relevance, geography, verbatim quote validation and claim-level support are separate gates. Model confidence is diagnostic only.
- Single-source findings are labelled single_source_only; independent corroboration requires multiple independent publisher domains.
- Listicles are excluded from primary evidence. Practical AI/workflow automation requires SME context, a concrete process and an explicit automation mechanism.
- Zero opportunities remains valid when evidence does not support a proposal.

Outputs:
- reports/content_research.md — readable research brief and source register.
- reports/content_research.json — structured evidence and opportunity data.

Limitations: Google News RSS is not a representative market survey. Public-page extraction is best-effort and does not bypass paywalls or access controls. PDF extraction may fail for scanned documents. Semantic relevance does not verify factual truth. Human review of sources and methodology remains mandatory.

This remains a research-only workflow. It does not change topics.json, the publishing queue, captions, images, approval states, schedules or Meta publishing. Eryxion's publishing cadence remains exactly three posts per week; research opportunities are suggestions, not extra posts. A human must review and approve ideas before they are used.
