#!/usr/bin/env bash
# Automatic updates, with a preview step. A systemd timer runs this every 5 minutes, and a
# path unit runs it right away when you press Approve or Undo in the dashboard (see install-updater.sh).
#   1. Preview: when the `staging` branch on GitHub moves (it only moves after the tests pass),
#      the test copy of the bot at https://preview.<your domain> is updated to it. The test copy
#      uses fake prices, its own empty database and none of your keys.
#   2. Live: your real bot only changes when you press "Approve" (or "Undo last update") in
#      Settings → Updates. The dashboard leaves a request in data/deploy-request.json; this
#      script checks it (only commits that passed the tests on GitHub are accepted) and switches.
#      Every switch is remembered in data/deploy-history.txt, which is what Undo goes back through.
#   3. Apps: copy the newest TradeBot.apk + version.json into data/app/, and the Windows
#      installer + version.json into data/app/windows/, where the apps check for updates.
set -euo pipefail

# Run from a copy, because this file itself is replaced when the live version changes.
if [ -z "${TB_UPDATE_COPY:-}" ]; then
  cp "$0" /run/tradebot-update.sh
  TB_UPDATE_COPY=1 exec bash /run/tradebot-update.sh "$(cd "$(dirname "$0")/.." && pwd)"
fi
LIVE=$1
PREVIEW=/root/tradebot-preview
cd "$LIVE"

exec 9>/run/tradebot-update.lock
flock -w 900 9 || exit 0                               # another update is still running

TOKEN=$(cat /root/.tradebot-github-token)
BASIC=$(printf 'x-access-token:%s' "$TOKEN" | base64 -w0)
REPO=$(git config --get remote.origin.url | sed -E 's#^https://github.com/##; s#\.git$##')
REQ=data/deploy-request.json
HIST=data/deploy-history.txt
MSG=""

git -c http.extraHeader="Authorization: Basic $BASIC" fetch -q origin staging
STAGING=$(git rev-parse FETCH_HEAD)

# ── 1. preview copy ──
if [ ! -e "$PREVIEW/.git" ]; then
  git worktree prune
  git worktree add -q --detach "$PREVIEW" "$STAGING"
fi
# The test copy gets only your dashboard password (and 2-step secret), so the same login works there.
grep -E '^(DASHBOARD_TOKEN|TOTP_SECRET)=' .env > "$PREVIEW/.env.preview" || true
chmod 600 "$PREVIEW/.env.preview"
mkdir -p "$PREVIEW/data" && chown 1000:1000 "$PREVIEW/data"
running=$(docker compose -p tradebot-preview -f "$PREVIEW/docker-compose.preview.yml" ps -q 2>/dev/null || true)
if [ "$(git -C "$PREVIEW" rev-parse HEAD)" != "$STAGING" ] || [ -z "$running" ]; then
  echo "preview -> $(git log -1 --format='%h %s' "$STAGING")"
  git -C "$PREVIEW" reset -q --hard "$STAGING"
  (cd "$PREVIEW" && docker compose -p tradebot-preview -f docker-compose.preview.yml up -d --build) \
    || MSG="The preview copy failed to start; your live bot is unaffected."
fi

# ── 2. approve / undo for the live bot ──
deploy() {                                             # switch live to commit $1
  local before; before=$(git rev-parse HEAD)
  git reset -q --hard "$1" || return 1
  docker compose up -d --build || return 1
  # The web server keeps reading the old Caddyfile until it restarts (it's mounted as a single file).
  git diff --quiet "$before" "$1" -- Caddyfile || docker compose restart caddy || true
}

if [ -f "$REQ" ]; then
  ACTION=$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1])).get("action",""))' "$REQ" 2>/dev/null || true)
  WANT=$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1])).get("commit",""))' "$REQ" 2>/dev/null || true)
  rm -f "$REQ"
  NOW=$(git rev-parse HEAD)
  if [ "$ACTION" = approve ]; then
    if [[ "$WANT" =~ ^[0-9a-f]{40}$ ]] && git merge-base --is-ancestor "$WANT" "$STAGING" 2>/dev/null && [ "$WANT" != "$NOW" ]; then
      echo "approve: live $(git log -1 --format=%h "$NOW") -> $(git log -1 --format='%h %s' "$WANT")"
      echo "$NOW" >> "$HIST"
      if deploy "$WANT"; then
        MSG="Approved: $(git log -1 --format=%s "$WANT")"
      else
        sed -i '$d' "$HIST"; deploy "$NOW" || true
        MSG="That update failed to start, so your bot stayed on the version it had."
      fi
    else
      MSG="Approve ignored: that version isn't one that passed the tests (or it's already live)."
    fi
  elif [ "$ACTION" = undo ]; then
    PREV=$(tail -n 1 "$HIST" 2>/dev/null || true)
    if [[ "$PREV" =~ ^[0-9a-f]{40}$ ]] && git cat-file -e "$PREV^{commit}" 2>/dev/null; then
      echo "undo: live $(git log -1 --format=%h "$NOW") -> $(git log -1 --format='%h %s' "$PREV")"
      sed -i '$d' "$HIST"
      if deploy "$PREV"; then
        MSG="Undone: back to $(git log -1 --format=%s "$PREV")"
      else
        echo "$PREV" >> "$HIST"; deploy "$NOW" || true
        MSG="Undo failed to start the older version, so your bot stayed on the version it had."
      fi
    else
      MSG="Nothing to undo."
    fi
  fi
fi
docker image prune -f >/dev/null 2>&1 || true

# ── what the dashboard shows in Settings → Updates ──
python3 -I deploy/deploy_status.py "$STAGING" "$MSG" || true

# ── 3. apps ──
mkdir -p data/app
python3 -I deploy/fetch_app.py "$REPO" data/app < /root/.tradebot-github-token
