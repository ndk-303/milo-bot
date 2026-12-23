# Deploy OptiBot to EC2 (Amazon Linux 2023)

The production host runs the FastAPI UI behind Nginx. Docker runs the web service and a separate systemd sync job. The timer is set for 00:00 UTC (07:00 Vietnam time).

## EC2 and network

Launch an x86_64 Amazon Linux 2023 instance with a public IP and an EBS volume large enough for Docker and state. Restrict SSH (TCP 22) to your IP. Allow HTTP (80) and HTTPS (443) for a public demo. Do not open port 8000; Docker binds it to localhost. Point the domain A record to the instance's stable public IP.

## Prepare files on Windows

Run this in the project directory. The SQLite snapshot must match `OPENAI_VECTOR_STORE_ID`; do not use an unrelated or stale database.

```powershell
$Key = "$HOME\server\khoa.pem"
$Server = "ec2-user@YOUR-EC2-PUBLIC-DNS"
python deploy/ec2/prepare.py
ssh -i $Key $Server 'install -d -m 700 ~/optibot-incoming'
scp -i $Key data/ec2/app.tar.gz data/ec2/state.db .env "${Server}:optibot-incoming/"
```

`prepare.py` creates the snapshot with SQLite Backup API, validates its store ID, and creates a code-only archive. `.env`, the snapshot, and the archive are transferred over SSH. Keep them out of Git.

## First install on EC2

```bash
sudo dnf install -y docker nginx certbot python3-certbot-nginx
sudo systemctl enable --now docker nginx
cd ~/optibot-incoming
sudo install -d -o root -g root -m 700 /etc/optibot /var/lib/optibot
sudo install -o root -g root -m 600 .env /etc/optibot/app.env
sudo install -o root -g root -m 600 state.db /var/lib/optibot/state.db
mkdir -p ~/optibot
tar -xzf app.tar.gz -C ~/optibot
rm -f .env state.db app.tar.gz
cd ~/optibot
sudo bash deploy/ec2/install.sh
```

The installer validates the snapshot, builds the image, starts the web service, waits up to 30 seconds for `/health`, and enables the daily timer.

## Nginx and HTTPS

Create `/etc/nginx/conf.d/optibot.conf` with this server block, replacing the hostname if needed:

```nginx
server {
    listen 80;
    listen [::]:80;
    server_name optibot.imkhoa.io.vn;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 120s;
    }
}
```

Then validate and request a certificate:

```bash
sudo nginx -t
sudo systemctl reload nginx
sudo certbot --nginx -d optibot.imkhoa.io.vn --redirect
sudo systemctl enable --now certbot-renew.timer
```

## Verify and collect a run artifact

```bash
curl -fsS https://optibot.imkhoa.io.vn/health
sudo systemctl is-active optibot-web optibot-sync.timer certbot-renew.timer
sudo systemctl list-timers optibot-sync.timer
sudo systemctl start optibot-sync.service
sudo journalctl -u optibot-sync.service -n 30 --no-pager
```

The job exits to `inactive` after a successful oneshot run. Export only safe counters to a JSON artifact; omit `store_id`:

```bash
sudo python3 - <<'PY' > ~/ec2-run.json
import json
from pathlib import Path
row = json.loads(Path("/var/lib/optibot/state.runs.jsonl").read_text().splitlines()[-1])
fields = "started finished status tokenizer articles_processed added updated skipped failed files_uploaded files_indexed chunks_submitted chunks_estimated"
print(json.dumps({k: row.get(k) for k in fields.split()}, indent=2))
PY
```

The checked-in example is [docs/evidence/ec2-run.json](evidence/ec2-run.json).

## Update without replacing state

Rebuild and transfer only `app.tar.gz`. Do not copy an old local database over EC2 state.

```powershell
python deploy/ec2/prepare.py
scp -i $Key data/ec2/app.tar.gz "${Server}:optibot-incoming/"
ssh -i $Key $Server 'tar -xzf ~/optibot-incoming/app.tar.gz -C ~/optibot && sudo bash ~/optibot/deploy/ec2/install.sh'
```

Application secrets stay in `/etc/optibot/app.env`; update it with `sudoedit` and restart `optibot-web` after changing chat configuration.
