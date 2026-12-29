# Deployment guide, hosted edition

**Nothing is deployed yet.** The host is not chosen (D-2), so the parts that depend on it are marked. The image and the order of the steps below are tested in CI by `scripts/check_image.sh`. The local edition is installed as the [README](../README.md) says and needs none of this.

## What runs

| Part | Command, from the same image | How many |
|---|---|---|
| Migrations | `alembic upgrade head` | once per release, before the rest |
| API | the image's default command, port 8080 | 1 or more |
| Worker | `python -m app.modules.production.worker` | 1 per 4 CPUs, with 4 GB of memory and 60 GB of disk at `/work` |
| Courier | `python -m app.courier` | 1, small. It publishes the posts, sends the notification emails, collects the numbers, makes the regular reports and checks the connected social accounts. Without it, nothing is posted. It reads the videos from storage in pieces and needs no disk |

Outside of the image: PostgreSQL 16, private S3-compatible storage, an email provider, and a proxy that ends HTTPS. Redis is not needed.

## First time

1. **Database.** Create it, run the migrations with the owner's login, and make the app's own login. The commands are in [ENVIRONMENT_CONFIGURATION.md](ENVIRONMENT_CONFIGURATION.md#database).
2. **Settings.** Put them in the host's secret store. The API and the courier need all of them, workers the same without `MAIL_URL`. Keep `CREDENTIAL_KEYS` in a second safe place too: without it, customers' stored keys are lost.
3. **Storage.** Make a private bucket and a key for it alone, then run `python -m app.core.storage`.
4. **Image.** `docker build -f Dockerfile.hosted -t clipforge-hosted .`
5. **Start** the API, the workers and the courier. `/health` answers `{"status":"ok"}` when the API reaches its database.
6. **Proxy.** Send the public address to port 8080, keep the `Host` header, and set `FORWARDED_ALLOW_IPS` to the proxy's address.
7. **Try it:** register, confirm the email, make a workspace.

## Each release

1. Back up the database.
2. Run the migrations. They must work with the code that is still running.
3. Replace the API, then the workers and the courier. A stopped worker hands its job back within seconds and loses no attempt. Give it 20 seconds before it is killed.

**Going back:** start the previous image. Only undo a migration (`alembic downgrade -1`) if the old code can't run with the new tables, because undoing can delete data.

## After bringing back a backup

Workspaces that were erased since the backup are there again. Compare with the list of the newer database, if it can still be read (`SELECT workspace FROM erased_workspaces`), or with the courier's log ("was erased"). Their `deleted_at` is still set, so the courier erases them again by itself when it runs. Accounts that people deleted have to be deleted again by hand.

## Safety

- Workers open files from strangers. The image runs as a normal user. Give workers no route to the internal network except the database and storage, and none to the host's metadata address. *Depends on the host.*
- Only the proxy may reach port 8080.
- Workers download the speech model from huggingface.co on first use. Keep `/work/models`, or every new worker downloads it again.

## Still to do in F-11

- Choose the host, then write its exact steps here.
- Backups with a restore that was really done once.
- Monitoring: errors, waiting jobs, disk space, and a message to someone when these are bad.
- Try a paid storage provider, a real mail provider, and speech recognition in a worker, and measure its speed.
