# System architecture

Proposal from Phase Zero, 28 December 2026. Sections marked **Today** describe commit `8e9e869`. Everything else is the target and is not built yet; [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md) says what exists.

## 1. Today

One Python package. `app.cli serve` runs everything in one process on a Mac. `docker-compose.yml` runs the same code as an API, two Celery workers and a Telegram poller around Redis.

```
Browser page ─┐
Telegram bot ─┼─> pipeline.py ─> services/* (detect, transcribe, edit, publish)
CLI ──────────┘        │
                       └─> jobs.sqlite3 · settings.json · campaigns.json · learned.json · secrets/*.json · media folders
```

`pipeline.py` (1,470 lines) mixes three jobs: deciding what happens next, calling the engine, and reading global state. The services are mostly clean functions over file paths, which is why they can be kept.

## 2. Decisions

| # | Decision | Why | Rejected |
|---|---|---|---|
| A-1 | Modular monolith, one Python codebase and one image with several commands | One team and one database. Modules can be split out later | Microservices |
| A-2 | Keep FastAPI and the engine. Do not rewrite the engine | It works and has 100 tests | Rewrite in another language |
| A-3 | PostgreSQL 16+, SQLAlchemy 2 and Alembic | Row-level security, composite keys, JSONB, `SKIP LOCKED` | Staying on SQLite; a hosted backend product |
| A-4 | Two editions from one codebase: `EDITION=local` (default) and `EDITION=saas` | Amit's Mac app must keep working throughout, with its data, bot and Ollama | Forcing Postgres on a personal install; a fork |
| A-5 | The engine reads its surroundings through ports, set per job | One seam, small diffs in tested code | Passing a tenant through every function; copying the engine |
| A-6 | The database owns job state, and workers of the hosted edition look there for work once a second. No Celery, Redis or scheduler process (changed in F-8: jobs take minutes, so a second of waiting costs nothing, and there are two services less to run) | Fixes stuck and doubled jobs (B-03, B-08) | Trusting the broker; Celery and Redis only to wake workers; a new workflow engine |
| A-7 | S3-compatible storage. Workers use a scratch folder | ffmpeg needs files, web servers must not hold them | Shared network disk |
| A-8 | Server-side sessions in a cookie | Instant revocation, nothing readable by script | JWT with refresh tokens |
| A-9 | New React and TypeScript front end built with Vite, served by the API under one origin | One origin keeps cookies and CSRF simple. The app sits behind a login, so server rendering adds nothing | Extending the single HTML file; Next.js |

## 3. Target

```
                 ┌────────────── reverse proxy (TLS) ──────────────┐
 Browser ───────>│  api: web app files + /api/v1                   │
 Client portal ─>└───────┬─────────────────────────────────────────┘
                         │                  signed URLs
   PostgreSQL <──────────┼───────────────> object storage <──── browser uploads directly
                         │                        ▲
                         │                        │
   worker-media  (ingest, transcribe, render) ────┤── egress proxy ──> video sources
   worker-live   (rolling buffers) ───────────────┘
   worker-io     (publish, analytics, email, reports) ──> platform APIs
```

`worker-media` handles untrusted files and has no platform credentials. `worker-io` has credentials and never opens untrusted media.

### Modules

```
app/
  core/        config, db session, tenancy context, security, storage, queue, errors, logging
  modules/     identity  workspaces  clients  brands  campaigns  content  review
               publishing  analytics  notifications  billing  ai_gateway  audit  admin
  engine/      context.py (the seam)
  services/    the existing engine, kept in place
  pipeline.py  existing orchestration, moved onto the ports
  static/      existing page (local edition)
web/           the new front end
migrations/    Alembic
```

Each module holds `models`, `schemas`, `service`, `routes` and `permissions`. A module calls another module's service and never its tables. An import-linter rule in CI enforces that, and also that `services/` never imports `modules/`.

## 4. The engine seam

Built in F-4, smaller than first planned. The engine has five connections to the outside, each at one place:

