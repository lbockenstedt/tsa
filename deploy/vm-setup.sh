#!/usr/bin/env bash
#
# TSA — unified Linux VM installer.
# Works identically on a local Proxmox Linux VM (Debian 12 / Ubuntu 22.04 / 24.04)
# and a production Azure Linux VM. Installs Python 3.9+, FastAPI, Uvicorn, creates dedicated
# non-root user svc_tsa, builds the app, starts tsa.service, arms tsa-watchdog, and optionally
# configures Nginx + Certbot HTTPS.
#
# One line (run as root / sudo inside the VM):
#   curl -fsSL https://raw.githubusercontent.com/lbockenstedt/tsa/main/deploy/vm-setup.sh | sudo bash
#
# Overrides (env vars):
#   APP_DIR=/opt/tsa REPO=lbockenstedt/tsa BRANCH=main APP_PORT=3001
#   ENABLE_NGINX=false DOMAIN="" ENABLE_CERTBOT=false CERTBOT_EMAIL=""
#   SMTP_HOST="" SMTP_PORT=587 SMTP_USER="" SMTP_PASS="" SMTP_FROM="TSA <no-reply@example.org>"
#
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive

APP_DIR="${APP_DIR:-/opt/tsa}"
DATA_DIR="${DATA_DIR:-/var/lib/tsa/data}"
STATE_DIR="${STATE_DIR:-/var/lib/tsa/state}"
REPO="${REPO:-lbockenstedt/tsa}"
BRANCH="${BRANCH:-main}"
APP_PORT="${APP_PORT:-3001}"
ENABLE_NGINX="${ENABLE_NGINX:-false}"
DOMAIN="${DOMAIN:-}"
ENABLE_CERTBOT="${ENABLE_CERTBOT:-false}"
CERTBOT_EMAIL="${CERTBOT_EMAIL:-}"
COOKIE_SECURE="${COOKIE_SECURE:-false}"
APP_BASE_URL="${APP_BASE_URL:-http://localhost:${APP_PORT}}"
SMTP_HOST="${SMTP_HOST:-}"
SMTP_PORT="${SMTP_PORT:-587}"
SMTP_USER="${SMTP_USER:-}"
SMTP_PASS="${SMTP_PASS:-}"
SMTP_FROM="${SMTP_FROM:-TSA <no-reply@example.org>}"

