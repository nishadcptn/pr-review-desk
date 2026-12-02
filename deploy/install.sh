#!/usr/bin/env bash
# Build the dashboard and install PR Review Desk as a systemd user service that starts at login.
set -euo pipefail
cd "$(dirname "$0")/.."
PROJECT_DIR="$(pwd)"

for bin in uv gh claude git npm; do
  command -v "$bin" >/dev/null || { echo "Can't find '$bin' on PATH" >&2; exit 1; }
done
UV="$(command -v uv)"
SERVICE_PATH="$(dirname "$UV"):$(dirname "$(command -v gh)"):$(dirname "$(command -v claude)"):$(dirname "$(command -v git)"):/usr/local/bin:/usr/bin:/bin"

uv sync
(cd frontend && npm ci && npm run build)

mkdir -p ~/.config/systemd/user
sed -e "s|@PROJECT_DIR@|$PROJECT_DIR|" -e "s|@PATH@|$SERVICE_PATH|" -e "s|@UV@|$UV|" \
  deploy/pr-reviewer.service > ~/.config/systemd/user/pr-reviewer.service
systemctl --user daemon-reload
systemctl --user enable pr-reviewer.service
systemctl --user restart pr-reviewer.service

sleep 3
if systemctl --user is-active --quiet pr-reviewer.service; then
  echo "PR Review Desk is running at http://127.0.0.1:8484"
  echo "Logs: journalctl --user -u pr-reviewer -f"
else
  echo "PR Review Desk failed to start. Recent logs:" >&2
  journalctl --user -u pr-reviewer -n 30 --no-pager >&2
  exit 1
fi
