# Development status

**Read this first when picking up work.** Last updated 30 December 2026, at the end of stage 8.

**Now:** all eight stages are built and tested here, with stand-ins for every outside company. It is **not ready to sell**: what is missing, and in which order, is in [PRODUCTION_READINESS.md](PRODUCTION_READINESS.md).
**Waiting:** F-11 (staging) waits for the choice of host (D-2). Real platforms and payments wait for a business and a domain (D-3).

## How to pick up a piece

1. Take the first item that is Planned and whose "Needs" are Tested. Details and acceptance: [IMPLEMENTATION_ROADMAP.md](IMPLEMENTATION_ROADMAP.md).
2. Read the design it touches: [architecture](SYSTEM_ARCHITECTURE.md), [tenancy](MULTI_TENANCY_DESIGN.md), [database](DATABASE_DESIGN.md), [API](API_DESIGN.md), [design system](DESIGN_SYSTEM.md), [security](SECURITY_REVIEW.md).
3. Set it to In progress here, in the same pull request as the work.
4. Before calling it Tested: the acceptance line holds, the baseline tests pass, and `python -m app.cli serve` still starts with no Postgres, Redis or S3.
5. If the design turns out wrong, change the design document in the same pull request.

## What the statuses mean

| Status | Meaning |
|---|---|
| Planned | Not started |
| In progress | Being built |
| Implemented | Code merged, acceptance not yet shown |
| Tested | Acceptance shown by automated tests, or by a written manual check |
| Blocked | Waiting for a decision or another item, named in the notes |
| Requires external configuration | Built and tested against doubles, waiting for an outside account or approval |

Written code alone is never "Tested".

## Stage 1: Audit and plan

| Item | Status | Notes |
|---|---|---|
| Product audit, security review | Tested | Risks and bugs marked "reproduced" were run. The rest say "by reading" |
| Baseline test report | Tested | 100 of 100 pass |
| Database design | Tested | Loads on PostgreSQL 16, isolation check passes. Not used by the app |
| Architecture, tenancy, API, design system, roadmap | Implemented | Designs, awaiting review |

## Stage 2: Foundation