log() { printf '\n\033[1;34m▶ %s\033[0m\n' "$*"; }
err() { printf '\033[1;31m✖ %s\033[0m\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || err "Run as root (sudo bash deploy/vm-setup.sh)."

read_env_key() {
  local file="$1" key="$2"
  grep -E "^${key}=" "$file" 2>/dev/null | head -n1 | cut -d'=' -f2- | sed -e 's/^"//' -e 's/"$//'
}

log "Installing system packages (git, Python 3.9+, pip)…"
apt-get update -y
apt-get install -y ca-certificates curl git python3 python3-venv python3-pip certbot python3-certbot-nginx

log "Ensuring non-root service user svc_tsa exists…"
id -u svc_tsa >/dev/null 2>&1 || useradd --system --home-dir "$APP_DIR" --shell /usr/sbin/nologin --user-group svc_tsa

FIRST_INSTALL=1
ENV_FILE="${APP_DIR}/.env"

if [ -f "$ENV_FILE" ]; then
  FIRST_INSTALL=0
  log "Preserving existing secrets from ${ENV_FILE}…"
  APP_BASE_URL="$(read_env_key "$ENV_FILE" APP_BASE_URL)"
  COOKIE_SECURE="$(read_env_key "$ENV_FILE" COOKIE_SECURE)"
  SMTP_HOST="$(read_env_key "$ENV_FILE" SMTP_HOST)"
  SMTP_PORT="$(read_env_key "$ENV_FILE" SMTP_PORT)"
  SMTP_USER="$(read_env_key "$ENV_FILE" SMTP_USER)"
  SMTP_PASS="$(read_env_key "$ENV_FILE" SMTP_PASS)"
  SMTP_FROM="$(read_env_key "$ENV_FILE" SMTP_FROM)"
  SESSION_SECRET="$(read_env_key "$ENV_FILE" SESSION_SECRET)"
  TSA_FERNET_KEY="$(read_env_key "$ENV_FILE" TSA_FERNET_KEY)"
  TSA_ADMIN_PASSWORD="$(read_env_key "$ENV_FILE" TSA_ADMIN_PASSWORD)"
  AZURE_KEYVAULT_URL="$(read_env_key "$ENV_FILE" AZURE_KEYVAULT_URL)"
  AZURE_USE_MANAGED_IDENTITY="$(read_env_key "$ENV_FILE" AZURE_USE_MANAGED_IDENTITY)"
  AZURE_TENANT_ID="$(read_env_key "$ENV_FILE" AZURE_TENANT_ID)"
  AZURE_CLIENT_ID="$(read_env_key "$ENV_FILE" AZURE_CLIENT_ID)"
  AZURE_CLIENT_SECRET="$(read_env_key "$ENV_FILE" AZURE_CLIENT_SECRET)"
  OCI_VAULT_OCID="$(read_env_key "$ENV_FILE" OCI_VAULT_OCID)"
  OCI_REGION="$(read_env_key "$ENV_FILE" OCI_REGION)"
  OCI_TENANCY_OCID="$(read_env_key "$ENV_FILE" OCI_TENANCY_OCID)"
  OCI_USER_OCID="$(read_env_key "$ENV_FILE" OCI_USER_OCID)"
  OCI_FINGERPRINT="$(read_env_key "$ENV_FILE" OCI_FINGERPRINT)"
  OCI_KEY_PATH="$(read_env_key "$ENV_FILE" OCI_KEY_PATH)"
  OCI_COMPARTMENT_OCID="$(read_env_key "$ENV_FILE" OCI_COMPARTMENT_OCID)"
  OCI_KEY_OCID="$(read_env_key "$ENV_FILE" OCI_KEY_OCID)"
  SMTP_HOST="${SMTP_HOST:-}"
  SMTP_PORT="${SMTP_PORT:-587}"
  SMTP_USER="${SMTP_USER:-}"
  SMTP_PASS="${SMTP_PASS:-}"
  SMTP_FROM="${SMTP_FROM:-TSA <no-reply@example.org>}"

  COOKIE_SECURE="${COOKIE_SECURE:-false}"
  APP_BASE_URL="${APP_BASE_URL:-http://localhost:${APP_PORT}}"

  if [ -z "$SESSION_SECRET" ]; then
    SESSION_SECRET="$(head -c 512 /dev/urandom | LC_ALL=C tr -dc 'A-Za-z0-9' | cut -c1-48)"
  fi
else
  log "Generating new secrets for initial install…"
  SESSION_SECRET="$(head -c 512 /dev/urandom | LC_ALL=C tr -dc 'A-Za-z0-9' | cut -c1-48)"
  TSA_FERNET_KEY=""
  TSA_ADMIN_PASSWORD=""
  AZURE_KEYVAULT_URL=""
  AZURE_USE_MANAGED_IDENTITY="false"
  AZURE_TENANT_ID=""
  AZURE_CLIENT_ID=""
  AZURE_CLIENT_SECRET=""
  OCI_VAULT_OCID=""
  OCI_REGION=""
  OCI_TENANCY_OCID=""
  OCI_USER_OCID=""
  OCI_FINGERPRINT=""
  OCI_KEY_PATH=""
  OCI_COMPARTMENT_OCID=""
  OCI_KEY_OCID=""
fi

# Add system safe.directory idempotently
if ! git config --system --get-all safe.directory 2>/dev/null | grep -Fxq "$APP_DIR"; then
  git config --system --add safe.directory "$APP_DIR" || true
fi

log "Fetching ${REPO}@${BRANCH} into ${APP_DIR}…"
if [ -d "${APP_DIR}/.git" ]; then
  git -c "safe.directory=${APP_DIR}" -C "$APP_DIR" fetch origin "$BRANCH"
  git -c "safe.directory=${APP_DIR}" -C "$APP_DIR" checkout -B "$BRANCH" "origin/$BRANCH"
else
  if [ -f "$ENV_FILE" ]; then
    cp "$ENV_FILE" /tmp/tsa-vm-env.bak
  fi
  rm -rf "$APP_DIR"
  git clone --branch "$BRANCH" "https://github.com/${REPO}.git" "$APP_DIR"
  if [ -f /tmp/tsa-vm-env.bak ]; then
    mv /tmp/tsa-vm-env.bak "$ENV_FILE"
  fi
fi
cd "$APP_DIR"

log "Setting up Python virtual environment…"
python3 -m venv "${APP_DIR}/.venv"
"${APP_DIR}/.venv/bin/pip" install --upgrade pip --quiet
"${APP_DIR}/.venv/bin/pip" install -r "${APP_DIR}/requirements.txt" --quiet

log "Writing environment file (${ENV_FILE})…"
cat > "$ENV_FILE" <<EOF
APP_DIR=${APP_DIR}
DATA_DIR=${DATA_DIR}
STATE_DIR=${STATE_DIR}
REPO=${REPO}
BRANCH=${BRANCH}
APP_PORT=${APP_PORT}
ENABLE_NGINX=${ENABLE_NGINX}
DOMAIN=${DOMAIN}
ENABLE_CERTBOT=${ENABLE_CERTBOT}
CERTBOT_EMAIL=${CERTBOT_EMAIL}
COOKIE_SECURE=${COOKIE_SECURE}
APP_BASE_URL=${APP_BASE_URL}
SESSION_SECRET=${SESSION_SECRET}
TSA_FERNET_KEY=${TSA_FERNET_KEY}
TSA_ADMIN_PASSWORD=${TSA_ADMIN_PASSWORD}
AZURE_KEYVAULT_URL=${AZURE_KEYVAULT_URL}
AZURE_USE_MANAGED_IDENTITY=${AZURE_USE_MANAGED_IDENTITY}
AZURE_TENANT_ID=${AZURE_TENANT_ID}
AZURE_CLIENT_ID=${AZURE_CLIENT_ID}
AZURE_CLIENT_SECRET=${AZURE_CLIENT_SECRET}
OCI_VAULT_OCID=${OCI_VAULT_OCID}
OCI_REGION=${OCI_REGION}
OCI_TENANCY_OCID=${OCI_TENANCY_OCID}
OCI_USER_OCID=${OCI_USER_OCID}
OCI_FINGERPRINT=${OCI_FINGERPRINT}
OCI_KEY_PATH=${OCI_KEY_PATH}
OCI_COMPARTMENT_OCID=${OCI_COMPARTMENT_OCID}
OCI_KEY_OCID=${OCI_KEY_OCID}
SMTP_HOST=${SMTP_HOST}
SMTP_PORT=${SMTP_PORT}
SMTP_USER=${SMTP_USER}
SMTP_PASS=${SMTP_PASS}
SMTP_FROM="${SMTP_FROM}"
EOF
chmod 0600 "$ENV_FILE"

log "Creating encrypted data and watchdog directories…"
mkdir -p "$DATA_DIR" "$STATE_DIR"
chown -R svc_tsa:svc_tsa "$APP_DIR" "$DATA_DIR" "$STATE_DIR"
chmod 0700 "$DATA_DIR"
chmod 0775 "$STATE_DIR"
chmod 0600 "$ENV_FILE"

log "Installing hardened non-root tsa.service…"
cat > /etc/systemd/system/tsa.service <<EOF
[Unit]
Description=TSA Student Competition Signup App
After=network.target

[Service]
Type=simple
User=svc_tsa
Group=svc_tsa
WorkingDirectory=${APP_DIR}
EnvironmentFile=${APP_DIR}/.env
Environment=PYTHONPATH=${APP_DIR}/src
ExecStart=${APP_DIR}/.venv/bin/python -m tsa
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=${APP_DIR} ${DATA_DIR} ${STATE_DIR}
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable tsa >/dev/null
systemctl restart tsa

log "Installing and arming TSA watchdog timer…"
REPO_DIR="$APP_DIR" bash "${APP_DIR}/scripts/install-tsa-watchdog.sh"

if [ "$ENABLE_NGINX" = "true" ]; then
  log "Installing Nginx reverse proxy…"
  apt-get install -y nginx
  cat > /etc/nginx/sites-available/tsa <<EOF
server {
  listen 80;
  server_name ${DOMAIN:-_};

  location / {
    proxy_pass http://127.0.0.1:${APP_PORT};
    proxy_http_version 1.1;
    proxy_set_header Host \$host;
    proxy_set_header X-Real-IP \$remote_addr;
    proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto \$scheme;
  }
}
EOF
  ln -sf /etc/nginx/sites-available/tsa /etc/nginx/sites-enabled/tsa
  rm -f /etc/nginx/sites-enabled/default
  nginx -t && systemctl enable --now nginx && systemctl reload nginx

  if [ "$ENABLE_CERTBOT" = "true" ] && [ -n "$DOMAIN" ]; then
    log "Configuring Let's Encrypt TLS via Certbot for ${DOMAIN}…"
    apt-get install -y certbot python3-certbot-nginx
    if [ -n "$CERTBOT_EMAIL" ]; then
      certbot --nginx --non-interactive --agree-tos --redirect -d "$DOMAIN" --email "$CERTBOT_EMAIL"
    else
      certbot --nginx --non-interactive --agree-tos --redirect -d "$DOMAIN" --register-unsafely-without-email
    fi
    sed -i "s|^COOKIE_SECURE=.*|COOKIE_SECURE=true|" "$ENV_FILE"
    sed -i "s|^APP_BASE_URL=.*|APP_BASE_URL=https://${DOMAIN}|" "$ENV_FILE"
    chown svc_tsa:svc_tsa "$ENV_FILE"
    chmod 0600 "$ENV_FILE"
    systemctl restart tsa
  fi
fi

log "Waiting for the service to come up…"
for _ in $(seq 1 20); do
  if curl -fsS "http://127.0.0.1:${APP_PORT}/api/health" >/dev/null 2>&1; then
    IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
    DISPLAY_URL="http://${IP:-127.0.0.1}:${APP_PORT}"
    if [ "$ENABLE_NGINX" = "true" ]; then
      if [ "$ENABLE_CERTBOT" = "true" ] && [ -n "$DOMAIN" ]; then
        DISPLAY_URL="https://${DOMAIN}"
      elif [ -n "$DOMAIN" ]; then
        DISPLAY_URL="http://${DOMAIN}"
      else
        DISPLAY_URL="http://${IP:-127.0.0.1}"
      fi
    fi
    cat <<EOF

✔ TSA is up and running as non-root user 'svc_tsa'.

  App URL:        ${DISPLAY_URL}
  App dir:        ${APP_DIR}
  Encrypted Data dir: ${DATA_DIR} (Fernet at-rest)
  Secrets file:   ${ENV_FILE} (chmod 0600, owner svc_tsa)
  Bootstrap Super Admin: admin@tsa.local / ${TSA_ADMIN_PASSWORD:-password} (log in to create States & State Admins!)

  Logs:           journalctl -u tsa -f
  Status:         systemctl status tsa tsa-watchdog.timer

EOF
    exit 0
  fi
  sleep 2
done
err "TSA did not become healthy. Check: journalctl -u tsa -n 80"
