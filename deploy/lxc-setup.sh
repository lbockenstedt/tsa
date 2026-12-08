#!/usr/bin/env bash
#
# TSA — in-container provisioning script (runs INSIDE the Proxmox LXC).
# Installs Python 3 venv, Fernet encrypted flat JSON, builds the app, and
# installs a systemd service. Invoked by deploy/proxmox-lxc.sh via `pct exec`.
#
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive

APP_DIR="/opt/tsa"
APP_PORT="${APP_PORT:-3001}"

log() { printf '\n\033[1;34m▶ %s\033[0m\n' "$*"; }
err() { printf '\033[1;31m✖ %s\033[0m\n' "$*" >&2; exit 1; }

# Create dedicated non-root system user `svc_tsa` if not present
id -u svc_tsa >/dev/null 2>&1 || useradd --system --home-dir "$APP_DIR" --shell /usr/sbin/nologin --user-group svc_tsa

log "Installing system packages (Python 3, venv, pip)…"
apt-get update -y
apt-get install -y ca-certificates curl git python3 python3-venv python3-pip

log "Unpacking the app to ${APP_DIR}…"
mkdir -p "$APP_DIR"
rm -rf "${APP_DIR:?}/"* 2>/dev/null || true
tar -xzf /opt/tsa-app.tar.gz -C "$APP_DIR"

log "Creating virtual environment and installing dependencies…"
cd "$APP_DIR"
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt

log "Writing environment file…"
SESSION_SECRET="${SESSION_SECRET:-$(head -c 512 /dev/urandom | LC_ALL=C tr -dc 'A-Za-z0-9' | cut -c1-40)}"
TSA_FERNET_KEY="${TSA_FERNET_KEY:-$(head -c 512 /dev/urandom | LC_ALL=C tr -dc 'A-Za-z0-9' | cut -c1-40)}"
SMTP_HOST="${SMTP_HOST:-}"
SMTP_PORT="${SMTP_PORT:-587}"
SMTP_USER="${SMTP_USER:-}"
SMTP_PASS="${SMTP_PASS:-}"
SMTP_FROM="${SMTP_FROM:-TSA <no-reply@example.org>}"

cat > "$APP_DIR/.env" <<EOF
SESSION_SECRET=${SESSION_SECRET}
TSA_FERNET_KEY=${TSA_FERNET_KEY}
SMTP_HOST=${SMTP_HOST}
SMTP_PORT=${SMTP_PORT}
SMTP_USER=${SMTP_USER}
SMTP_PASS=${SMTP_PASS}
SMTP_FROM=${SMTP_FROM}
EOF
chmod 0600 "${APP_DIR}/.env"
chown -R svc_tsa:svc_tsa "$APP_DIR"

log "Creating data directories…"
mkdir -p /var/lib/tsa/data
mkdir -p /var/lib/tsa/state
chown svc_tsa:svc_tsa /var/lib/tsa/data
chown svc_tsa:svc_tsa /var/lib/tsa/state
chmod 0700 /var/lib/tsa/data
chmod 0775 /var/lib/tsa/state

log "Installing systemd service…"
cat > /etc/systemd/system/tsa.service <<EOF
[Unit]
Description=TSA event signup app
After=network.target

[Service]
Type=simple
User=svc_tsa
Group=svc_tsa
NoNewPrivileges=true
PrivateTmp=true
WorkingDirectory=${APP_DIR}
Environment=PYTHONPATH=${APP_DIR}/src
ExecStart=${APP_DIR}/.venv/bin/python -m tsa
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable tsa >/dev/null
systemctl restart tsa

log "Installing and arming TSA watchdog timer…"
bash "${APP_DIR}/scripts/install-tsa-watchdog.sh" || true

log "Waiting for the service to come up…"
for _ in $(seq 1 15); do
  if curl -fsS "http://127.0.0.1:${APP_PORT}/api/health" >/dev/null 2>&1; then
    echo "✔ TSA is healthy on port ${APP_PORT}"
    exit 0
  fi
  sleep 2
done
err "TSA did not become healthy. Check: journalctl -u tsa -n 50"