| Connection | Place | Local edition | Hosted edition |
|---|---|---|---|
| Settings and folder | `get_settings()` | `.env`, data folder | A copy with the job's own scratch folder |
| Job store | `get_store()` | SQLite | `production/store.py`: `source_videos` and `clips` of one client |
| Preferences | `runtime_settings.load()` | `settings.json` | Brand kit plus the workspace's AI key |
| Dispatch | `pipeline._dispatch()` | Own threads or Celery | A row in `processing_jobs` (F-8) |
| AI budget and log | `llm.chat_json()` | The log file | `ai_gateway.service.Ledger` (P-1) |

Campaigns, learned weights and platform tokens needed no port: they are files in the data folder, and a hosted job starts with an empty one. They move to the database with the features that need them (W-1, W-6, analytics).

An `EngineContext` holding them is stored in a `contextvars.ContextVar`. A worker sets it when it claims a job. In the hosted edition, using the engine without a context raises an error rather than falling back to something global.

One trap to handle: context variables do not follow work into new threads. The engine starts threads for chat readers, compilations and pools, so those must copy the context. The five module-level caches (`_store`, `_pools`, `_pending_flows`, `telegram_bot._pending`, `progress._last_write`) must hold nothing tenant-specific in the SaaS edition.

**Proof it worked:** the existing 100 tests pass unchanged on the local adapters, and a new contract suite runs the same scenarios on both adapters.

## 5. Jobs

1. The API writes the job row and its subject in one transaction, then sends a wake-up.
2. A worker claims it with `FOR UPDATE SKIP LOCKED` and takes a 60-second lease, renewed by a heartbeat.
3. Workers also poll, so a lost wake-up only costs seconds.
4. An expired lease goes back to the queue. Attempts back off, then the job is `dead` and shown to the workspace and to admins.
5. Every job has an idempotency key, and each step is safe to repeat. Clips are keyed by source, window and format.
6. Fair share: a claim skips workspaces already at their concurrency limit.

**Publishing** cannot be made exactly-once, because platforms offer no idempotency keys. The upload session or container id is saved before the final call. If a worker dies between that call and its answer, the post becomes `needs_check`: we look for it on the platform, or ask a person, and never retry blindly.

**Live** (local edition, `app/live.py`): a `Watch` writes its state into the job's `meta.live` every five seconds, with a limit on every list. The Live page shows that state, and a restart goes on from it. ffmpeg stops without an error both when a stream ends and when it is out of reach, so the site or the playlist is asked which of the two it was. Moments are rows of the kind `moment` with their own file. `tidy` deletes what nobody chose after `LIVE_KEEP_DAYS`, and the file behind clips that are published or rejected.

## 6. AI gateway

Built in P-1. Every request goes through `llm.chat_json()`, in both editions:

- A provider that is busy or unreachable is asked up to three times, with the wait it names. One that is too slow is asked twice.
- Each kind of answer has a check. An answer that is not usable is asked for once more.
- A setting that a model refuses (temperature, JSON mode, effort) is left out and the request is sent again.
- Then the backup model is asked, if the workspace chose one. When that fails too, the clip gets the texts made without AI.
- The prompt version is the start of the prompt's hash, so it can't be forgotten.

**Choosing moments** (P-4). `scoring.STRATEGIES` says what the clips are for. Strategies about action start from the sound, and the AI judges what is said in those parts. Strategies about speech read the whole video in pieces of 20 minutes, and the AI proposes moments. It scores five parts from 0 to 10; the strategy's weights make one score of them, in code, so the score can be explained. When the AI can't be used, or little is said, the sound decides. `python scripts/eval_ai.py claude/claude-haiku-5-5` shows how well a model does it.

**Following the speaker** (P-2). `reframe.find` makes a path `[[second, place], ...]`, with a place from 0 (left) to 1 (right). Two points at the same second are a jump. The path is kept in the clip's `engine_meta.crop_path`, `reframe.commands` turns it into orders for ffmpeg's `sendcmd`, so tease, jump cuts and slow replay take it along, and `placeAt` in the web editor draws the same path. What a person chose (`crop`, `crop_moves`) wins.

