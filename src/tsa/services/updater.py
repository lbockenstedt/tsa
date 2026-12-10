from __future__ import annotations
import os
import re
import subprocess
import time
from datetime import datetime
from pathlib import Path

SAFE_BRANCH_RE = re.compile(r"^[A-Za-z0-9._/-]+$")
RESTART_HELPER = Path("/usr/local/bin/tsa-update-restart")

def _get_state_dir() -> Path:
    return Path(os.environ.get("TSA_STATE_DIR", "/var/lib/tsa/state"))

def _resolve_repo_dir() -> Path:
    repo_dir = os.environ.get("REPO_DIR")
    if repo_dir:
        return Path(repo_dir)
    current = Path(__file__).resolve()
    while current != current.parent:
        if (current / ".git").is_dir():
            return current
        current = current.parent
    return Path("/opt/tsa")

def _git(args: list[str], cwd: Path) -> str:
    result = subprocess.run(["git", "-c", f"safe.directory={cwd}", *args], cwd=cwd, capture_output=True, text=True, timeout=15, check=True)
    return result.stdout.strip()

def get_update_status(fetch: bool = False) -> dict:
    state_dir = _get_state_dir()
    repo_dir = _resolve_repo_dir()
    local_commit = ""
    branch = "main"
    remote_commit = ""
    check_error = ""
    try:
        branch = _git(["rev-parse", "--abbrev-ref", "HEAD"], repo_dir)
    except Exception:
        pass
    if fetch and SAFE_BRANCH_RE.match(branch):
        try:
            out = _git(["ls-remote", "origin", f"refs/heads/{branch}"], repo_dir)
            sha = out.split()[0] if out.strip() else ""
            if re.fullmatch(r"[0-9a-fA-F]{40}", sha):
                remote_commit = sha
        except Exception as exc:
            check_error = str(exc)[:200]
    if not remote_commit:
        try:
            local_commit = _git(["rev-parse", "HEAD"], repo_dir)
        except Exception:
            pass
        try:
            remote_commit = _git(["rev-parse", f"origin/{branch}"], repo_dir)
        except Exception:
            try:
                remote_commit = _git(["rev-parse", "@{u}"], repo_dir)
            except Exception:
                remote_commit = local_commit
    else:
        try:
            local_commit = _git(["rev-parse", "HEAD"], repo_dir)
        except Exception:
            pass
    update_available = bool(local_commit and remote_commit and local_commit != remote_commit)
    maintenance_window_active = datetime.now().hour == 2
    force_requested = (state_dir / "stale-restart-requested").is_file()
    last_good_commit = (state_dir / "last-good-commit").read_text().strip() if (state_dir / "last-good-commit").is_file() else ""
    watchdog_active = False
    try:
        watchdog_active = subprocess.run(["systemctl", "is-active", "--quiet", "tsa-watchdog.timer"], capture_output=True).returncode == 0
    except (FileNotFoundError, OSError):
        pass
    return {
        "localCommit": local_commit,
        "remoteCommit": remote_commit,
        "branch": branch,
        "updateAvailable": update_available,
        "maintenanceWindowActive": maintenance_window_active,
        "forceRequested": force_requested,
        "lastGoodCommit": last_good_commit,
        "watchdogActive": watchdog_active,
        "checkError": check_error
    }

def trigger_update(force: bool = False) -> dict:
    state_dir = _get_state_dir()
    state_dir.mkdir(parents=True, exist_ok=True)
    sentinel_content = f"force {int(time.time()*1000)}" if force else f"scheduled {int(time.time()*1000)}"
    sentinel_path = state_dir / "stale-restart-requested"
    try:
        sentinel_path.write_text(sentinel_content)
        if force and RESTART_HELPER.is_file() and hasattr(os, "geteuid") and os.geteuid() == 0:
            subprocess.run([str(RESTART_HELPER)], check=True)
        return {"ok": True, "message": "Update triggered successfully."}
    except Exception as e:
        sentinel_path.unlink(missing_ok=True)
        return {"ok": False, "message": f"Failed to trigger update: {str(e)}"}
