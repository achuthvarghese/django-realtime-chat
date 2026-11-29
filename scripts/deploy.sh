#!/usr/bin/env bash
# Deploy a released Relay version on the server (manual pull).
#
#   scripts/deploy.sh 1.2.3
#
# Pulls ghcr.io/<owner>/relay:<version>, runs `check --deploy` in it, starts
# redis, runs migrations, starts the app and waits for /healthz. Rolling back is deploying the previous
# version: scripts/deploy.sh 1.2.2. Run from the directory that holds
# docker-compose.prod.yml and .env.
set -euo pipefail

version="${1:-}"
if [[ ! "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+([-.][0-9A-Za-z.]+)?$ ]]; then
  echo "usage: $0 <version>   e.g. $0 1.2.3 (no leading v)" >&2
  exit 2
fi

cd "$(dirname "$0")/.."
[[ -f .env ]] || { echo "missing .env (copy .env.example, see docs/deploy.md)" >&2; exit 1; }

compose=(docker compose -f docker-compose.prod.yml)
export RELAY_VERSION="$version"
health_url="${HEALTH_URL:-http://127.0.0.1:8000/healthz}"
timeout="${HEALTH_TIMEOUT:-90}"

# Host header for the health check: RELAY_HEALTH_HOST from .env or the
# environment, else the first DJANGO_ALLOWED_HOSTS entry without a leading dot
# (never "Host: .example.com").
env_value() { grep -E "^$1=" .env | tail -n1 | cut -d= -f2- | tr -d "\"' " || true; }
host="${RELAY_HEALTH_HOST:-$(env_value RELAY_HEALTH_HOST)}"
if [[ -z "$host" ]]; then
  host="$(env_value DJANGO_ALLOWED_HOSTS | tr ',' '\n' | sed 's/^\.*//' | grep -v -e '^$' -e '\*' | head -n1 || true)"
fi
host="${host:-localhost}"

echo "==> Pulling relay:${version}"
"${compose[@]}" pull

# Settings and system checks of the new image against this .env, before
# anything is switched. Errors abort the deploy; the running version stays up.
echo "==> Checking the new image (manage.py check --deploy)"
if ! "${compose[@]}" run --rm --no-deps --no-TTY app python manage.py check --deploy; then
  echo "!! check --deploy failed for relay:${version}; nothing was changed." >&2
  exit 1
fi

echo "==> Migrating and starting"
"${compose[@]}" up -d --remove-orphans

echo "==> Waiting for ${health_url} (up to ${timeout}s)"
deadline=$((SECONDS + timeout))
until curl -fsS -H "Host: ${host}" "$health_url" >/dev/null 2>&1; do
  if ((SECONDS >= deadline)); then
    echo "!! health check failed. Recent app logs:" >&2
    "${compose[@]}" logs --tail=50 app migrate >&2 || true
    echo "!! To roll back: $0 <previous-version>" >&2
    exit 1
  fi
  sleep 2
done

echo "==> Healthy:"
curl -fsS -H "Host: ${host}" "$health_url"
echo
echo "==> Deployed relay:${version}"
