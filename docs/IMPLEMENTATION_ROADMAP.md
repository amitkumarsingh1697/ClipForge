# Implementation roadmap

Ordered around one goal: **an agency can register, onboard five clients, set up five brands, invite editors, process videos, get client approvals, publish, and send branded reports without leaving ClipForge.** Advanced AI waits until that works.

Each item is one pull request, or two at most. Status lives in [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md).

**Done means, for every item:** code, tests including the failure cases, the 100 baseline tests still green, the local edition still starting, docs and status updated.

## Decisions

| | Decision | State |
|---|---|---|
| D-1 | How YouTube videos enter the hosted edition | **Decided by Amit, 28 Dec 2026: uploads and Google Drive first.** YouTube links and live clipping stay in the Mac version until YouTube approves them or Amit decides otherwise. Reason: [YouTube's developer policies](https://developers.google.com/youtube/terms/developer-policies) (III.E.1) forbid storing its videos without written approval, and breaking them endangers the upload access the product depends on |
| D-2 | Hosting provider and region | Open. Needed before F-11. Costs money, so it is Amit's choice |
| D-3 | Business entity and domain name | Open. Needed for LinkedIn, live payments and most platform reviews |

## Stage 2: Foundation

| ID | Piece | Needs | Accepted when |
|---|---|---|---|
| H-1 | Harden today's app: the list in [SECURITY_REVIEW.md](SECURITY_REVIEW.md) section 2 | none | Each reproduced attack has a test that failed before and passes now. Phone use with a token still works |
| H-2 | Fix B-01, B-02, B-04, B-05, B-06, B-07, B-09, B-10 | none | One failing-first test each. Graph API moved off v21.0 **before 21 January 2027**, with one real Instagram and Facebook post checked by Amit |
| F-1 | CI on Python 3.12, lock file, ruff, dependency and secret scans, structured logs, public error codes | none | Every pull request runs it. No traceback reaches a user |
| F-2 | PostgreSQL, Alembic, tenant session, row-level security | F-1 | Isolation check runs in CI on the migrated database |
| F-3 | Accounts: register, verify email, sign in, reset, sessions, CSRF, rate limits | F-2 | All auth tests pass, including reuse, expiry and enumeration |
| F-4 | Engine seam: ports, context, both adapters | F-1, F-2, H-2 | 100 tests unchanged on local adapters, contract suite green on both |
| F-5 | Roles, permissions, audit log | F-3 | Route sweep and role matrix pass |
| F-6 | Credential encryption, AI provider list | F-2 | Key rotation tested. No plaintext in the database or logs |
| F-7 | Object storage, multipart upload, outbound guard, retention | F-2 | A 5 GB upload resumes after a cut. Internal addresses are refused after redirects too |
| F-8 | Reliable jobs, scheduler, isolated workers | F-4, F-7 | Killing a worker mid-render loses nothing and doubles nothing. Capacity measured |
| F-9 | Workspaces, team, invitations, clients, client assignments, email sending | F-5 | An invited editor sees only assigned clients |
| F-10 | Brand kits, projects, sources, clips and versions API | F-4, F-7, F-9 | An uploaded video becomes clips in that client's brand, through the API |
| F-11 | Staging: deploy, backups with a tested restore, monitoring | F-8, D-2 | Restore done once for real |
| F-12 | Plans, limits and usage counting, without payment | F-9 | Two simultaneous requests cannot pass a limit |

Order: H-1, H-2 and F-1 first. Then F-2 leads to F-3, F-5, F-9 on one side and F-4, F-6, F-7, F-8 on the other. They meet at F-10. F-11 can wait for D-2 without holding up stage 3.

## Stage 3: Interface foundation

| ID | Piece | Needs | Accepted when |
|---|---|---|---|
| U-1 | New web app: tokens, base components, shell, generated API client, strict CSP | F-3 | Budgets and accessibility checks run in CI |
| U-2 | Sign-in, onboarding, workspace switcher, team and settings | U-1, F-9 | A new agency is set up without help |
| U-3 | Clients and brand kits, with a real rendered preview | U-2, F-10 | Five clients and brands created in the browser |
| U-4 | Upload, video library, project page, live job progress | U-3, F-8 | Progress matches the job. A failed job explains itself and can be retried |
| U-5 | Dashboard, search, command palette, notifications area | U-4 | Every number links to the rows behind it |
| U-6 | The one 3D scene, with fallbacks | U-2 | Budgets hold. Nothing else imports `three` |

## Stage 4: Agency workflows (first milestone)

| ID | Piece | Needs | Accepted when |
|---|---|---|---|
| W-1 | Campaigns, assignments, due dates, project board | U-4 | An editor's list shows only their work, in due order |
| W-2 | Google Drive import | U-4, F-6 | Picked files import with the narrowest Google permission that works |
| W-3 | Clip editor, first version: trim, crop position, captions, title, cover, versions | U-4 | An edit always makes a new version |
| W-4 | Internal review: comments at a time, request changes, compare versions | W-3 | Comments stay with the version they were made on. Internal comments never reach the client |
| W-5 | Client portal: expiring link, email code, approve or request changes | W-4 | A changed clip cancels its approval. A used, expired or revoked link does nothing |
| W-6 | Connect accounts per client: YouTube, Instagram, Facebook, then TikTok | F-6 | Revoked and expired accounts are noticed before posting time |
| W-7 | Scheduling, calendar, publishing with retry and "needs check" | W-5, W-6, F-8 | Nothing unapproved posts. No double post in crash tests |
| W-8 | Notifications in the app and by email | W-4 | One event sends one message. People can turn each kind off |
| W-9 | Branded report from real platform numbers, link and PDF | W-7 | Missing numbers say so |
| W-10 | Five-client test and demo | all above | The script below passes on staging |

### The five-client test (W-10)

Automated in Playwright against test doubles of the platforms, then done once by hand with real accounts:

1. Register an agency and verify the email.
2. Create five clients, each with a brand kit using different colours, caption styles and logos. (Own fonts per brand are not possible yet: the renderer has fixed ones.)
3. Invite two editors, one assigned to clients 1 to 3 and the other to 3 to 5, and a reviewer.
4. Each editor uploads videos. The first cannot see client 5, in the app or through the API.
5. Rendered clips carry the right brand. Checked by comparing frames, not only settings.
6. The reviewer sends one clip back. The editor makes a new version.
7. Each client approves on a phone through their own link. One asks for changes.
8. An edit after approval cancels it, and its scheduled post does not go out.
9. Approved clips publish to each client's own account. One simulated platform failure recovers without a double post.
10. Five reports go out, each with its own branding and only its own numbers.
11. A second agency registers and can see none of it.

**Then stop and show Amit, and preferably two or three real agencies, before stage 5.**

## Later stages

| Stage | Pieces |
|---|---|
| 5 AI production | P-1 AI gateway, budgets and run log. P-2 speaker-aware crop. P-3 word-level captions and translation. P-4 explained clip scores. P-5 brand voice. P-6 Live Studio for sources the client owns or has rights to, subject to D-1 |
| 6 Analytics | N-1 scheduled collection and history. N-2 dashboards per client and campaign. N-3 learning per client. N-4 recommendations, only above a minimum sample. N-5 scheduled reports |
| 7 Commercial | C-1 Razorpay subscriptions and invoices, behind an interface that allows Stripe. C-2 upgrades, trials, failed payments. C-3 admin panel. C-4 terms, privacy, export and deletion. C-5 landing page |
| 8 Validation | V-1 load test. V-2 outside security test. V-3 recovery drill. V-4 accessibility audit. V-5 production readiness review |

Starting prices to test, kept in the `plans` table and not in code: Creator ₹999 to 1,499, Agency Starter ₹4,999, Growth ₹9,999 to 14,999, Scale ₹24,999 and up, Enterprise by quote.

## Outside approvals: start early

These depend on other companies and cannot be sped up by coding. Until each one lands, that feature is marked "Requires external configuration".

| Approval | Needed for | Notes |
|---|---|---|
| Google: OAuth verification and YouTube API audit | W-6, W-7 | Uploads have their own limit of [100 a day per project](https://developers.google.com/youtube/v3/determine_quota_cost), shared by all customers. More needs a [compliance audit](https://developers.google.com/youtube/v3/guides/quota_and_compliance_audits) |
| Meta: business verification and app review | W-6 | For accounts the developer does not own |
| TikTok: app audit | W-6 | Affects public posting |
| LinkedIn: Community Management API | After W-10 | Needs a registered company, a business email and two reviews |
| Razorpay account | C-1 | Business documents. Stripe in India is invite-only |
| Email domain | F-9 | Sender records on the product's domain |

Most need a website, a privacy policy and a business identity (D-3), so that is the first thing to settle.

## Main risks

| Risk | Answer |
|---|---|
| The engine breaks while it moves | Ports first, 100 tests unchanged, local edition kept |
| One customer sees another's data | Four independent layers and tests that cover new routes automatically |
| Platform approval is slow or refused | Apply early. "Download and post yourself" is always available |
| YouTube's daily upload limit | Audit early, queue fairly between workspaces, show the limit honestly |
| Rendering costs more than plans earn | Measure minutes per clip in F-8 before fixing prices |
| The interface takes over the project | 3D limited to U-6, budgets in CI |

## Remaining documents

| Document | Written in |
|---|---|
| `ENVIRONMENT_CONFIGURATION`, `TEST_STRATEGY`, `DEPLOYMENT_GUIDE` | Stage 2 |
| `UI_UX_GUIDELINES`, `COMPONENT_INVENTORY` | Stage 3 |
| `PRODUCT_REQUIREMENTS`, `USER_WORKFLOWS`, `INTEGRATION_SETUP` | Stage 4 |
| `SAAS_PLANS_AND_ENTITLEMENTS` | F-12, finished in stage 7 |
| `TEST_REPORT`, `KNOWN_LIMITATIONS`, `PRODUCTION_READINESS` | Stage 8, with limitations kept current from stage 2 |
