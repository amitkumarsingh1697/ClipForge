#!/usr/bin/env bash
# Runs deploy/ as docs/DEPLOYMENT_GUIDE.md says, on this computer: start, HTTPS, backup, damage, restore. Needs the image clipforge-hosted.
set -euo pipefail
cd "$(dirname "$0")/.."
work=$(mktemp -d)
cp -r deploy/. "$work" && cd "$work"
cat > .env <<X
DOMAIN=localhost
DB_OWNER_PASSWORD=$(openssl rand -hex 24)
DB_APP_PASSWORD=$(openssl rand -hex 24)
HTTP_PORT=18080
HTTPS_PORT=18443
X
echo "CREDENTIAL_KEYS=k1:$(openssl rand -base64 32)" > app.env
export COMPOSE_PROJECT_NAME=cf-deploy-check
trap 'docker compose logs --tail 15 api migrate > last.log 2>&1; docker compose run --rm --no-deps -T backup sh -c "rm -f /backups/*" > /dev/null 2>&1; docker compose down -v -t 5 > /dev/null 2>&1; rm -rf "$work"' EXIT
docker compose up -d --wait --wait-timeout 180 api proxy worker courier backup || { docker compose logs --tail 30; exit 1; }
has() { grep "$1" > /dev/null; }  # not grep -q: it stops reading early, and pipefail blames whoever still writes
web() { curl -sfk --connect-to localhost:443:127.0.0.1:18443 "https://localhost$1"; }
for _ in $(seq 20); do web /health && break; sleep 1; done
web /health | has ok
web / | has '<div id="root">'
web /api/v1/site | has '"selling":false'
sql() { docker compose exec -T db psql -v ON_ERROR_STOP=1 -qtAU postgres -d clipforge -c "$1"; }
for _ in $(seq 40); do [ "$(sql "SELECT count(DISTINCT kind) FROM heartbeats")" = 2 ] && break; sleep 1; done
[ "$(sql "SELECT count(DISTINCT kind) FROM heartbeats")" = 2 ]  # a worker and the courier
web /health/work | has '"status":"ok"'
docker compose exec -T worker sh -c 'env; ! env | grep -q MIGRATION' > /dev/null  # the owner's login stays away from the videos
sql "INSERT INTO users (email, name) VALUES ('kept@example.com', 'Kept')
     ; INSERT INTO organizations (id, name, slug, deleted_at) VALUES ('00000000-0000-0000-0000-000000000001', 'Gone', 'gone', now() - interval '20 days')"
sql "UPDATE users SET email_verified_at = now()"
docker compose run --rm -T -e CREDENTIAL_KEYS="$(sed -n 's/^CREDENTIAL_KEYS=//p' app.env)" migrate python scripts/make_admin.py kept@example.com | has "otpauth://"
docker compose run --rm --no-deps -T backup sh /backup.sh
copy=$(ls backups/*.dump | tail -1)
sql "DELETE FROM users; DELETE FROM organizations; INSERT INTO erased_workspaces VALUES ('00000000-0000-0000-0000-000000000001', now(), now())"
docker compose run --rm --no-deps -T backup sh -c "echo broken > /backups/broken.dump"
YES=1 ./restore.sh backups/broken.dump && exit 1  # refused before anything is touched
sql "SELECT 1 FROM erased_workspaces" | has 1
YES=1 ./restore.sh "$copy"
[ "$(sql "SELECT email FROM users")" = kept@example.com ]
[ "$(sql "SELECT count(*) FROM organizations WHERE deleted_at > now() - interval '30 days'")" = 0 ]  # due to be erased again
for _ in $(seq 60); do web /health && break; sleep 1; done
web /health | has ok
echo "The deployment works, and a backup comes back."