**Captions** (P-3). The words that were heard stay in `engine_meta.words`, in seconds of the original. `engine_meta.translation` holds the other language next to them, with the part of the original that it covers, so an edit only translates what is new and corrections stay. `subtitles.cues` makes the lines that the .srt and .vtt files use. The fonts of the app are in `app/assets/fonts` (open licences). `app/core/fonts.py` checks a brand's own font and gives it one fixed family name, so a font cannot pass for another. ffmpeg gets a folder with the fonts of this one clip, so no client's font is ever in reach of another client's clip.

**Before it goes out, and texts** (P-5). `checks.find` looks at what is already known about a clip and costs nothing: no AI is asked. It runs when somebody opens the clip, so a changed brand counts at once. `writing.write` gives the AI only the words that are said inside the clip, and `writing.is_quote` compares a quote with them word by word. A `write` job does it in the worker, which also draws the quote card with ffmpeg and the brand's font, colours and logo.

In the hosted edition the engine's fifth port, `EngineContext.ai`, checks the workspace's monthly limit before each request and writes an `ai_runs` row after it: purpose, model, outcome, tokens, time and cost, never the content. The cost is known only for models in `llm_prices.py`, and for OpenRouter, which reports it.

## 7. Dependency analysis

**Keep:** FastAPI, pydantic-settings, Celery, redis, httpx, numpy, librosa, soundfile, OpenCV, faster-whisper, PyAV (pinned below 19 on purpose), yt-dlp, Google API client.

**Remove:** `ffmpeg-python` (unused). Move `pytest` to development dependencies.

| Add | For | Stage |
|---|---|---|
| SQLAlchemy 2, Alembic, psycopg 3 | Database | 2 |
| argon2-cffi, cryptography | Passwords, credential encryption | 2 |
| boto3 | S3-compatible storage | 2 |
| structlog, sentry-sdk (optional at run time) | Logs and errors | 2 |
| uv lock file, ruff, mypy (new code), import-linter, pip-audit | Repeatable builds and CI | 2 |
| React, TypeScript, Vite, Tailwind | Web app | 3 |
| TanStack Router and Query | Routes, server state | 3 |
| Radix menu and tooltip | Only these two. Dialogs and lists are the browser's own, which need no style exception in the security policy | 3 |
| three | Sign-in and onboarding scene only, loaded on demand. Without React Three Fiber: one scene does not need it | 3 |
| Playwright | End-to-end tests | 3 |

yt-dlp has to stay current to keep working, so it gets a weekly automated update with its own test run. All others move through reviewed updates.

**Licences to clear before selling:** Homebrew and Debian builds of ffmpeg include GPL parts (x264). That is fine for running a service, and matters if the software is ever shipped to customers.

## 8. Backward compatibility

| Must keep working | How |
|---|---|
| `python -m app.cli serve`, `clip`, `live`, `poll`, `telegram-setup` | Local edition is the default and needs no Postgres, Redis or S3 |
| Existing `.env`, `jobs.sqlite3`, `settings.json`, `campaigns.json`, `learned.json`, `data/secrets/` | Local adapters read the same files in the same format |
| Current web page and its endpoints | Unchanged in the local edition. The SaaS API lives under `/api/v1`, and the old routes are not mounted in the SaaS edition |
| Telegram bot | Local edition only until notification channels are built |
| Ollama and local models | Local edition. Model files are never committed |
| Moving to hosted | `import-local` command: one workspace, one client, clips, history and learned model. Social accounts are reconnected, not copied |

The rule for every stage: the 100 baseline tests stay in CI and stay green.

## 9. Environments

| | Development | Staging | Production |
|---|---|---|---|
| Database, Redis, storage | Containers (MinIO for storage) | Managed, separate | Managed, backups with point-in-time recovery |
| Secrets | `.env` with throwaway values | Host secret store | Host secret store |
| Email and payments | Local mail catcher, provider test mode | Test mode | Live |

Nothing here depends on a particular host. The one real constraint is CPU: rendering plus Whisper needs steady compute, so workers should be sized from measurements taken in F-8. The host is chosen before F-11.
