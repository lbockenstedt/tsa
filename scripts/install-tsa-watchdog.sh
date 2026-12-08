#!/usr/bin/env bash
# install-tsa-watchdog.sh
# Installs the tsa-watchdog systemd service + timer (60s cadence, root).
# Idempotent: safe to re-run.
set -euo pipefail

STATE_DIR="/var/lib/tsa/state"
LAST_GOOD_FILE="${STATE_DIR}/last-good-commit"
BACKOFF_FILE="${STATE_DIR}/watchdog-backoff"
FORCE_SENTINEL="${STATE_DIR}/stale-restart-requested"
WATCHDOG_LOG="/var/log/tsa-watchdog.log"
REPO_DIR="${REPO_DIR:-/opt/tsa}"
HEALTH_URL="http://127.0.0.1:3001/api/health"
HEALTH_TIMEOUT=5
BACKOFF_STEPS=(0 300 600 900)
MAINT_START_HOUR=2
MAINT_END_HOUR=3

[ "$(id -u)" = 0 ] || { echo "ERROR: run as root — sudo bash $0" >&2; exit 1; }

mkdir -p "$STATE_DIR" /var/log/tsa /usr/local/bin /opt/tsa/scripts

# Ensure system git safe.directory includes $REPO_DIR idempotently
if command -v git >/dev/null 2>&1; then
  if ! git config --system --get-all safe.directory 2>/dev/null | grep -Fxq "$REPO_DIR"; then
    git config --system --add safe.directory "$REPO_DIR" || true
  fi
fi

# Ensure svc_tsa can write sentinel/state files without root
if id -u svc_tsa >/dev/null 2>&1; then
  chown svc_tsa:svc_tsa "$STATE_DIR"
  chmod 0775 "$STATE_DIR"
fi

# Verify tsa-update-restart exists in the repo before installing watchdog
UPDATE_RESTART_SRC="${REPO_DIR}/scripts/tsa-update-restart"
if [ ! -f "$UPDATE_RESTART_SRC" ]; then
  echo "ERROR: ${UPDATE_RESTART_SRC} not found — cannot install watchdog without update-restart helper." >&2
  exit 1
fi

# Install tsa-update-restart to /usr/local/bin
install -m 0755 "${REPO_DIR}/scripts/tsa-update-restart" /usr/local/bin/tsa-update-restart

# 1. Install tsa-watchdog script
cat > /usr/local/bin/tsa-watchdog <<'WATCHDOG_EOF'
#!/usr/bin/env bash
set -euo pipefail

STATE_DIR="/var/lib/tsa/state"
LAST_GOOD_FILE="${STATE_DIR}/last-good-commit"
BACKOFF_FILE="${STATE_DIR}/watchdog-backoff"
FORCE_SENTINEL="${STATE_DIR}/stale-restart-requested"
WATCHDOG_LOG="/var/log/tsa-watchdog.log"
REPO_DIR="${REPO_DIR:-/opt/tsa}"
HEALTH_URL="http://127.0.0.1:3001/api/health"
HEALTH_TIMEOUT=5
BACKOFF_STEPS=(0 300 600 900)
MAINT_START_HOUR=2
MAINT_END_HOUR=3

log() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) [watchdog] $*" | tee -a "$WATCHDOG_LOG" 2>/dev/null || true; }

in_maintenance_window() {
  local h
  h=$(date +%H | sed 's/^0//')
  [ -n "$h" ] || h=0
  (( h >= MAINT_START_HOUR && h < MAINT_END_HOUR ))
}

force_requested() { [[ -f "$FORCE_SENTINEL" ]]; }

capture_diagnostics() {
  local ts diag_dir f
  ts=$(date +%Y%m%d-%H%M%S)
  diag_dir="/var/log/tsa-watchdog-diag"
  mkdir -p "$diag_dir" 2>/dev/null || true
  f="${diag_dir}/${ts}"
  {
    echo "=== ps ==="
    ps -eo pid,ppid,stat,etime,rss,comm,args | grep -E 'tsa|python|uvicorn' || true
    echo "=== memory ==="
    free -h 2>/dev/null || true
    echo "=== listeners ==="
    ss -tlnp 2>/dev/null || netstat -tlnp 2>/dev/null || true
    echo "=== journal (last 50) ==="
    journalctl -u tsa.service --no-pager -n 50 2>/dev/null || true
    echo "=== dmesg tail ==="
    dmesg 2>/dev/null | tail -20 || true
  } > "${f}.txt" 2>&1
  log "diagnostics -> ${f}.txt"
}