| ID | Piece | Needs | Status | Notes |
|---|---|---|---|---|
| H-1 | Harden today's app | none | Tested | `tests/test_security.py`: 43 checks fail on the old code. Checked in Chromium. New settings: `ALLOWED_HOSTS`, `CLIPFORGE_BIND` |
| H-2 | Fix B-01, B-02, B-04, B-05, B-06, B-07, B-09, B-10 | none | Tested | `tests/test_bugfixes.py`. Graph API is v26.0. Still to do by Amit: one real Instagram and one real Facebook post, and reconnecting YouTube once for "Make public" |
| F-1 | CI on Python 3.12, lock file, ruff, dependency and secret scans, structured logs, public error codes | none | Tested | `.github/workflows/ci.yml`, `tests/test_errors_and_logs.py`. Errors carry `error: {code, message, request_id}` next to the old `detail` |
| F-2 | PostgreSQL, Alembic, tenant session, row-level security | F-1 | Tested | `migrations/`, `app/core/`, `tests/test_tenancy.py`. Setup: [ENVIRONMENT_CONFIGURATION.md](ENVIRONMENT_CONFIGURATION.md) |
| F-3 | Accounts | F-2 | Tested | `app/hosted.py`, `app/modules/identity/`, `tests/test_accounts.py` |
| F-4 | Engine seam | F-1, F-2, H-2 | Tested | `app/engine/context.py`, `app/modules/production/store.py`, `tests/test_engine_contract.py` |
| F-5 | Roles, permissions, audit log | F-3 | Tested | `app/modules/workspaces/`, `app/modules/audit/`, `tests/test_workspaces.py` (route sweep and role matrix) |
| F-6 | Credential encryption, AI provider list | F-2 | Tested | `app/core/crypto.py`, `app/modules/credentials/`, `app/modules/ai_gateway/`, `tests/test_credentials.py` |
| F-7 | Object storage, multipart upload, outbound guard, retention | F-2 | Tested | `app/core/storage.py`, `app/core/outbound.py`, `app/modules/uploads/`. A 5 GB upload to a real S3 server (versitygw) went on after the server was killed at part 170 of 321, and arrived byte for byte. Checking that a file is a video, and deleting old media, come with the worker (F-8, F-10) |
| F-8 | Reliable jobs, isolated workers | F-4, F-7 | Tested | `app/modules/production/`, `tests/test_jobs.py` kills real workers. Jobs wait in PostgreSQL, so there is no Redis, Celery or scheduler. Capacity without speech recognition: [ENVIRONMENT_CONFIGURATION.md](ENVIRONMENT_CONFIGURATION.md#workers). Measuring with it, and the network isolation, come with F-11 |
| F-9 | Workspaces, team, invitations, clients, client assignments, email sending | F-5 | Tested | `app/modules/workspaces/`, `app/modules/clients/` |
| F-10 | Brand kits, projects, sources, clips and versions API | F-4, F-7, F-9 | Tested | `app/modules/brands/`, `app/modules/content/`, `tests/test_content.py`: two clients' uploads become clips, and the colours and logo are checked in the pictures. Own fonts came with P-3; scenario 2 of the final test needs them (U-3) |
| F-11 | Staging | F-8, D-2 | Blocked | Waiting for D-2, the choice of host. Ready: the image, checked in CI, and [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md) |
| F-12 | Plans, limits and usage counting, without payment | F-9 | Tested | `app/modules/billing/`, `tests/test_plans.py`, [SAAS_PLANS_AND_ENTITLEMENTS.md](SAAS_PLANS_AND_ENTITLEMENTS.md). The limits are assumptions to try out |

## Stage 3: Interface foundation

| ID | Piece | Needs | Status | Notes |
|---|---|---|---|---|
| U-1 | New web app | F-3 | Tested | `web/`, served by `app/core/web_app.py`. CI job `web`: types, lint, the client matches the API, sizes, browser tests with accessibility rules. The security policy allows no inline script or style |
| U-2 | Sign-in, onboarding, workspace switcher, team and settings | U-1, F-9 | Tested | `web/e2e/accounts.spec.ts`: a new agency registers, sets itself up and invites an editor, with real emails, on a computer and a phone. A manual screen reader pass is still to do |
| U-3 | Clients and brand kits, with a real rendered preview | U-2, F-10 | Tested | `web/e2e/content.spec.ts`: five clients and brands made in the browser. The preview is one frame of a real 3-second render, made by a worker (job kind `preview`) when someone opens a brand whose picture is old |
| U-4 | Upload, video library, project page, live job progress | U-3, F-8 | Tested | `web/e2e/content.spec.ts`: an interrupted upload goes on after the page was closed, the engine's own steps are shown, the clip plays and downloads, a broken file says why and can be tried again. Pages ask for progress every 2.5 seconds, only while something runs. Editing clips is W-3 |
| U-5 | Dashboard, search, command palette, notifications area | U-4 | Tested | `web/e2e/content.spec.ts` follows the numbers to the lists behind them, searches with the keyboard alone, and goes from a failed video to its project. `tests/test_content.py`: an editor's dashboard counts only their clients. Not on it yet, because the features do not exist: approvals (stage 4), publishing (stage 5), AI insights (stage 6). Which failed jobs were seen is remembered per browser |
| U-6 | The one 3D scene, with fallbacks | U-2 | Tested | `web/src/scene/film.ts`, on sign-in. `web/e2e/accounts.spec.ts`: it plays once and then draws nothing more, and is not even downloaded with reduced motion. Not tried on real weak devices |

## Stage 4: Agency workflows

| ID | Piece | Needs | Status | Notes |
|---|---|---|---|---|
| W-1 | Campaigns, assignments, due dates, project board | U-4 | Tested | `app/modules/campaigns/`, `tests/test_campaigns.py`, `web/e2e/agency.spec.ts`: an editor signs in and sees only their own work, the most urgent first. The board moves a project by dragging or from its menu, for people who don't use a mouse. Stages of review and publishing can't be set by hand: they come from W-4, W-5 and W-7 |
| W-2 | Google Drive import | U-4, F-6 | Requires external configuration | `app/modules/drive/`, `web/src/drive/`, `tests/test_drive.py`, `web/e2e/drive.spec.ts`. Permission `drive.file` only. The worker copies the file, goes on after a broken connection and checks its MD5. Tested against a stand-in, not with Google's real window: [INTEGRATION_SETUP.md](INTEGRATION_SETUP.md#google-drive) |
| W-3 | Clip editor, first version | U-4 | Tested | `app/modules/content/`, `web/src/pages/editor/`, `tests/test_clip_editor.py`, `web/e2e/editor.spec.ts`: trimming on a timeline, the part of the picture, corrected captions, hook, texts, cover and effects. Every save is a new version, and going back to an older one is a new version too. The preview shows the texts at their moment, not yet in the brand's look: that needs the render. Speech was a double in the tests |
| W-4 | Internal review | W-3 | Tested | `app/modules/review/`, `web/src/pages/review/`, `tests/test_review.py`, `web/e2e/review.spec.ts`: a clip is sent for review, a colleague approves, asks for changes or rejects with a reason, and the decision counts for exactly the version they saw. Any edit takes the question or the approval back. Comments at a moment of the video, with answers and mentions, stay with their version. Two versions play side by side with their differences in words. The queue works with J, K, A and C. A project's stage follows its clips. Who must approve is set for each client. Mentions are stored but nobody is told until W-8 |
| W-5 | Client portal | W-4 | Tested | `app/modules/review/portal.py`, `web/portal.html`, `web/src/portal/`, `tests/test_portal.py`, `web/e2e/portal.spec.ts`: a person of the client opens a link without an account, watches, reads the texts for posts, comments, and approves, asks for changes or rejects. Before the first decision they enter a code from their mailbox. A changed clip cancels its approval, and a decided, expired, withdrawn or made-up link does nothing. Internal comments never leave the agency. Clients with an account (role Client approver) get the same page after signing in. What a client says on the phone is stored as written down by a colleague. The page shows the agency's logo or name. Emails were tested with a local mailbox, not with a real provider |
| W-6 | Connect accounts per client | F-6 | Tested with stand-ins. **Requires external configuration** | `app/modules/social/`, `scripts/platform_double.py`, `tests/test_social.py`, `web/e2e/social.spec.ts`: an account manager signs in at YouTube, Meta or TikTok and picks which accounts belong to this client. Tokens are encrypted and renewed by the server. Every account is checked every 6 hours: a withdrawn or expired permission is shown and its people are told, a platform that is only down alarms nobody, and a permission that ends soon is announced a week before. No real platform has been tried: that needs registered apps, a domain and the platforms' approval, see [INTEGRATION_SETUP.md](INTEGRATION_SETUP.md). Disconnecting deletes our copy of the permission and does not withdraw it at the platform |
| W-7 | Scheduling, calendar, publishing with retry and "needs check" | W-5, W-6, F-8 | Tested with stand-ins. **Requires external configuration** | `app/modules/posts/`, `web/src/pages/calendar/`, `tests/test_posts.py`, `web/e2e/calendar.spec.ts`: an approved clip is planned for several accounts of its client, at a time on the client's clock or at once. Month, week and list, filters, dragging with Undo, and the same by keyboard. Approval is checked when planning, when the time has come, and just before the step that makes the post appear. **No double post:** the crash tests break off after every single request to each of the four platforms, once as a crash and once as a lost answer, and exactly one post exists each time. Where a platform can't say whether a post is out, a person is asked to look, and nothing is tried again by itself. Posts more than two hours late are not sent by surprise. The texts are the approved ones; to change them, the clip goes through approval again. No real platform has been tried |
| W-8 | Notifications in the app and by email | W-4 | Tested | `app/modules/notifications/`, `app/courier.py`, `tests/test_notifications.py`, `web/e2e/review.spec.ts`: people hear of reviews, decisions, the client's answers, mentions, comments, work they were given and videos that failed. One event reaches a person once, by the most fitting kind, and never the person who did it. Events of the same minute share one email, and what was read or answered by then is not sent. Each kind can be turned off, in the app and by email. When it is unclear whether an email left, it is not sent again. The emails need the new courier process, and were tested with a local mailbox, not with a real provider |
| W-9 | Branded report from real platform numbers, link and PDF | W-7 | Tested with stand-ins. **Requires external configuration** | `app/modules/reports/`, `web/src/report/`, `web/src/pages/reports/`, `tests/test_reports.py`, `web/e2e/reports.spec.ts`: last week, last month or other days, for a client, a campaign or one platform. The courier asks each platform once and freezes the answer. A number that a platform doesn't give is shown as missing, with the reason, and never as zero. Page, PDF and CSV carry the client's logo and colour and the agency's logo. The client opens it with a link that can be withdrawn. Left for stage 6: reports that go out on their own, history, dashboards |
| W-10 | Five-client test and demo | all above | Tested with stand-ins | `web/e2e/five-clients.spec.ts`: the eleven steps of the roadmap in one run, with real renders, PostgreSQL and storage. YouTube, Meta, TikTok and Google Drive are stand-ins in it. Still open: the same run on staging (F-11) with real accounts (D-3). Own fonts per brand came later, with P-3 |

## Stage 5: AI production

| ID | Piece | Needs | Status | Notes |
|---|---|---|---|---|
| P-1 | AI gateway, budgets and run log | F-6 | Tested | `app/services/llm.py`, `llm_prices.py`, `app/modules/ai_gateway/`, `tests/test_ai_gateway.py`. Busy providers are asked again, a backup model steps in, unusable answers are asked for once more, and every request is in the log without its content. The monthly limit is in tokens; jobs running side by side can go a little over it. Prices are list prices of 29 December 2026 and need a look now and then. Not tried with a real key |
| P-4 | Explained clip scores | P-1 | Tested | `app/services/scoring.py`, `tests/test_scoring.py`. Nine ranking strategies, chosen per brand or project. For the six about speech, the AI reads the whole video first. Cuts move to the ends of sentences. Each clip keeps why it was chosen, by whom (AI, sound, viewers) and what to check before posting. `scripts/eval_ai.py` compares models on small made-up transcripts. Not tried with a real model yet |
| P-2 | Speaker-aware crop | F-10 | Tested | `app/services/reframe.py`, `tests/test_reframe.py`. Finds faces six times a second with the detectors that come with OpenCV (front and side), follows them within a scene, and shows whoever's mouth moves while words are spoken. Everybody is shown when they fit. In the editor, a person can put the picture somewhere else for the whole clip or from a moment on. Tried on a made-up video with two faces, not on real podcasts yet. A face from behind, or smaller than an eighth of the height, is not followed |
| P-3 | Word-level captions and translation | P-1, W-3 | Tested | `app/services/subtitles.py`, `translate.py`, `transcriber.py`, `app/core/fonts.py`, `tests/test_captions.py`. Seven fonts come with the app, and a brand can have its own (TTF or OTF up to 2.5 MB, refused when its licence forbids embedding). A brand also sets the place, size, words per line, capitals and text colour, and a fourth style with a box behind the spoken word. Captions can be in another language: the AI translates line by line and corrections stay. Every version has .srt and .vtt files. The editor shows what the apps cover. Chinese, Japanese and Thai captions are not offered, because their lines break without spaces. The translation was not tried with a real model yet |
| P-5 | Brand voice, templates, quality checks, text posts | P-1 | Tested | `app/services/checks.py`, `writing.py`, `cards.py`, `app/modules/templates/`, `app/modules/texts/`, `tests/test_checks.py`, `tests/test_texts.py`. A brand has an industry, words to prefer and to avoid, rules and a call to action, and the AI gets them. Eight templates come with the app, and a workspace can save its own, also for one client. Every clip lists what to look at before it goes out: these are reminders, not a legal check. A clip can also become a LinkedIn post, a thread, a part of a newsletter, an article outline or a quote card. People edit, approve and download them; ClipForge does not publish them. A quote that was not said word for word is refused. The writing was not tried with a real model yet |
| P-6 | Live Studio, in the local edition | D-1 | Tested | `app/live.py`, `tests/test_live.py`, the Live page. It shows the state of the stream, how full the buffer is, chat speed, sound, a timeline and, if wanted, what is said. Moments become clips at once or wait for a person, who sets start and end. A person can mark a moment and give words to listen for. A lost connection is tried again for 10 minutes, and a restart of the app goes on; what was missed is shown as a gap. Every list and folder has a limit. Tried on a test stream from this computer with the connection cut and the app killed, not yet on a real YouTube or Twitch stream |

## Stage 6: Analytics

| ID | Piece | Needs | Status | Notes |
|---|---|---|---|---|
| N-1 | Scheduled collection and history | W-9 | Tested | `app/modules/analytics/collect.py`, a part of `python -m app.courier`. Every published post is asked about on its own: every 6 hours for 2 days, daily until day 15, weekly until day 90, then every 14 days. Every answer is kept. `tests/test_analytics.py`, with stand-ins for the platforms |
| N-2 | Dashboards for the agency, each client and each campaign | N-1 | Tested | `/analytics`, the Analytics tab of a client, Results on a campaign, and the numbers of one post in the calendar. Reports no longer add platforms up. See the rules in [INTEGRATION_SETUP.md](INTEGRATION_SETUP.md#what-may-be-done-with-the-numbers) |
| N-3 | Learning per client | N-1 | Tested | `app/modules/analytics/learn.py`, `tests/test_insights.py`. Once a day, for each client and platform on its own: hook, length, captions, goal, format, time of day and weekend, with the views a clip had after about a week. The account's own growth is taken out. A hook that is proven to do better is used for about 7 of 10 new clips of this client. Only tested with made-up numbers. YouTube is left out until it approves derived metrics (`YOUTUBE_INSIGHTS`). There are no data on the audience, and the subject of a clip is not compared |
| N-4 | Recommendations | N-3 | Tested | "What works" in a client's analytics and on the dashboard. Nothing is said below 20 clips on a platform and 8 on each side of a comparison, or when chance could easily explain it (5%, stricter the more is compared). Each piece of advice has its number of clips, its confidence and the likely range |
| N-5 | Scheduled reports | N-1 | Tested | `app/modules/reports/schedules.py`, `tests/test_schedules.py`, **Reports → Regular reports**. Every Monday or on the 1st at 8:00 on the client's clock, for a client, a campaign or a platform, with the PDF, CSV and look of every report. It waits for a person, or goes to up to 10 people by itself. An incomplete or empty report is never sent by itself, and nothing is sent twice when it is unclear if an email left |

## Stage 7: Commercialization

| ID | Piece | Needs | Status | Notes |
|---|---|---|---|---|
| C-1 | Subscriptions and invoices | F-12 | Tested with stand-ins. **Requires external configuration** | `app/modules/billing/`, `tests/test_billing.py`, `web/e2e/billing.spec.ts`. Razorpay behind an interface (`provider.py`), so that Stripe can be added. The payment provider's answer is the only truth, and the app's login can't choose a plan. No real Razorpay account has been tried: [INTEGRATION_SETUP.md](INTEGRATION_SETUP.md#razorpay). Prices are assumptions |
| C-2 | Trials, changes of plan, failed payments | C-1 | Tested with stand-ins. **Requires external configuration** | 14 days free for a person's first workspace, larger plans at once for the difference, smaller ones at the end of the paid month, 7 days to make a failed payment good, then paused with nothing deleted: [SAAS_PLANS_AND_ENTITLEMENTS.md](SAAS_PLANS_AND_ENTITLEMENTS.md). Left out until prices are decided: extra minutes and storage, yearly payment. Refunds are made by hand |
| C-3 | Admin panel | C-1 | Tested | `/admin`, `app/modules/platform/`, `tests/test_platform.py`, `web/e2e/admin.spec.ts`. Workspaces, people, payments, jobs, what runs, and a log of what administrators did. Three switches: new accounts, video work, posting. It opens with a code from an authenticator app, for two hours. The numbers come from database functions that check the session themselves, and never show a client, a video or a message. Not built: a way for a workspace to let support in |
| C-4 | Terms, privacy, export and deletion | F-9 | Tested. The texts are **drafts for a lawyer** | `app/modules/leaving/`, `web/src/site/`, `tests/test_leaving.py`, `web/e2e/leaving.spec.ts`. An owner downloads everything as one ZIP and deletes the workspace. It can come back for 30 days; then permissions are withdrawn at Google and TikTok, files and rows erased, and only invoices kept. People delete their own accounts. The terms and the privacy page say what ClipForge does today, and are marked as drafts until `TERMS_VERSION` is set. Which version a person accepted is stored. Not built: asking people again after the terms change |
| C-5 | Landing page, production setup | C-1 | Tested here, never on a rented server | `web/src/site/Landing.tsx`, `web/e2e/site.spec.ts`: strangers see it at `/`, everybody at `/home`. Prices, trial and platforms come from the server, so it never offers what is not set up. `deploy/` runs everything on one server, `scripts/check_deploy.sh` starts it in CI and brings a backup back |

## Stage 8: Validation

Results: [TEST_REPORT.md](TEST_REPORT.md).

| ID | Piece | Needs | Status | Notes |
|---|---|---|---|---|
| V-1 | Load test | all | Tested | `scripts/load_test.py`: with two API processes, 150 people clicking at once get half of their answers in 125 ms. A one-hour video takes 9 minutes with four clips, without speech recognition. On the real server it has to be measured again |
| V-2 | Security test | all | Our own review is done: [SECURITY_REVIEW.md](SECURITY_REVIEW.md#4-final-review-stage-8). **The outside test is Blocked** | It needs the online site (F-11), money and somebody from outside |
| V-3 | Recovery drill | C-5 | Tested here. **On a rented server: Blocked** by F-11 | `tests/test_recovery.py`, `tests/test_jobs.py`, `scripts/check_deploy.sh` |
| V-4 | Accessibility audit | all | Tested by rules, by keyboard and in large letters. **A person with a screen reader: open** | `web/e2e/access.spec.ts`. Safari's and Firefox's engine: CI job `browsers` |
| V-5 | Production readiness review | all | Tested | [PRODUCTION_READINESS.md](PRODUCTION_READINESS.md), [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md) |

## Stage 9: The original app's features

Amit decided on 31 December 2026 that everything the original app can do comes into the new one too.

| ID | Piece | Needs | Status | Notes |
|---|---|---|---|---|
| O-1 | Local AI | P-1 | Tested | `LOCAL_AI`, `app/modules/ai_gateway/`, `tests/test_ai_gateway.py`. The operator names the address, never a customer. Long questions get a larger context in Ollama, which would otherwise drop the instructions without saying so. Tried with a real Ollama and `llama3.1:8b` |
| O-2 | Links to videos | F-10 | Tested | `VIDEO_LINKS`, `app/core/filter_proxy.py`, `tests/test_links.py`. Off unless the operator switches it on, and to stay off online until D-1 changes. YouTube's Most replayed graph chooses the moments when there is one. The whole video is downloaded, not only its peaks as in the original app, because the editor needs it. Tried with one real YouTube video |
| O-3 | Live clipping | O-2 | Tested | `app/modules/content/live.py`, `app/modules/production/live_store.py`, `web/src/pages/content/Live.tsx`, `tests/test_live_hosted.py`. Same condition as O-2. The watcher is the original one (`app/live.py`); each moment is a source video of its own, so its clips are edited and kept like all others. Workers with `--live` watch, one stream each. Recording and chat tried with one real YouTube stream |
| O-4 | Real accounts on one's own computer | W-6 | Planned | |
| O-5 | Copyright check, own cover, compilations | O-2 | Tested | `app/services/rights.py`, `checks.py`, `app/modules/content/`, `app/modules/production/run.py`, `tests/test_covers_and_joined.py`, `web/e2e/covers.spec.ts`. A video from a link shows its copyright risk after the download, and the clip's checks repeat it. Joined clips keep their captions as a file; only their title and caption can be edited |
| O-6 | "Make public on YouTube", Earn | O-5 | Tested | `campaigns.pay`, `app/modules/campaigns/`, `app/modules/analytics/`, `posts/service.py` `make_public`, `tests/test_earn.py`, `web/e2e/earn.spec.ts`. The words a campaign pays for go into the texts before approval, because posts use exactly what was approved. Estimates for YouTube posts need `YOUTUBE_INSIGHTS`. One video at a time is made public, not all at once as in the original app |
| O-7 | Telegram | O-4 | Planned | |

## The existing app

Works today for one owner and stays supported as the local edition. Its known open bugs are B-03, B-08 and B-11 in [PRODUCT_AUDIT.md](PRODUCT_AUDIT.md). It is meant for one computer or a private network: do not expose it to the internet.

## Decisions

| ID | Decision | State |
|---|---|---|
| D-1 | Hosted edition takes uploads and Google Drive first, no YouTube links or live clipping | Decided by Amit, 28 December 2026 |
| D-2 | Hosting provider and region | Open |
| D-3 | Business entity and domain name | Open |
