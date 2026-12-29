# Product requirements

What ClipForge for agencies must do, for whom, and how we know. State of each piece: [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md). How people move through it: [USER_WORKFLOWS.md](USER_WORKFLOWS.md).

## The promise

An agency registers, onboards its clients and their brands, turns long videos into short clips, gets them approved, publishes them and reports the result, without leaving ClipForge and without mixing up clients.

**First milestone:** one agency does all of that with five clients. It is a test that runs on every pull request: `web/e2e/five-clients.spec.ts`.

## Who it is for

| Person | Wants | Must never happen to them |
|---|---|---|
| Owner, admin | See what waits, who works on what, what it costs | A client's data reaches another client or agency |
| Account manager | Approvals without chasing, reports without copying numbers | Something unapproved is posted |
| Content manager | A filled calendar, a clear queue | A post goes out twice, or late without a word |
| Editor | Only their own work, the most urgent first, fast corrections | Lost work after a mistake or a broken connection |
| Reviewer | Decide quickly, with the moment and the version clear | Their approval counts for a version they never saw |
| Client | Watch and answer on a phone, without an account | Reading internal comments |

## Requirements of the first milestone

| Area | The product must | Checked by |
|---|---|---|
| Separation | Keep every workspace apart in the database itself, and every client apart from members who are not assigned | `test_tenancy.py`, `test_workspaces.py`: every route is called with another workspace's ids |
| Brands | Render each clip with its client's logo, colours and caption style | `five-clients.spec.ts` counts the colours in the frames |
| Production | Take uploads and picked files from Google Drive, show real progress, survive a crash, explain a failure | `test_jobs.py`, `test_uploads.py`, `test_drive.py` |
| Versions | Make every edit a new version, and keep the old ones | `test_clip_editor.py` |
| Approval | Tie a decision to exactly one version. Any edit takes it back | `test_review.py`, `test_portal.py` |
| Publishing | Post only what is approved, on the client's own account, once | `test_posts.py` breaks off after every single request |
| Reports | Show only numbers a platform gave. Say what is missing and why | `test_reports.py` |
| Accessibility | WCAG 2.2 AA by automated rules on every main page, on computer and phone; everything works by keyboard | `accessible()` in `web/e2e/` |
| Speed | 200 KB for the first load, 120 KB for a client's page, 3D only on sign-in | `web/scripts/budget.mjs` |

## Rules that no feature may break

1. No made-up number, progress, integration or button. Something that needs a key or an approval says so.
2. The server decides what someone may do. The screen only tidies.
3. A platform's error is told in words a person can act on.
4. When it is unclear whether something was posted or sent, a person looks. It is not tried again by itself.
5. The local edition keeps working without any of this: `python -m app.cli serve`.

## Not in it yet

| Left out | Why, and when |
|---|---|
| YouTube links and live clipping in the hosted edition | YouTube's rules put the permission to upload at risk (D-1). They stay in the local edition |
| Own fonts per brand | The renderer has fixed fonts. Caption styles differ per brand |
| LinkedIn, X, Threads, Pinterest | After the milestone. LinkedIn needs a registered company |
| Reports that go out on their own, history, dashboards | Stage 6 |
| Payments | Stage 7. Plan limits already hold, but their numbers are assumptions |
| Real accounts on YouTube, Meta, TikTok and Drive | Tested against stand-ins only. Needs the business entity and a domain (D-3): [INTEGRATION_SETUP.md](INTEGRATION_SETUP.md) |
