# Deployment guide, hosted edition

**Nothing is deployed yet.** The host is not chosen (D-2), so the parts that depend on it are marked. The image and the order of the steps below are tested in CI by `scripts/check_image.sh`. The local edition is installed as the [README](../README.md) says and needs none of this.

## What runs

| Part | Command, from the same image | How many |
|---|---|---|
| Migrations | `alembic upgrade head` | once per release, before the rest |
| API | the image's default command, port 8080 | 1 or more. Two processes (`API_PROCESSES`) are enough for about 150 people who click at the same time |
| Worker | `python -m app.modules.production.worker` | 1 per 4 CPUs, with 4 GB of memory and 60 GB of disk at `/work` |
| Courier | `python -m app.courier` | 1, small. It publishes the posts, sends the notification emails, collects the numbers, makes the regular reports and checks the connected social accounts. Without it, nothing is posted. It reads the videos from storage in pieces and needs no disk |

Outside of the image: PostgreSQL 16, private S3-compatible storage, an email provider, and a proxy that ends HTTPS. Redis is not needed.

## One server, with `deploy/`

`deploy/compose.yaml` runs all of it on one Linux server with Docker: the parts above, PostgreSQL, Caddy for HTTPS, and a nightly copy of the database. CI starts it, makes a backup, destroys the data and brings it back (`scripts/check_deploy.sh`). It was never run on a rented server. The same image also runs at a host that manages the database and the containers.

1. **Before:** a domain that points to the server, ports 80 and 443 open, a private bucket at a storage provider, an email provider. 4 CPUs and 8 GB of memory for one worker.
2. **Image:** `docker build -f Dockerfile.hosted -t clipforge-hosted .`
3. **Settings:** in `deploy/`, copy `.env.example` to `.env` and `app.env.example` to `app.env`, fill them in, and `chmod 600` both. Git ignores them. Keep a second copy of `CREDENTIAL_KEYS` in a safe place, apart from the backups.
4. **Start:** `docker compose up -d --wait`. The tables and the app's login are made first.
5. **Storage:** `docker compose exec api python -m app.core.storage`, once.
6. **Try it:** register, confirm the email, make a workspace.
7. **Administrator:** make an account, then on the server:

   ```bash
   docker compose run --rm -e CREDENTIAL_KEYS="$(sed -n 's/^CREDENTIAL_KEYS=//p' app.env)" migrate python scripts/make_admin.py you@example.com
   ```

   It prints a secret for an authenticator app. The area is at `/admin`.
8. **Watch it:** have an uptime service that writes to you ask `https://<domain>/health` and `https://<domain>/health/work` every minute. The first says whether the site answers, the second whether videos are made and posts are sent, and its answer names the problem. Watch the disk with the host's own alarm. `/admin` shows the details.

**Development, staging and production** are apart. Development is `scripts/dev_hosted.py`, which makes everything up. Staging and production each get their own files, database, bucket, keys and platform apps, with Razorpay's test keys on staging. On one server: `APP_ENV=staging-app.env BACKUPS=./staging-backups HTTP_PORT=8081 HTTPS_PORT=8443 docker compose -p clipforge-staging --env-file staging.env up -d`.

## Each release

1. `docker compose run --rm --no-deps backup sh /backup.sh`
2. Build the new image under a new name, and put that name in `IMAGE`.
3. `docker compose up -d --wait`. Migrations run first, and must work with the code that is still running. A stopped worker hands its job back within seconds and loses no attempt.

**Going back:** put the old image's name in `IMAGE` and start again. Only undo a migration (`alembic downgrade -1`) if the old code can't run with the new tables, because undoing can delete data.

## Backups

- Every night at 02:30 UTC a copy lands in `deploy/backups`, kept for 14 days (`BACKUP_DAYS`, 30 at most: the privacy page says so). **Bring them to another place too,** encrypted. A copy on the same server doesn't survive the server.
- The videos are not in it. Turn on versions in the bucket, and have old versions deleted after 30 days at most.
- **Bringing one back:** `./restore.sh backups/<file>`. It first saves how things are now. Workspaces that were erased since that copy are marked as deleted again, and the courier erases them. Accounts that people deleted have to be deleted again by hand. On a new server, `erased_workspaces` is not known, so keep that list with the backups: it is in every newer copy.
- Try it before the first customer, and twice a year.

## Safety

- Workers open files from strangers. The image runs as a normal user. Give workers no route to the internal network except the database and storage, and none to the host's metadata address. The compose file keeps the database's network closed and gives every container a read-only disk and no rights. Blocking the metadata address *depends on the host*.
- Only the proxy may reach port 8080.
- Workers download the speech model from huggingface.co on first use. Keep `/work/models`, or every new worker downloads it again.

## Still to do in F-11

- Choose the host, and do the steps above there once.
- Bring the backups to another place, and restore one there.
- An account at an uptime service for `/health` and `/health/work`, and an alarm for the disk. Collecting the errors of all parts in one place is not built.
- Try a paid storage provider, a real mail provider, and speech recognition in a worker, and measure its speed.
