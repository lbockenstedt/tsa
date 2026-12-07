#!/usr/bin/env bash
#
# TSA — unified Linux VM installer.
# Works identically on a local Proxmox Linux VM (Debian 12 / Ubuntu 22.04 / 24.04)
# and a production Azure Linux VM. Installs Node 20 + PostgreSQL, creates dedicated
# non-root user svc_tsa, builds the app, applies Prisma schema, starts tsa.service,
# arms tsa-watchdog, and optionally configures Nginx + Certbot HTTPS.
#
# One line (run as root / sudo inside the VM):
#   curl -fsSL https://raw.githubusercontent.com/lbockenstedt/tsa/main/deploy/vm-setup.sh | sudo bash
#
# Overrides (env vars):
#   APP_DIR=/opt/tsa REPO=lbockenstedt/tsa BRANCH=main APP_PORT=3001
#   ENABLE_NGINX=false DOMAIN="" ENABLE_CERTBOT=false CERTBOT_EMAIL=""
#   RUN_SEED=auto ALLOW_DATA_LOSS=false
#   SMTP_HOST="" SMTP_PORT=587 SMTP_USER="" SMTP_PASS="" SMTP_FROM="TSA <no-reply@example.org>"
#
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive

APP_DIR="${APP_DIR:-/opt/tsa}"
REPO="${REPO:-lbockenstedt/tsa}"
BRANCH="${BRANCH:-main}"
APP_PORT="${APP_PORT:-3001}"
ENABLE_NGINX="${ENABLE_NGINX:-false}"
DOMAIN="${DOMAIN:-}"
ENABLE_CERTBOT="${ENABLE_CERTBOT:-false}"
CERTBOT_EMAIL="${CERTBOT_EMAIL:-}"
RUN_SEED="${RUN_SEED:-auto}"
ALLOW_DATA_LOSS="${ALLOW_DATA_LOSS:-false}"
DB_USER="${DB_USER:-tsa}"
DB_NAME="${DB_NAME:-tsa}"

