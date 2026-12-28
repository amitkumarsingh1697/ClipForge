#!/usr/bin/env bash
# Rebuild the lock files. `scripts/lock.sh` keeps current versions, `scripts/lock.sh --upgrade` takes the newest.
# Do the upgrade every few weeks: yt-dlp stops working with sites when it gets old.
set -euo pipefail
cd "$(dirname "$0")/.."
lock() { uv pip compile "$1" --universal --python-version 3.12 --generate-hashes --quiet \
           --custom-compile-command scripts/lock.sh "${@:3}" --output-file "$2"; }
lock requirements-dev.txt requirements-dev.lock "$@"
lock requirements.txt requirements.lock --constraint requirements-dev.lock
lock requirements-saas.txt requirements-saas.lock --constraint requirements-dev.lock
