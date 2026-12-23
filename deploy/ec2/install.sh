#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
test "$(id -u)" = 0 || { echo 'Run with sudo.' >&2; exit 1; }
test -s /etc/optibot/app.env
test -s /var/lib/optibot/state.db || {
  echo 'Import the SQLite snapshot for your store before enabling sync.' >&2
  exit 1
}
systemctl enable --now docker
docker build -t optibot:local .
docker run --rm -i --env-file /etc/optibot/app.env \
  --mount type=bind,src=/var/lib/optibot,dst=/data,readonly optibot:local python - <<'PY'
import os, sqlite3
from backend.api import app
from backend.sync import sync

store = os.environ["OPENAI_VECTOR_STORE_ID"]
if not store.startswith("vs_") or not os.environ.get("OPENAI_API_KEY", "").strip():
    raise SystemExit("Check credentials in /etc/optibot/app.env")
db = sqlite3.connect("file:/data/state.db?mode=ro", uri=True)
if not db.execute("SELECT 1 FROM article_sync WHERE store_id=? LIMIT 1", (store,)).fetchone():
    raise SystemExit("Store ID does not match snapshot")
PY
install -m 644 deploy/ec2/optibot-{web.service,sync.service,sync.timer} /etc/systemd/system/
systemctl daemon-reload
systemctl enable optibot-web.service
systemctl restart optibot-web.service
ready=0
for _ in {1..30}; do
  if curl -fsS --max-time 2 http://127.0.0.1:8000/health >/dev/null; then
    ready=1
    break
  fi
  sleep 1
done
if [ "$ready" -ne 1 ]; then
  systemctl status optibot-web.service --no-pager -l || true
  journalctl -u optibot-web.service -n 50 --no-pager || true
  echo 'Web health check did not become ready within 30 seconds.' >&2
  exit 1
fi
echo 'Web health check passed.'
systemctl enable --now optibot-sync.timer
systemctl list-timers optibot-sync.timer
