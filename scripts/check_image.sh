#!/usr/bin/env bash
# Builds the hosted image and starts it the way docs/DEPLOYMENT_GUIDE.md says, with a throwaway database.
set -euo pipefail
cd "$(dirname "$0")/.."
docker build -q -t clipforge-hosted -f Dockerfile.hosted .
docker network create cf-check > /dev/null
trap 'docker rm -f cf-db cf-api cf-worker cf-courier > /dev/null 2>&1; docker network rm cf-check > /dev/null' EXIT
docker run -d --name cf-db --network cf-check -e POSTGRES_PASSWORD=pw postgres:16-alpine > /dev/null
for _ in $(seq 60); do docker exec cf-db pg_isready -h 127.0.0.1 -qU postgres && break; sleep 1; done
docker run --rm --network cf-check -e MIGRATION_DATABASE_URL=postgresql+psycopg://postgres:pw@cf-db/postgres \
    clipforge-hosted alembic upgrade head
docker exec cf-db psql -qU postgres -c "CREATE ROLE api LOGIN PASSWORD 'pw' IN ROLE clipforge_app"
settings=(--network cf-check -e DATABASE_URL=postgresql+psycopg://api:pw@cf-db/postgres
          -e PUBLIC_URL=https://app.example.com -e "CREDENTIAL_KEYS=k1:$(openssl rand -base64 32)")
docker run -d --name cf-api "${settings[@]}" -p 127.0.0.1:8080:8080 clipforge-hosted > /dev/null
docker run -d --name cf-worker "${settings[@]}" clipforge-hosted python -m app.modules.production.worker > /dev/null
docker run -d --name cf-courier "${settings[@]}" clipforge-hosted python -m app.courier > /dev/null
for _ in $(seq 60); do curl -sf http://127.0.0.1:8080/health && break; sleep 1; done
curl -sf http://127.0.0.1:8080/health > /dev/null || { docker logs cf-api; exit 1; }
curl -sf -H "Host: app.example.com" http://127.0.0.1:8080/sign-in | grep -q '<div id="root">'  # the web app
sleep 3
docker logs cf-worker 2>&1 | grep "is ready" || { docker logs cf-worker; exit 1; }
docker logs cf-courier 2>&1 | grep "is ready" || { docker logs cf-courier; exit 1; }
[ "$(docker exec cf-api id -u)" = 10001 ]
docker exec cf-worker ffmpeg -v error -f lavfi -i testsrc=d=1 -vf ass=/dev/null -f null - 2>&1 | grep -c "No such filter" && exit 1
docker stop -t 20 cf-worker > /dev/null
[ "$(docker inspect -f '{{.State.ExitCode}}' cf-worker)" = 0 ]
echo "The hosted image works."
