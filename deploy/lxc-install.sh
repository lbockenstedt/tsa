#!/usr/bin/env bash
#
# TSA — in-container installer. Run this INSIDE a Debian 12 LXC container
# (e.g. after `pct enter <vmid>` or `lxc-attach`). It clones the app from
# GitHub, installs Python 3 + venv, creates a venv, installs dependencies,
# sets up a non-root user, and starts the app under systemd. Self-contained
# — app lives in one container.
#
# One line (from inside the container):
#   curl -fsSL https://raw.githubusercontent.com/lbockenstedt/tsa/main/deploy/lxc-install.sh | bash
#
# Overrides (env vars):
#   curl -fsSL .../lxc-install.sh | APP_PORT=3001 bash
#
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive

APP_DIR="${APP_DIR:-/opt/tsa}"
REPO="${REPO:-lbockenstedt/tsa}"
BRANCH="${BRANCH:-main}"
APP_PORT="${APP_PORT:-3001}"
APP_BASE_URL="${APP_BASE_URL:-http://localhost:${APP_PORT}}"

log() { printf '\n\033[1;34m▶ %s\033[0m\n' "$*"; }
err() { printf '\033[1;31m✖ %s\033[0m\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || err "Run as root (the container's root user)."

log "Installing system packages (git, Python 3, pip, venv)…"
apt-get update -y
apt-get install -y ca-certificates curl git python3 python3-venv python3-pip

log "Cloning ${REPO}@${BRANCH} into ${APP_DIR}…"
rm -rf "$APP_DIR"
git clone --depth 1 -b "$BRANCH" "https://github.com/${REPO}.git" "$APP_DIR"
cd "$APP_DIR"

log "Creating Python virtual environment and installing dependencies…"
python3 -m venv "${APP_DIR}/.venv"
source "${APP_DIR}/.venv/bin/activate"
pip install -r requirements.txt

log "Writing environment file…"
SESSION_SECRET=$(head -c 512 /dev/urandom | LC_ALL=C tr -dc 'A-Za-z0-9' | cut -c1-40)
TSA_FERNET_KEY=$(head -c 512 /dev/urandom | LC_ALL=C tr -dc 'A-Za-z0-9' | cut -c1-40)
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
APP_BASE_URL=${APP_BASE_URL}
EOF

# Create dedicated non-root system user if not present
if id -u svc_tsa >/dev/null 2>&1; then
  log "User svc_tsa already exists."
else
  log "Creating user svc_tsa…"
  useradd --system --home-dir "$APP_DIR" --shell /usr/sbin/nologin --user-group svc_tsa
fi

# Set permissions
chmod 0600 "${APP_DIR}/.env"
chown -R svc_tsa:svc_tsa "$APP_DIR"
mkdir -p /var/lib/tsa/data && chown svc_tsa:svc_tsa /var/lib/tsa/data && chmod 0700 /var/lib/tsa/data
mkdir -p /var/lib/tsa/state && chown svc_tsa:svc_tsa /var/lib/tsa/state && chmod 0775 /var/lib/tsa/state

log "Installing + starting the tsa systemd service…"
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
for _ in $(seq 1 20); do
  if curl -fsS "http://127.0.0.1:${APP_PORT}/api/health" >/dev/null 2>&1; then
    IP="$(ip -4 -o addr show eth0 2>/dev/null | awk -F'[ /]+' 'NR==1{print $4}')"
    cat <<EOF

\033[1;32m✔ TSA is up.\033[0m

  App URL:      http://${IP:-127.0.0.1}:${APP_PORT}
  Admin login:  admin@tsa.local / password
  App dir:      ${APP_DIR}
  Database:     No pre-seeded states

  Logs:         journalctl -u tsa -f
  Status:       systemctl status tsa

  Saved secrets:
    SESSION_SECRET=${SESSION_SECRET}
    TSA_FERNET_KEY=${TSA_FERNET_KEY}

EOF
    exit 0
  fi
  sleep 2
done
err "TSA did not become healthy. Check: journalctl -u tsa -n 80"
