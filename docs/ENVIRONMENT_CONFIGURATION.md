# Environment configuration

How to put all of this on a server is in [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md). Settings of the local edition are in the [README](../README.md#10-settings-env). This page covers the hosted edition. **The local edition needs none of this.**

## Try it on your computer

```bash
pip install -r requirements-dev.txt                 # and ffmpeg, PostgreSQL 16 or newer, Node 22
(cd web && npm ci && npm run build)
export DEV_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost/postgres   # may create databases and roles
python scripts/dev_hosted.py                        # then open http://localhost:8080
```

This starts the API with the web app, a worker and a small storage server, and prints the links of the emails it would send. Everything is removed when it stops.

To work on the pages, start it with `--public-port 5173`, run `npm run dev` in `web/`, and open http://localhost:5173. After changing the API, run `npm run api`: it renews the web app's client.

## Database

PostgreSQL 16 or newer, with two logins:

| Setting | Login | Used by |
|---|---|---|
| `MIGRATION_DATABASE_URL` | Owns the tables. Needs `CREATEROLE` for the first migration, or a `clipforge_app` role made beforehand | `alembic upgrade head`, before new code starts |
| `DATABASE_URL` | A member of `clipforge_app` and nothing else | The app |

The app refuses to start with a superuser, a role with `BYPASSRLS`, or the owner of the tables. PostgreSQL does not apply row-level security to those, so tenant isolation would be off without any sign.

```bash
pip install -r requirements-saas.txt
createdb clipforge
export MIGRATION_DATABASE_URL=postgresql+psycopg://owner:…@localhost/clipforge
alembic upgrade head
psql clipforge -c "CREATE ROLE clipforge_api LOGIN PASSWORD '…' IN ROLE clipforge_app"
export DATABASE_URL=postgresql+psycopg://clipforge_api:…@localhost/clipforge
```

## The API

```bash
export PUBLIC_URL=https://app.example.com      # http://localhost:8080 while developing
export MAIL_URL='smtp+starttls://user:password@smtp.example.com:587'
export MAIL_FROM='ClipForge <no-reply@example.com>'
uvicorn app.hosted:create_app --factory --port 8080
```

| Setting | Meaning |
|---|---|
| `PUBLIC_URL` | The address people open. Requests for another host, or changes sent from another site, are refused. The API does not start without it |
| `MAIL_URL` | `smtps://…:465` or `smtp+starttls://…:587`, from any email provider. Write special characters in the password as `%40` and so on. `file:///tmp/outbox` writes the emails to a folder while developing |
| `MAIL_FROM` | The sender. Its domain needs the provider's SPF and DKIM records, or the emails land in spam |
| `PASSWORD_BREACH_CHECK` | On by default. Sends the first 5 characters of a new password's SHA-1 to `api.pwnedpasswords.com`, never the password. If that service is down, the check is skipped |
| `FORWARDED_ALLOW_IPS` | The proxy's address, read by uvicorn. Without it, every visitor seems to come from the proxy and they share one sign-in limit |
| `WEB_CONCURRENCY` | Processes that answer, read by uvicorn. 1 by default, and 2 in `deploy/` (`API_PROCESSES`). One answers about 40 requests a second: [TEST_REPORT.md](TEST_REPORT.md#many-people-at-the-same-time) |
| `CREDENTIAL_KEYS` | Master keys for stored credentials, newest first, as `id:key`. Make one with `echo "k1:$(openssl rand -base64 32)"`. Keep it in the host's secret store **and** in a second safe place: without it, stored credentials are lost |
| `STORAGE_BUCKET`, `STORAGE_ACCESS_KEY`, `STORAGE_SECRET_KEY` | A private bucket at any S3-compatible provider, and a key for that bucket only |
| `STORAGE_ENDPOINT`, `STORAGE_REGION` | The provider's address, for example `https://<account>.r2.cloudflarestorage.com` with region `auto`. Empty endpoint for AWS, with the real region |
| `HOSTED_MAX_UPLOAD_GB` | Largest single file, 10 by default |

After setting up storage, run `python -m app.core.storage`. It checks that files can be written, lets the site upload to the bucket, and has the provider throw away unfinished uploads. Uploads use Amazon's multipart rules, which AWS, R2, Backblaze B2 and MinIO follow. They were tested with versitygw and moto, not yet with a paid provider.

**Changing the master key:** put the new one first (`k2:…,k1:…`), restart, run `python -m app.modules.credentials.rotate`, and remove the old one when it says so.

Without `MAIL_URL`, nobody can register, and the API says so. **Still needed before real use:** an account at an email provider and a domain.

### Limits on requests

Sign-in, invitations, links and uploads have their own limits, counted in the database. On top of that, `app/core/traffic.py` stops floods: one browser gets 20 requests a second and 200 at once, and one internet address 100 a second and 1,000 at once. Who is over it gets 429 with `Retry-After`. Each process counts for itself, so with two processes twice as much can pass.

### Is it running?

| Address | Answers 503 when | Ask it |
|---|---|---|
| `/health` | The API or the database is away | From the load balancer, and every minute from an uptime service |
| `/health/work` | No worker or no courier runs, a video waits for more than 30 minutes though nothing else of its workspace runs, or a post is 15 minutes late. It names which, and nothing else | Every minute from the uptime service |

When the database or the storage is away, people get 503 with "Please try again", and the pages ask again by themselves.

### Notification emails

```bash
python -m app.courier      # needs the same settings as the API
```

It looks for due emails every two seconds. Events within `NOTICE_DELAY_S` (60) share one email, and what was read in the app by then is not sent. A refused email is tried five times. When it is unclear whether an email left, it is not sent again. Without the courier or `MAIL_URL`, notifications are only shown in the app.

### Publishing

The courier also publishes. It looks for due posts every two seconds and sends up to three at the same time. It also asks the platforms how the published posts are doing, learns once a day what works for each client, and makes the regular reports. After a break it makes only the newest report of each schedule. `YOUTUBE_INSIGHTS` (0) lets it learn from YouTube's numbers too, see [INTEGRATION_SETUP.md](INTEGRATION_SETUP.md#what-may-be-done-with-the-numbers). Several couriers can run side by side.

- **A platform is away:** tried again after 1, 2, 5 and then every 10 minutes, for two hours. Then the post fails and people are told.
- **The courier was off** for more than two hours at the planned time: the post is not sent late, it fails and people are told.
- **Deploying:** on SIGTERM no post begins its last step any more. The next courier goes on where this one stopped.

### Social platforms

How to get these values is in [INTEGRATION_SETUP.md](INTEGRATION_SETUP.md). The API and the courier need them. Without them, the platform's button is off and says so.

| Setting | Meaning |
|---|---|
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | YouTube and Google Drive. For Drive the workers need them too |
| `GOOGLE_PICKER_KEY` | Google Drive. An API key that browsers see |
| `META_APP_ID`, `META_APP_SECRET`, `META_LOGIN_CONFIG_ID` | Instagram and Facebook. The last one only with a configuration of Facebook Login for Business |
| `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET` | TikTok |
| `PLATFORMS_TEST_URL` | Stand-ins for all platforms, for development. Only an address on the same computer is accepted |

### AI on your own computer

| Setting | Meaning |
|---|---|
| `LOCAL_AI` | AI servers that belong to whoever runs ClipForge: `ollama=http://localhost:11434,lmstudio=http://localhost:1234/v1`. `openai=…` is any other server with that interface, such as llama.cpp. Every workspace can then choose them under Settings, AI, without a key. The API and the workers need the setting, and both have to reach the address. Empty on a rented server, unless it has a model of its own |

People can never type an address themselves, because the server would then open it for them.

### Videos from links

| Setting | Meaning |
|---|---|
| `VIDEO_LINKS` | `1` lets people add videos with a link to YouTube, Twitch and other sites, and watch live streams. 0 by default. Live streams are watched by workers of their own: `python -m app.modules.production.worker --live`, one for each stream at the same time |

**Leave it off on a server for customers** until YouTube has approved it or Amit decides otherwise (D-1): YouTube's rules forbid storing its videos, and breaking them puts the permission to upload at risk. It is meant for ClipForge on one's own computer. The API and the workers need the setting.

The worker downloads through a small proxy of its own (`app/core/filter_proxy.py`), which reaches only the web's ports on the public internet. YouTube changes often: when links stop working, update `yt-dlp`.

### Payments

The API and the courier need them. Without all three Razorpay values nothing is sold: new workspaces get the Preview plan, and nobody is on trial or paused. Setting them up later leaves existing workspaces on Preview.

| Setting | Meaning |
|---|---|
| `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET` | From Razorpay. With a key that begins with `rzp_test_`, every page about payments says that no real money moves |
| `RAZORPAY_WEBHOOK_SECRET` | A long random text that you also enter at Razorpay |
| `TRIAL_DAYS` | 14 by default |
| `SELLER_NAME`, `SELLER_ADDRESS`, `SELLER_EMAIL` | Who sells ClipForge, on invoices and on the public pages |
| `SELLER_GSTIN` | With it, 18% GST is added to the prices. Without it, no tax |
| `SELLER_SAC` | The service code on GST invoices |
| `TERMS_VERSION` | The date of the terms and the privacy page, such as `2027-03-01`. Set it once a lawyer has checked both. Until then they say that they are drafts |

### How accounts work

- The session is a random value in a `__Host-` cookie. On `http://localhost` the cookie has a plain name, because Safari keeps no secure cookies there. The database holds only its hash. It ends after 7 days without use, or after 30 days.
- Changing requests also need the `X-CSRF-Token` that signing in and `GET /me` return.
- Confirming an email needs the emailed link **and** the password, so nobody can prepare an account on someone else's address.
- An account whose email is not confirmed within 7 days is deleted, and so are ended sessions and old links. The courier does it once an hour.
- Attempts are counted in PostgreSQL, not in Redis as first planned. The traffic is small, and the API then needs one service less.

## Workers

```bash
python -m app.modules.production.worker      # needs the same settings as the API, and ffmpeg
```

Start one for each video that should be processed at the same time. They need no coordination and no separate scheduler: jobs wait in PostgreSQL, and each worker looks there once a second. Clean-up runs in every worker.

| Setting | Meaning |
|---|---|
| `WORK_DIR` | The worker's own disk, `/tmp/clipforge` by default. Scratch folders are removed after each job |
| `SOURCE_CACHE_GB` | Source videos kept there for the next clips of the same video, 20 by default |
| `HOSTED_MAX_VIDEO_HOURS` | Longest video, 6 by default |
| `JOB_TIMEOUT_MIN` | A job that takes longer is stopped, 120 by default |

- **A worker dies:** another one starts its job again after at most a minute and a half. Three attempts, then the job fails with a reason and can be retried.
- **Deploying:** SIGTERM hands the running job back at once, and it does not count as an attempt.
- **Untrusted videos** are opened in a child process that has no passwords or keys in its environment. Run workers as a normal user, without a route to the internal network except the database and storage (F-11).

- **Files are cleaned up** by the workers. Source videos go after the workspace's `retention_days` (90 by default), and finished clips stay until someone deletes them. When a clip, a video, a logo or a whole client is deleted, the database notes the files in `unused_files` and a worker removes them within a minute.
- **AI:** the job's process gets the workspace's own AI key in memory. ffmpeg, which opens the untrusted video, does not get it.

**Capacity**, measured on 4 virtual CPUs with a worst-case moving picture and all effects on, without speech recognition: finding the moments in a 70-second 1080p video took 7 s. One vertical 1080 × 1920 clip of 40 s took 77 s and 1.3 GB of memory. ffmpeg uses all CPUs, so a second worker on such a machine adds little. Speech recognition comes on top and is not measured yet. A one-hour video, and two workers side by side: [TEST_REPORT.md](TEST_REPORT.md#a-one-hour-video).

## Adding a table

1. Write the model in its module. If the row belongs to a workspace, inherit `TenantOwned` and import it in `app/modules/all_models.py`.
2. Write the migration by hand in SQL. Give it `UNIQUE (org_id, id)`, reference parents by `(org_id, parent_id)`, and call `enable_tenant_rls('table')`.
3. Run the tests. They fail if the model and the migration differ, or if the table is not protected.

## Tests

```bash
export TEST_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost/postgres   # may create databases and roles
pytest tests/test_tenancy.py
```

Each run makes its own database and removes it. Without the setting these tests are skipped on your computer. In CI they always run.
