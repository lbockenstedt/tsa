#!/usr/bin/env bash
#
# TSA — unified VM installer. Run this on a Debian 12 / Ubuntu 22.04 / 24.04
# Proxmox or Azure Linux VM. It clones the app from GitHub, installs Node 20 +
# PostgreSQL, builds, migrates + seeds, and starts the app under systemd.
# Self-contained — app + database live in one VM.
#
# One line (from the VM):
#   curl -fsSL https://raw.githubusercontent.com/lbockenstedt/tsa/main/deploy/vm-setup.sh | bash
#
# Overrides (env vars):
#   curl -fsSL .../vm-setup.sh | APP_DIR=/opt/tsa REPO=lbockenstedt/tsa BRANCH=main APP_PORT=3001 ENABLE_NGINX=false DOMAIN="" ENABLE_CERTBOT=false CERTBOT_EMAIL="" RUN_SEED=auto ALLOW_DATA_LOSS=false SMTP_HOST=smtp.example.com SMTP_PORT=587 SMTP_USER=user SMTP_PASS=pass SMTP_FROM="TSA <no-reply@example.org>" bash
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

log() { printf '\n\033[1;34m▶ %s\033[0m\n' "$*"; }
err() { printf '\033[1;31m✖ %s\033[0m\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || err "Run as root."

log "Installing system packages (git, Node 20, PostgreSQL, build tools)…"
apt-get update -y
apt-get install -y ca-certificates curl gnupg git build-essential postgresql postgresql-contrib

if ! command -v node >/dev/null 2>&1 || [ "$(node --version | cut -d'.' -f1)" -lt 20 ]; then
  curl -fsSL https://deb.nodesource.com/setup_20.x | bash -
  apt-get install -y nodejs
fi
log "Node $(node --version), npm $(npm --version)"

log "Starting PostgreSQL and creating the 'tsa' database…"
systemctl enable --now postgresql || service postgresql start

# Create the role if missing, and ALWAYS (re)set its password so re-runs match
# the DATABASE_URL we build below (the role persists across runs; the random
# password does not). Debian's default pg_hba allows 127.0.0.1 via scram-sha-256.
DB_USER="tsa"
DB_NAME="tsa"
DB_PASS=""
JWT_SECRET=""
COOKIE_SECURE="false"
APP_BASE_URL="http://localhost:${APP_PORT}"

if [ -f "${APP_DIR}/.env" ]; then
  log "Loading existing .env file…"
  source "${APP_DIR}/.env"
  if [ -z "$DB_PASS" ] || [ -z "$JWT_SECRET" ]; then
    err "Existing .env file is missing DB_PASS or JWT_SECRET."
  fi
else
  log "Generating new secrets…"
  DB_PASS=$(head -c 512 /dev/urandom | LC_ALL=C tr -dc 'A-Za-z0-9' | cut -c1-16)
  JWT_SECRET=$(head -c 512 /dev/urandom | LC_ALL=C tr -dc 'A-Za-z0-9' | cut -c1-40)
fi

if sudo -u postgres psql -tc "SELECT 1 FROM pg_roles WHERE rolname='${DB_USER}'" | grep -q 1; then
  sudo -u postgres psql -c "ALTER ROLE ${DB_USER} WITH LOGIN PASSWORD '${DB_PASS}';" >/dev/null
else
  sudo -u postgres psql -c "CREATE ROLE ${DB_USER} WITH LOGIN PASSWORD '${DB_PASS}';" >/dev/null
fi
sudo -u postgres psql -tc "SELECT 1 FROM pg_database WHERE datname='${DB_NAME}'" | grep -q 1 || \
  sudo -u postgres psql -c "CREATE DATABASE ${DB_NAME} OWNER ${DB_USER};"
sudo -u postgres psql -c "ALTER DATABASE ${DB_NAME} OWNER TO ${DB_USER};" >/dev/null
sudo -u postgres psql -c "GRANT ALL PRIVILEGES ON DATABASE ${DB_NAME} TO ${DB_USER};" >/dev/null

DATABASE_URL="postgresql://${DB_USER}:${DB_PASS}@127.0.0.1:5432/${DB_NAME}"

log "Cloning ${REPO}@${BRANCH} into ${APP_DIR}…"
if [ -d "${APP_DIR}/.git" ]; then
  git -C "$APP_DIR" fetch origin "$BRANCH"
  git -C "$APP_DIR" checkout -B "$BRANCH" "origin/$BRANCH"
else
  rm -rf "$APP_DIR"
  git clone --branch "$BRANCH" "https://github.com/${REPO}.git" "$APP_DIR"
fi
cd "$APP_DIR"

log "Installing dependencies…"
npm install --no-audit --no-fund

log "Generating Prisma client…"
npx prisma generate

if [ -d prisma/migrations ] && [ -n "$(ls -A prisma/migrations 2>/dev/null)" ]; then
  log "Running Prisma migrations…"
  npx prisma migrate deploy
elif [ "$ALLOW_DATA_LOSS" = "true" ]; then
  log "Running Prisma db push with data loss…"
  npx prisma db push --accept-data-loss
else
  log "Running Prisma db push…"
  npx prisma db push
fi

if [ "$RUN_SEED" = "auto" ] || [ "$RUN_SEED" = "true" ]; then
  log "Seeding database…"
  npm run prisma:seed || true
fi

log "Building the app (server + client)…"
npm run build

log "Writing environment file…"
cat > "$APP_DIR/.env" <<EOF
NODE_ENV=production
PORT=${APP_PORT}
DATABASE_URL=${DATABASE_URL}
JWT_SECRET=${JWT_SECRET}
JWT_EXPIRES_IN=7d
COOKIE_SECURE=${COOKIE_SECURE}
SMTP_HOST=${SMTP_HOST:-}
SMTP_PORT=${SMTP_PORT:-587}
SMTP_USER=${SMTP_USER:-}
SMTP_PASS=${SMTP_PASS:-}
SMTP_FROM=${SMTP_FROM:-TSA <no-reply@example.org>}
APP_BASE_URL=${APP_BASE_URL}
EOF
chmod 0600 "${APP_DIR}/.env"
chown -R svc_tsa:svc_tsa "$APP_DIR"

log "Creating state directory…"
mkdir -p /var/lib/tsa/state
chmod 0775 /var/lib/tsa/state
chown svc_tsa:svc_tsa /var/lib/tsa/state

log "Installing + starting the tsa systemd service…"
cat > /etc/systemd/system/tsa.service <<EOF
[Unit]
Description=TSA event signup app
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
bash "${APP_DIR}/scripts/install-tsa-watchdog.sh" || true

if [ "$ENABLE_NGINX" = "true" ]; then
  log "Installing Nginx and setting up reverse proxy…"
  apt-get install -y nginx
  cat > /etc/nginx/sites-available/tsa <<EOF
server {
  listen 80;
  server_name ${DOMAIN:-_};

  location / {
    proxy_pass http://127.0.0.1:${APP_PORT};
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
    log "Installing Certbot and setting up SSL certificate…"
    apt-get install -y certbot python3-certbot-nginx
    certbot --nginx --non-interactive --agree-tos --redirect -d "$DOMAIN" ${CERTBOT_EMAIL:+--email "$CERTBOT_EMAIL"} || certbot --nginx --non-interactive --agree-tos --redirect -d "$DOMAIN" --register-unsafely-without-email
    sed -i "s/^COOKIE_SECURE=false/COOKIE_SECURE=true/" "${APP_DIR}/.env"
    sed -i "s/^APP_BASE_URL=http:\/\/localhost:${APP_PORT}/APP_BASE_URL=https:\/\/${DOMAIN}/" "${APP_DIR}/.env"
    systemctl restart tsa
  fi
fi

log "Waiting for the service to come up…"
for _ in $(seq 1 20); do
  if curl -fsS "http://127.0.0.1:${APP_PORT}/api/health" >/dev/null 2>&1; then
    IP="$(ip -4 -o addr show eth0 2>/dev/null | awk -F'[ /]+' 'NR==1{print $4}')"
    cat <<EOF

\033[1;32m✔ TSA is up.\033[0m

  App URL:      http://${IP:-127.0.0.1}:${APP_PORT}
  Admin login:  admin@tsa.local / password
  App dir:      ${APP_DIR}
  Database:     ${DB_NAME} (user ${DB_USER}) — local PostgreSQL

  Logs:         journalctl -u tsa -f
  Status:       systemctl status tsa

  Saved secrets:
    DB_PASS=${DB_PASS}
    JWT_SECRET=${JWT_SECRET}

EOF
    exit 0
  fi
  sleep 2
done
err "TSA did not become healthy. Check: journalctl -u tsa -n 80"