log() { printf '\n\033[1;34m▶ %s\033[0m\n' "$*"; }
err() { printf '\033[1;31m✖ %s\033[0m\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || err "Run as root (sudo bash deploy/vm-setup.sh)."

read_env_key() {
  local file="$1" key="$2"
  grep -E "^${key}=" "$file" 2>/dev/null | head -n1 | cut -d'=' -f2- | sed -e 's/^"//' -e 's/"$//'
}

log "Installing system packages (git, Node 20, PostgreSQL, build tools)…"
apt-get update -y
apt-get install -y ca-certificates curl gnupg git build-essential sudo postgresql postgresql-contrib

NODE_MAJOR=0
if command -v node >/dev/null 2>&1; then
  NODE_MAJOR="$(node --version | sed 's/^v//' | cut -d'.' -f1)"
fi
if [ "${NODE_MAJOR:-0}" -lt 20 ]; then
  curl -fsSL https://deb.nodesource.com/setup_20.x | bash -
  apt-get install -y nodejs
fi
log "Node $(node --version), npm $(npm --version)"

log "Ensuring non-root service user svc_tsa exists…"
id -u svc_tsa >/dev/null 2>&1 || useradd --system --home-dir "$APP_DIR" --shell /usr/sbin/nologin --user-group svc_tsa

log "Starting PostgreSQL and configuring '${DB_NAME}' database…"
systemctl enable --now postgresql >/dev/null 2>&1 || service postgresql start

FIRST_INSTALL=1
EXPLICIT_DB_PASS="${DB_PASS:-}"
ENV_FILE="${APP_DIR}/.env"

if [ -f "$ENV_FILE" ]; then
  FIRST_INSTALL=0
  log "Preserving existing secrets from ${ENV_FILE}…"
  DATABASE_URL="$(read_env_key "$ENV_FILE" DATABASE_URL)"
  JWT_SECRET="$(read_env_key "$ENV_FILE" JWT_SECRET)"
  EXISTING_COOKIE="$(read_env_key "$ENV_FILE" COOKIE_SECURE)"
  EXISTING_BASE_URL="$(read_env_key "$ENV_FILE" APP_BASE_URL)"
  EXISTING_SMTP_HOST="$(read_env_key "$ENV_FILE" SMTP_HOST)"
  EXISTING_SMTP_PORT="$(read_env_key "$ENV_FILE" SMTP_PORT)"
  EXISTING_SMTP_USER="$(read_env_key "$ENV_FILE" SMTP_USER)"
  EXISTING_SMTP_PASS="$(read_env_key "$ENV_FILE" SMTP_PASS)"
  EXISTING_SMTP_FROM="$(read_env_key "$ENV_FILE" SMTP_FROM)"

  COOKIE_SECURE="${COOKIE_SECURE:-${EXISTING_COOKIE:-false}}"
  APP_BASE_URL="${APP_BASE_URL:-${EXISTING_BASE_URL:-http://localhost:${APP_PORT}}}"
  SMTP_HOST="${SMTP_HOST:-${EXISTING_SMTP_HOST:-}}"
  SMTP_PORT="${SMTP_PORT:-${EXISTING_SMTP_PORT:-587}}"
  SMTP_USER="${SMTP_USER:-${EXISTING_SMTP_USER:-}}"
  SMTP_PASS="${SMTP_PASS:-${EXISTING_SMTP_PASS:-}}"
  SMTP_FROM="${SMTP_FROM:-${EXISTING_SMTP_FROM:-TSA <no-reply@example.org>}}"

  if [ -z "$DATABASE_URL" ] || [ -z "$JWT_SECRET" ]; then
    err "Existing ${ENV_FILE} is missing DATABASE_URL or JWT_SECRET."
  fi

  if [ -n "$EXPLICIT_DB_PASS" ]; then
    sudo -u postgres psql -c "ALTER ROLE ${DB_USER} WITH LOGIN PASSWORD '${EXPLICIT_DB_PASS}';" >/dev/null
    DATABASE_URL="postgresql://${DB_USER}:${EXPLICIT_DB_PASS}@127.0.0.1:5432/${DB_NAME}"
  fi
else
  log "Generating new secrets for initial install…"
  DB_PASS="${EXPLICIT_DB_PASS:-tsa_$(head -c 512 /dev/urandom | LC_ALL=C tr -dc 'A-Za-z0-9' | cut -c1-16)}"
  JWT_SECRET="${JWT_SECRET:-$(head -c 512 /dev/urandom | LC_ALL=C tr -dc 'A-Za-z0-9' | cut -c1-40)}"
  COOKIE_SECURE="${COOKIE_SECURE:-false}"
  APP_BASE_URL="${APP_BASE_URL:-http://localhost:${APP_PORT}}"
  SMTP_HOST="${SMTP_HOST:-}"
  SMTP_PORT="${SMTP_PORT:-587}"
  SMTP_USER="${SMTP_USER:-}"
  SMTP_PASS="${SMTP_PASS:-}"
  SMTP_FROM="${SMTP_FROM:-TSA <no-reply@example.org>}"

  if sudo -u postgres psql -tc "SELECT 1 FROM pg_roles WHERE rolname='${DB_USER}'" | grep -q 1; then
    sudo -u postgres psql -c "ALTER ROLE ${DB_USER} WITH LOGIN PASSWORD '${DB_PASS}';" >/dev/null
  else
    sudo -u postgres psql -c "CREATE ROLE ${DB_USER} WITH LOGIN PASSWORD '${DB_PASS}';" >/dev/null
  fi
  DATABASE_URL="postgresql://${DB_USER}:${DB_PASS}@127.0.0.1:5432/${DB_NAME}"
fi

sudo -u postgres psql -tc "SELECT 1 FROM pg_database WHERE datname='${DB_NAME}'" | grep -q 1 || \
  sudo -u postgres psql -c "CREATE DATABASE ${DB_NAME} OWNER ${DB_USER};"
sudo -u postgres psql -c "ALTER DATABASE ${DB_NAME} OWNER TO ${DB_USER};" >/dev/null
sudo -u postgres psql -c "GRANT ALL PRIVILEGES ON DATABASE ${DB_NAME} TO ${DB_USER};" >/dev/null

log "Fetching ${REPO}@${BRANCH} into ${APP_DIR}…"
if [ -d "${APP_DIR}/.git" ]; then
  git -C "$APP_DIR" fetch origin "$BRANCH"
  git -C "$APP_DIR" checkout -B "$BRANCH" "origin/$BRANCH"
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

log "Installing dependencies…"
npm install --no-audit --no-fund

log "Writing environment file (${ENV_FILE})…"
cat > "$ENV_FILE" <<EOF
NODE_ENV=production
PORT=${APP_PORT}
DATABASE_URL=${DATABASE_URL}
JWT_SECRET=${JWT_SECRET}
JWT_EXPIRES_IN=7d
COOKIE_SECURE=${COOKIE_SECURE}
SMTP_HOST=${SMTP_HOST}
SMTP_PORT=${SMTP_PORT}
SMTP_USER=${SMTP_USER}
SMTP_PASS=${SMTP_PASS}
SMTP_FROM="${SMTP_FROM}"
APP_BASE_URL=${APP_BASE_URL}
EOF
chmod 0600 "$ENV_FILE"

export DATABASE_URL
log "Generating Prisma client and applying schema…"
npx prisma generate
if [ -d prisma/migrations ] && [ -n "$(ls -A prisma/migrations 2>/dev/null)" ]; then
  npx prisma migrate deploy
elif [ "$ALLOW_DATA_LOSS" = "true" ]; then
  npx prisma db push --accept-data-loss
else
  npx prisma db push
fi

if [ "$RUN_SEED" = "true" ] || { [ "$RUN_SEED" = "auto" ] && [ "$FIRST_INSTALL" = "1" ]; }; then
  log "Seeding database…"
  npm run prisma:seed || true
fi

log "Building the app (server + client)…"
npm run build

chown -R svc_tsa:svc_tsa "$APP_DIR"

log "Creating watchdog state directory…"
mkdir -p /var/lib/tsa/state
chown svc_tsa:svc_tsa /var/lib/tsa/state
chmod 0775 /var/lib/tsa/state

log "Installing hardened non-root tsa.service…"
cat > /etc/systemd/system/tsa.service <<EOF
[Unit]
Description=TSA Student Competition Signup App
After=network.target postgresql.service
Requires=postgresql.service

[Service]
Type=simple
User=svc_tsa
Group=svc_tsa
WorkingDirectory=${APP_DIR}
EnvironmentFile=${APP_DIR}/.env
ExecStart=$(command -v node) ${APP_DIR}/dist/server/index.js
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=${APP_DIR} /var/lib/tsa/state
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
  Database:       ${DB_NAME} (user ${DB_USER}) — local PostgreSQL
  Secrets file:   ${ENV_FILE} (chmod 0600, owner svc_tsa)

  Seeded dev logins (initial install):
    Admin:         admin@tsa.local / password
    Judge:         judge1@tsa.local / password
    Competitor:    student1@tsa.local / password
    Pending Judge: pending.judge@tsa.local / password

  Logs:           journalctl -u tsa -f
  Status:         systemctl status tsa tsa-watchdog.timer

EOF
    exit 0
  fi
  sleep 2
done
err "TSA did not become healthy. Check: journalctl -u tsa -n 80"
