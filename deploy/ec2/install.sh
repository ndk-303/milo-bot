#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
test "$(id -u)" = 0 || { echo 'Run with sudo.' >&2; exit 1; }
test -s /etc/lumadesk/app.env
test -s /var/lib/lumadesk/state.db || {
  echo 'Import the SQLite snapshot for your store before enabling sync.' >&2
  exit 1
}
systemctl enable --now docker
docker build -t lumadesk:local .
docker run --rm -i --env-file /etc/lumadesk/app.env \
  --mount type=bind,src=/var/lib/lumadesk,dst=/data,readonly lumadesk:local python - <<'PY'
import os, sqlite3
from backend.api import app
from backend.sync import sync

store = os.environ["OPENAI_VECTOR_STORE_ID"]
if not store.startswith("vs_") or not os.environ.get("OPENAI_API_KEY", "").strip():
    raise SystemExit("Check credentials in /etc/lumadesk/app.env")
db = sqlite3.connect("file:/data/state.db?mode=ro", uri=True)
if not db.execute("SELECT 1 FROM article_sync WHERE store_id=? LIMIT 1", (store,)).fetchone():
    raise SystemExit("Store ID does not match snapshot")
PY
install -m 644 deploy/ec2/lumadesk-{web.service,sync.service,sync.timer} /etc/systemd/system/
systemctl daemon-reload
systemctl enable lumadesk-web.service
systemctl restart lumadesk-web.service
curl -fsS --retry 20 --retry-connrefused --retry-delay 1 http://127.0.0.1:8000/health
systemctl enable --now lumadesk-sync.timer
systemctl list-timers lumadesk-sync.timer
