# Test report

The final run of stage 8, 30 December 2026. What is tested and how is in [TEST_STRATEGY.md](TEST_STRATEGY.md), the state before the change to a platform in [BASELINE_TEST_REPORT.md](BASELINE_TEST_REPORT.md), and what this means for a launch in [PRODUCTION_READINESS.md](PRODUCTION_READINESS.md).

**In short:** everything that can be tested without a server, a business and outside accounts passes. YouTube, Meta, TikTok, Google Drive, Razorpay, AI providers, email and storage were stand-ins in every test.

## Automated tests

They run in CI on every pull request, and a change is merged only when all pass.

| Part | Result |
|---|---|
| Python tests, in four parts, with real PostgreSQL, ffmpeg and worker processes | 705 passed |
| Browser tests in Chromium, the whole hosted edition, with accessibility rules | 26 passed |
| Accounts, the five-client test, editor, review and portal in Safari's engine (WebKit) and in Firefox | 11 passed in each |
| Types, lint, module borders, the web client matches the API, sizes of the pages | passed |
| Known vulnerabilities in what is installed (`pip-audit`, `npm audit`), secrets in the whole history | none found |
| `deploy/`: start with HTTPS, make a backup, destroy the data, bring it back | passed |

**The first milestone.** `web/e2e/five-clients.spec.ts` goes the whole way in a browser: an agency registers, sets up five clients with five brands and accounts, invites two editors and a reviewer, uploads and renders, reviews, gets approvals from five clients on a phone, posts, survives a failing platform without a double post, and sends five branded reports. A second agency sees none of it.

## Many people at the same time

`scripts/load_test.py` with 100 made-up agencies, 100,000 clips, on 4 CPUs that the API, the database and the load shared. Each person opens pages like a real one, with a pause between them.

| People clicking at once | API processes | Half of the answers within | 95% within |
|---|---|---|---|
| 50 | 1 | 79 ms | 254 ms |
| 100 | 1 | 690 ms | 1.4 s |
| 150 | 1 | 3.1 s | 6.8 s |
| 50 | 2 | 31 ms | 79 ms |
| 100 | 2 | 45 ms | 137 ms |
| 150 | 2 | 125 ms | 621 ms |

- One process answers about 40 requests a second. The limit is the processor, not the database. So `deploy/` now starts two, which used 424 MB together.
- Before this, about a third of a page's time went into signing the links of cover pictures. They are kept for a while now.
- With two processes, no request failed. With 200 agencies and 200,000 clips, one process and before that change, 50 people waited 68 ms (half) and 353 ms (95%).
- **Queue:** with 10,000 waiting videos in 200 workspaces, a worker finds its next job in 10 to 15 ms.
- Not measured: a real network, a real server, more than 300 people.

## A one-hour video

1920 × 1080 at 30 pictures a second, 2.3 GB, made by a test pattern. Four clips of 44 s, vertical, with every effect. 4 CPUs, **without speech recognition**, because the model could not be downloaded there. A test pattern moves everywhere and is harder to compress than people talking.

| | One worker, one video | Two workers, one video each |
|---|---|---|
| Finding the moments | 2 min 49 s | 4 min 57 s |
| Each clip | 91 s | 155 s |
| Everything | 8 min 55 s | 15 min 16 s for both |
| Most memory, for each worker | 1.2 GB | 1.4 GB |

Two workers on the same 4 CPUs do the same work in 14% less time. So: one worker for each 4 CPUs, and more computers rather than more workers. Each finished clip takes about 15 MB of storage with this picture.

## Failures on purpose

| What | Result |
|---|---|
| Worker killed in the middle of a render | Another one takes over. Nothing is lost or made twice (`test_jobs.py`) |
| Database away for 20 s in the middle of a render | The job finishes by itself. People get "try again in a moment", stay signed in, and the pages go on alone (`test_recovery.py`) |
| Storage away for 20 s in the middle of a render | The same. No file is left over |
| Courier killed after each request to each platform, or the answer lost | Exactly one post, every time (`test_posts.py`) |
| Data destroyed | The nightly copy brings it back, and workspaces that were erased since stay erased (`check_deploy.sh`) |
| A broken backup file | Refused before anything is touched |

## Accessibility

- The automated WCAG 2.2 AA rules pass on every page the tests open, on a computer and a phone.
- `web/e2e/access.spec.ts` opens 38 pages. At 400% and 200% nothing is cut off or scrolls to the side, also with the wide spacing of WCAG 1.4.12. Every stop of the Tab key can be seen and shows its focus. Each page has one main heading, no level left out, and a title.
- Not done: a person with a screen reader, and people who depend on any of this.

## Security

All modules of the hosted edition were read again. The list is in [SECURITY_REVIEW.md](SECURITY_REVIEW.md#4-final-review-stage-8). No way from one agency or client into another was found. This is our own look at our own work and doesn't replace a test from outside.

## What stage 8 found and fixed

| Found | How |
|---|---|
| Safari can't sign in on `http://localhost`, because it drops secure cookies there | On Amit's Mac |
| In Safari, leaving a page while it still loads could bring people back to it | Browser tests in WebKit |
| The payment provider's keys were visible to the process that opens strangers' videos, which could also read the worker's memory | Reading |
| Error 500 while the database or storage is away | Cutting them off |
| A killed worker left half of a download on its disk for good | Reading |
| Accounts never confirmed, ended sessions and old links were kept forever | Reading |
| No general limit on requests | Reading |
| Nobody outside could be told that the workers or the courier stopped | The definition of done |
| The privacy page left out a cookie and the technical log | Reading |
| In Windows' high contrast mode, bars and the chosen button couldn't be seen | Looking at pictures |
| One API process was too few for 100 people | Load test |
| Firefox without a graphics card downloaded the 3D scene for nothing | Browser tests in Firefox |

## Run it again

```bash
export TEST_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost/postgres
pytest
(cd web && npm run build && npm run e2e)
python scripts/load_test.py --agencies 100 --people 150 --processes 2
```
