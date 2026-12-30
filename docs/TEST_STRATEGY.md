# Test strategy

## What runs

| Kind | Where | Needs |
|---|---|---|
| Engine and local edition | most of `tests/` | ffmpeg |
| Same behaviour on SQLite and PostgreSQL | `test_engine_contract.py` | PostgreSQL for the second half |
| Hosted edition, through its API | `test_accounts`, `test_workspaces`, `test_credentials`, `test_uploads`, `test_content`, `test_plans` | PostgreSQL |
| Workers | `test_jobs.py` starts real worker processes and kills them | PostgreSQL, ffmpeg |
| Web app in a real browser | `web/e2e/`: the whole hosted edition, with accessibility rules on every page. Any script error, or anything the security policy refuses, fails the test | PostgreSQL, ffmpeg, Node 22 |
| Docker images | `scripts/check_image.sh`: builds the hosted image, migrates a database, starts the API and a worker | Docker |
| Setup for a server | `scripts/check_deploy.sh`: starts `deploy/` with HTTPS, makes a backup, destroys the data and brings it back | Docker |
| Payments, leaving, admin area | `test_billing`, `test_leaving`, `test_platform` | PostgreSQL |
| Database rules | `test_tenancy.py`: isolation, and that models and migrations agree | PostgreSQL |

```bash
export TEST_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost/postgres   # may create databases and roles
pytest                          # everything, about 20 minutes
pytest tests/test_plans.py      # one file
```

The web app, from `web/` after `npm ci`:

```bash
npm run check && npm test       # types, lint, unit tests
npm run build && npm run e2e    # browser tests. First time: npx playwright install chromium
```

Without `TEST_DATABASE_URL`, the hosted tests are skipped on your computer. In CI they always run, in four parts.

## Rules

- **Real things where possible:** real PostgreSQL, real ffmpeg on generated videos, real processes, and an S3 server on the same machine (moto). Results are checked in the output, for example the colour of pixels in a rendered clip.
- **Stand-ins only for outside services:** YouTube, Instagram, Facebook, TikTok, Telegram, AI providers and email. A stand-in proves our side, not theirs. The status table says "Requires external configuration" until the real one was tried.
- **Tests that catch what someone forgets:** every route must check the session and the workspace, every table with `org_id` must be protected, the role table in the documentation is itself the test, and a new test file is picked up by CI without a change.
- **Races are tested as races:** two owners removing each other, eight requests for the last two places, five workers for two jobs.
- **Every fixed bug gets a test** that fails without the fix.

## Not covered yet

| Gap | When |
|---|---|
| Speech recognition in the hosted worker, and its speed | F-11, on the chosen host |
| A paid storage provider, a real mail provider, the password leak service | F-11 |
| Restoring a backup | F-11 |
| A person trying the web app with a screen reader | End of stage 3 |
| Safari and Firefox | Stage 8 |
| Real posting to each platform | Stage 4, needs approved platform apps |
| Many customers at the same time | Stage 8 |