backoff_ok() {
  local now last_attempt elapsed attempts idx step
  now=$(date +%s)
  [[ -f "$BACKOFF_FILE" ]] || return 0
  attempts=$(wc -l < "$BACKOFF_FILE" 2>/dev/null || echo 0)
  idx=$(( attempts % ${#BACKOFF_STEPS[@]} ))
  step=${BACKOFF_STEPS[$idx]}
  last_attempt=$(tail -n1 "$BACKOFF_FILE" 2>/dev/null || echo 0)
  elapsed=$(( now - last_attempt ))
  (( elapsed >= step ))
}

record_backoff() {
  echo "$(date +%s)" >> "$BACKOFF_FILE"
  tail -n 4 "$BACKOFF_FILE" > "${BACKOFF_FILE}.tmp" 2>/dev/null && mv "${BACKOFF_FILE}.tmp" "$BACKOFF_FILE" 2>/dev/null || true
}

is_healthy() {
  local code
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time "$HEALTH_TIMEOUT" "$HEALTH_URL" 2>/dev/null || echo "000")
  [[ "$code" == "200" ]]
}

log "watchdog tick"

# Check service status
if ! systemctl is-active --quiet tsa.service 2>/dev/null; then
  log "tsa.service NOT active"
  capture_diagnostics
  if backoff_ok; then
    log "backoff ok – restarting tsa.service"
    record_backoff
    systemctl restart tsa.service 2>/dev/null || true
    sleep 5
    is_healthy && log "recovered" || log "WARNING: still unhealthy"
  else
    log "backoff not satisfied – skip"
  fi
  exit 0
fi

if ! is_healthy; then
  log "tsa.service active but UNHEALTHY"
  capture_diagnostics
  if backoff_ok; then
    log "backoff ok – kill+start tsa.service"
    record_backoff
    systemctl kill tsa.service --signal=SIGKILL 2>/dev/null || true
    if command -v fuser >/dev/null 2>&1; then
      fuser -k -9 3001/tcp 2>/dev/null || true
    fi
    sleep 2
    systemctl start tsa.service 2>/dev/null || true
    sleep 5
    is_healthy && log "recovered" || log "WARNING: still unhealthy"
  else
    log "backoff not satisfied – skip"
  fi
  exit 0
fi

# Healthy: record / promote last-good-commit
if [ -d "$REPO_DIR/.git" ]; then
  current_commit=$(git_repo rev-parse HEAD 2>/dev/null || true)
  last_good=$(cat "$LAST_GOOD_FILE" 2>/dev/null || echo "")
  if [ -n "$current_commit" ] && [ "$current_commit" != "$last_good" ]; then
    echo "$current_commit" > "$LAST_GOOD_FILE" 2>/dev/null || true
    log "promoted last-good -> ${current_commit:0:8}"
  fi

  # Auto-update in maintenance window (02:00-03:00) or when force requested
  if in_maintenance_window || force_requested; then
    br=$(git_repo rev-parse --abbrev-ref HEAD 2>/dev/null || echo "main")
    [ "$br" = "HEAD" ] && br="main"
    if ! git_repo fetch --quiet origin "$br"; then
      log "ERROR: git fetch failed for branch $br"
    fi
    remote_commit=$(git_repo rev-parse "origin/$br" 2>/dev/null || true)
    if [ -z "$current_commit" ] || [ -z "$remote_commit" ]; then
      log "WARNING: unable to resolve git commits (local=${current_commit:-empty} remote=${remote_commit:-empty}) — keeping sentinel"
    elif [ "$current_commit" != "$remote_commit" ]; then
      log "update available local=${current_commit:0:8} remote=${remote_commit:0:8} br=${br}"
      # Ensure sentinel exists so tsa-update-restart knows a force was requested
      echo "force $(date +%s)" > "$FORCE_SENTINEL" 2>/dev/null || true
      if [ -x /usr/local/bin/tsa-update-restart ]; then
        # Invoke synchronously — tsa-update-restart self-detaches via systemd-run --no-block
        /usr/local/bin/tsa-update-restart
        log "invoked tsa-update-restart (self-detached)"
      fi
    elif force_requested; then
      log "force requested but already at latest commit (${current_commit:0:8}) — clearing sentinel"
      rm -f "$FORCE_SENTINEL" 2>/dev/null || true
    fi
  fi
fi

# Write watchdog status heartbeat
echo "armed $(date -u +%Y-%m-%dT%H:%M:%SZ)" > "${STATE_DIR}/watchdog-status" 2>/dev/null || true
exit 0
WATCHDOG_EOF

# Define git_repo helper
echo "git_repo() { git -c \"safe.directory=${REPO_DIR}\" -C \"\$REPO_DIR\" \"\$@\"; }" >> /usr/local/bin/tsa-watchdog

# Replace git -C "$REPO_DIR" calls with git_repo
sed -i 's/git -C "$REPO_DIR" /git_repo /g' /usr/local/bin/tsa-watchdog

chmod 0755 /usr/local/bin/tsa-watchdog

# 2. Install tsa-watchdog.service
cat > /etc/systemd/system/tsa-watchdog.service <<'UNIT_EOF'
[Unit]
Description=TSA Watchdog (health probe + auto-update)
After=network.target tsa.service

[Service]
Type=oneshot
ExecStart=/usr/local/bin/tsa-watchdog
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
UNIT_EOF

# 3. Install tsa-watchdog.timer (every 60s)
cat > /etc/systemd/system/tsa-watchdog.timer <<'TIMER_EOF'
[Unit]
Description=TSA Watchdog Timer (60s)

[Timer]
OnBootSec=60
OnUnitActiveSec=60
AccuracySec=5s
Unit=tsa-watchdog.service

[Install]
WantedBy=timers.target
TIMER_EOF

systemctl daemon-reload
systemctl enable --now tsa-watchdog.timer
echo "✅ tsa-watchdog installed and armed (timer 60s)."
