#!/usr/bin/env bash
# Pull the images for one tag and restart the stack. Two ways in (issue #64):
#   • by hand on the server:   /opt/anywhere/deploy.sh [tag]
#   • from GitHub Actions over SSH as the `deploy` user, whose key is locked to this script
#     (authorized_keys command=…): the workflow runs `deploy <tag> <registry-user>` and pipes its
#     short-lived GITHUB_TOKEN on stdin, so the private GHCR images are pulled without a
#     long-lived token ever being stored on the server. The login is undone on exit.
set -euo pipefail
cd /opt/anywhere

TAG="${1:-}"
REG_USER=""
if [ -n "${SSH_ORIGINAL_COMMAND:-}" ]; then
  read -r cmd tag user _ <<<"$SSH_ORIGINAL_COMMAND"
  if [ "$cmd" != "deploy" ]; then echo "refused: only 'deploy <tag> [registry-user]' is allowed" >&2; exit 2; fi
  TAG="${tag:-}"; REG_USER="${user:-}"
fi
if [ -z "$TAG" ]; then
  TAG="$(sed -n 's/^AWP_IMAGE_TAG=//p' .env | tail -n1)"; TAG="${TAG:-latest}"
fi
case "$TAG" in *[!A-Za-z0-9._-]*|"") echo "refused: bad tag" >&2; exit 2;; esac

if [ -n "$REG_USER" ]; then
  IFS= read -r TOKEN || true           # one line on stdin, never echoed
  if [ -n "${TOKEN:-}" ]; then
    printf '%s' "$TOKEN" | docker login ghcr.io -u "$REG_USER" --password-stdin >/dev/null
    trap 'docker logout ghcr.io >/dev/null 2>&1 || true' EXIT
  fi
  unset TOKEN
fi

echo "deploy: tag=$TAG at $(date -u +%FT%TZ)"
# record the tag so a plain `docker compose up -d` later restarts the same build
# (rewrite in place: the file keeps its owner and 660 mode, which sed -i would not preserve)
tmp="$(mktemp)"
if grep -q '^AWP_IMAGE_TAG=' .env; then
  sed "s/^AWP_IMAGE_TAG=.*/AWP_IMAGE_TAG=$TAG/" .env > "$tmp"
else
  { cat .env; printf 'AWP_IMAGE_TAG=%s\n' "$TAG"; } > "$tmp"
fi
cat "$tmp" > .env; rm -f "$tmp"
docker compose pull --quiet
docker compose up -d --remove-orphans

echo "waiting for the backend health check…"
for _ in $(seq 1 40); do
  state="$(docker inspect -f '{{.State.Health.Status}}' anywhere-backend 2>/dev/null || echo starting)"
  [ "$state" = "healthy" ] && break
  sleep 3
done
docker compose ps
# unused images older than a week go; the last few builds stay for a quick rollback
docker image prune -af --filter "until=168h" >/dev/null
echo "health: $(curl -fsS --max-time 10 https://anywhere.nayef.cloud/api/health || echo UNREACHABLE)"
