# Product audit

Phase Zero, 28 December 2026. Audited commit: `8e9e869` (merge of PR #15, 29 November 2026), which is still the tip of `main`. No code changed since the earlier December inventory, but every finding here was checked again against the code.

**How to read "Status"**

| Status | Meaning |
|---|---|
| Works | Exercised by a test that runs the real code, or by a check made for this audit |
| Works, outside mocked | Our side is tested, but the external service is replaced by a stand-in in the tests, so the live integration was not proven here |
| Partial | Works with an important gap |
| Broken | Reproduced as not doing what it says |
| Missing | Does not exist |

Not verified in this audit, because it needs accounts, model downloads or live streams: real uploads to YouTube, Instagram, Facebook and TikTok, real Telegram traffic, real Whisper transcription quality, a real live stream, and `docker compose up`.

## 1. Summary

ClipForge today is a good single-owner clipping engine with a one-page web app around it. The engine is the asset: about 3,700 lines under `app/services/` with 100 tests, most of which render real video with ffmpeg. Nothing around it is ready for more than one customer.

- **There is no concept of a user, agency, client or brand.** One token, one account per platform, one settings file, one learning model.
- **The security model only suits a private machine**, and has holes even there (section 5 and [SECURITY_REVIEW.md](SECURITY_REVIEW.md)).
- **Jobs are not crash-safe.** A worker that dies mid-render leaves the clip "rendering" forever.
- **Approval and publishing are one action.** Pressing Approve publishes. Agencies need these apart.

The plan is therefore to keep the engine, put a seam around it, and build the platform on the other side of that seam. See [SYSTEM_ARCHITECTURE.md](SYSTEM_ARCHITECTURE.md).

## 2. Feature inventory

| Feature | Existing implementation | Current limitations | Required upgrade | Status |
|---|---|---|---|---|
| Video ingestion: upload | `main.py` `/upload`: streamed to disk in 1 MB chunks, 2 GB cap, extension check | Not resumable. Content is not checked before the job starts. No duplicate detection. A dropped upload leaves a partial file | Multipart upload straight to object storage, probe before accepting, hash for duplicates | Works |
| Video ingestion: links | `services/ingest.py`: yt-dlp, 1080p cap, retry over IPv4 | Fetches any address, including internal ones (S-04). YouTube's developer policies forbid storing its videos without written approval | Egress guard. Local edition only for now (D-1: the hosted edition starts with uploads and Google Drive) | Works, outside mocked |
| Most Replayed clipping | `moments.py` `heatmap_peaks`, `download_sections`: downloads only the peaks | YouTube only, and shares the policy problem above | Keep in the local edition. Not in the hosted edition for now (D-1) | Works, outside mocked |
| AI clipping (highlight detection) | `highlight_ai.py`: loudness, onsets, a laughter/shouting curve and motion, best windows, edges snapped to quiet | No semantics, topics or speakers. Fixed target length per job. Loads the whole audio track into memory | Transcript-first candidates, sentence boundaries (stage 5) | Works |
| AI ranking | `pipeline.llm_pick` + `llm.rank_moments`: audio and LLM scores blended by learned weights | One prompt, one 0-10 score, no reasons shown, no client preferences | Structured scores with reasons, strategies per client (stage 5) | Works, outside mocked |
| Live clipping | `pipeline.record_live`, `moments.RollingBuffer`, `SpikeDetector`: 5-minute rolling buffer, YouTube/Twitch chat spikes, audio fallback, measured chat delay | `LIVE_BUFFER_S` is ignored (B-01). A restart loses the session. At most 2 streams | Fix B-01, resume after restart, per-workspace limits | Partial |
| Smart cropping | `video_editor.find_crop_x`: one horizontal position per clip from motion and Haar faces | Static: a speaker who moves, or a second speaker, leaves the frame. No manual control | Manual crop first (stage 4), tracking later (stage 5) | Works |
| Captions | `transcriber.py`: faster-whisper word timings, hallucination filter, 3 burned-in styles | Text cannot be corrected. No brand fonts or colours, no export, no translation | Editable caption tracks, brand presets, .srt/.vtt | Works (transcription mocked) |
| Edit effects | `video_editor.py`: jump cuts, zooms, payoff tease, slow-mo replay, ducked beat, progress bar, cover intro | Viral gaming look is the default. An agency's B2B podcast client needs calmer presets | Named presets per brand, effects off by default for professional presets | Works |
| AI metadata | `llm.py`, `seo.py`: hook, titles, description, hashtags, spelling fixed against the source title | One global brand. SEO word lists lean to gaming and streamers | Brand voice, prompt versions, per-platform copy | Works, outside mocked |
| Model providers | 11 providers: Ollama, Anthropic, and OpenAI-compatible services | No fallback chain, budget, cost record or schema validation. Default Gemini and OpenAI model names are from 2024-25 | Model gateway with a server-side provider list | Works, outside mocked |
| Cover images | `make_cover`, `pick_cover_frame`: sharpest smiling frame near the payoff, text overlay, custom upload | One look | Brand templates | Works |
| Compilation | `make_compilation` | Runs in a thread inside the web process even when workers exist, so a restart loses it | Move to the job queue | Partial |
| Publishing | `social_publisher.py`: resumable YouTube, Instagram and Facebook Reels, chunked TikTok, reads YouTube visibility back | One account per platform. Instagram and Facebook files are read fully into memory. Ids of Instagram, Facebook and TikTok posts are saved only after all platforms finish, so a crash can post twice (B-04) | Accounts per client, saved upload state, per-post rows | Works, outside mocked |
| "Make public on YouTube" | `set_youtube_privacy` calls `videos.update` | The app never asks for a permission that allows it (B-02) | Ask for the right scope, or remove the button | Broken |
| Scheduling | `run_due_schedules`, polled every 30 s, `transition` prevents double publishing | Runs only in the `serve` and `poll` processes. Time stored inside a JSON column. No calendar | Database-driven scheduler, calendar | Works |
| Duplicate protection | `similar_recent`, `unique_title`: 90-minute spacing between clips of one video | Scans every published clip in Python on each approve | Indexed query per account | Works |
| Analytics | `refresh_stats`: view counts for YouTube and Instagram, on a button press | No history, likes, comments, watch time, Facebook or TikTok. A failed Instagram read is shown as 0 views | Snapshots over time, "not available" kept apart from zero | Partial |
| Performance learning | `learning.py`: ridge fit with honest minimum samples and confidence | One model for everyone. Compilations are meant to be excluded but are not (B-05) | One model per client | Partial |
| Earn (pay-per-view campaigns) | `campaigns.py`, a JSON file | A different thing from an agency campaign. Name clash | Keep as campaign kind `pay_per_view` | Works |
| Rights check | `rights.py`: explains a risk level from public metadata, says it is not legal advice | Keyword heuristics | Keep, add recorded client authorisation | Works |
| Telegram | `telegram_bot.py`: review, edit, choose platforms, submit links | One bot, one owner. Approve means publish | Keep in the local edition. A notification channel later | Works, outside mocked |
| Progress display | `progress.py`: real stages and percentages, stored on the job | Written into the same JSON as everything else, so updates can be lost (B-06) | Own column on the job | Works |
| UI | `static/index.html`, 1,163 lines, no build step, light and dark | See section 3 | New web app, old page kept for the local edition | Works |
| Accounts, teams, clients, brands, campaigns, comments, notifications, reports, billing, admin | None | | Stages 2 to 7 | Missing |

## 3. UI audit

From the code and the screenshots in `docs/screenshots/`.

**Keep:** the real step-by-step progress, plain-language warnings, the "what gets posted" preview, the near-duplicate warning with choices, and the empty states.

**Problems for agency use**

- Everything is grouped by source video. There is no client, campaign, editor or due date, and no search, sort or pagination.
- Up to seven buttons on every card, with Approve next to Reject and Remake. Actions are not ranked.
- Approve and schedule are the same dialog, so a client approver could never use it.
- The page asks for `/api/jobs` every 3 seconds. With 600 clips that is 286 KB per poll for the default 30 sources and 1.9 MB for all 200.
- Native `alert` and `confirm` for errors and destructive steps.
- Amber "Ready for review" text on its dark pill is about 2.7:1 contrast. WCAG AA asks for 4.5:1.
- Format choices hide their radio inputs with `display:none`, so they cannot be reached with the keyboard. Navigation has no `aria-current`.
- 35 `innerHTML` writes. Most are escaped by hand, which does not scale to content written by other tenants.
- The purple-pink-orange gradient on every primary element is the generic AI look the brief asks to avoid.

## 4. Broken and fragile behaviour

Each item marked "reproduced" was triggered by running the real code in an isolated folder.

| ID | Finding | Evidence | Fix in |
|---|---|---|---|
| B-01 | `LIVE_BUFFER_S` has no effect. A comment was pasted into the middle of the call, so `keep_s=` is commented out. The default is also 300 s, so it shows only when the setting is changed | `pipeline.py:1325`, reproduced | H-2 |
| B-02 | "Make public on YouTube" cannot work. `videos.update` needs `youtube` or `youtube.force-ssl`, and the app requests only `youtube.upload` and `youtube.readonly` | `auth_helpers.py:30`, [Google's reference](https://developers.google.com/youtube/v3/docs/videos/update) | H-2 |
| B-03 | A clip whose worker died stays "rendering". Celery redelivers the task, but `render_clip` accepts only `queued` or `failed`, so it returns without doing anything | `pipeline.py:544`, reproduced | F-8 |
| B-04 | A crash after an Instagram, Facebook or TikTok post but before the last platform finishes loses the post id, so the redelivered task posts again. YouTube's id is saved at once | `pipeline.py:1130-1157`, by reading | H-2 |
| B-05 | Learning tries to skip compilations by checking `compilation`, but they are stored as `compilation_of` | `learning.py:88`, reproduced | H-2 |
| B-06 | Job metadata updates are lost when two writers overlap: 4 threads wrote 600 keys and 150 survived. `update()` reads, merges and writes without a transaction | `job_store.py:112`, reproduced | H-2, F-4 |
| B-07 | Instagram connected in the web app is never refreshed. The app id and secret are saved to `instagram_account.json`, but the refresh reads only `.env`. The token dies after 60 days | `auth_helpers.py:85`, reproduced | H-2 |
| B-08 | A redelivered ingest creates the clips a second time, because `ingest_source` has no idempotency | `pipeline.py:141`, by reading | F-8 |
| B-09 | Background beat volume cannot be changed: the render reads `beat_volume` from settings, which refuse that key | `pipeline.py:720`, `runtime_settings.py:14` | H-2 |
| B-10 | The pinned Graph API version, v21.0, expires on [21 January 2027](https://developers.facebook.com/docs/graph-api/changelog/versions). v26.0 is current. Instagram and Facebook publishing need re-testing on a newer version | `config.py:94` | H-2 |
| B-11 | Nothing deletes source videos, finished clips or saved live moments. Only rejecting a clip removes one file | whole codebase | F-7 |

**Out-of-date facts in comments:** `social_publisher.py` says about 6 YouTube uploads a day at 1,600 units each. Google now gives `videos.insert` its own limit of [100 calls a day](https://developers.google.com/youtube/v3/determine_quota_cost) per project. That limit would be shared by every agency on a hosted ClipForge.

### Unused and duplicate code

- **Unused:** `ingest.record_live`, `finished_segments`, `resolve_stream`, `have_tool`; `highlight_ai.peak_score`; `video_editor.vertical_filter` and `render_vertical`; settings `output_width` and `output_height`; the `ffmpeg-python` dependency; the `shutil` import in `main.py`.
- **Duplicate:** two live recorders (`ingest.record_live` and `moments.RollingBuffer`), two motion analysers (`highlight_ai.motion_curve` and `video_editor.activity`), two YouTube view readers, and the option list written out four times (`UrlIn`, `upload`, `RerenderIn`, `clean_options`).
- **Repeated work:** a render runs `activity()` over the clip twice, once for dead air and once for the payoff.
- **In the repository but not the product:** `pitch-deck/` is 35 MB of presentation files.

## 5. Security

Full detail, evidence and the remediation plan are in [SECURITY_REVIEW.md](SECURITY_REVIEW.md). The two that matter today, on the current single-user app:

1. **With no `API_TOKEN` set, a web page open in the same browser can act on ClipForge**, including making it send a stored AI key to another server.
2. **The YouTube sign-in callback runs script from its own link**, with no login needed. With a token set, that script can read the token.

## 6. Scalability

| Limit | Why |
|---|---|
| One render at a time | Thread pool of 1, or a Celery worker with concurrency 1. Each render also runs Whisper on the CPU |
| One machine | SQLite, JSON files and media all live on one local disk shared by every process |
| Listing cost grows with history | No pagination, one extra query per source, full metadata in every row. All 200 sources took about 90 to 100 ms on a fast local disk |
| `unique_title` and `similar_recent` | Load every published clip into Python. 51 ms at 600 clips, on every render |
| No fairness | One queue. A client with a 3-hour podcast blocks everyone |

## 7. Tests

100 of 100 pass. See [BASELINE_TEST_REPORT.md](BASELINE_TEST_REPORT.md). Not covered: the YouTube and TikTok upload functions, YouTube sign-in, Celery mode, crash recovery, concurrency, the web page itself, and anything about security beyond the token check. There is no CI, linter, type checker or lock file.

## 8. External dependencies and approvals

| Need | For | State |
|---|---|---|
| ffmpeg with libass, ffprobe | Everything | Required locally and in the image |
| faster-whisper models | Captions, titles | Downloaded on first use |
| Google OAuth app, verification and YouTube API audit | Publishing for clients | Today each user brings their own project. Hosted needs one verified app, and an [audit](https://developers.google.com/youtube/v3/guides/quota_and_compliance_audits) for more quota |
| Meta app review | Instagram and Facebook | Today a pasted token. Hosted needs a reviewed app |
| TikTok audit | Public TikTok posts | Until audited, posts are private |
| LinkedIn Community Management API | LinkedIn pages | Needs a [registered legal entity](https://learn.microsoft.com/en-us/linkedin/marketing/community-management-app-review), a business email and two reviews |
| Payment provider | Billing | Stripe is [invite-only in India](https://support.stripe.com/questions/stripe-accounts-are-invite-only-in-india), so Razorpay first |
| Email sending domain | Verification, invitations, approvals | Not chosen |

These reviews depend on other companies and cannot be sped up by coding, so they should start during stage 2.
