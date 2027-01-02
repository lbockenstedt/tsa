from __future__ import annotations
from typing import Any, Dict, List, Optional, Literal
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from tsa.auth import (
    require_auth,
    require_role,
    is_super_admin,
    assert_state_access,
    require_super_admin,
    hash_password,
)
from tsa.config import get_settings
from tsa.store import JsonStore, utc_now_iso
from tsa.services.notifications import (
    DEFAULT_JUDGE_SIGNUP_BODY,
    DEFAULT_JUDGE_SIGNUP_SUBJECT,
    JUDGE_EMAIL_PLACEHOLDERS,
    fetch_imap_messages,
    is_smtp_configured,
    list_office365_users,
    render_judge_signup_email,
    resolve_judge_email_template,
    resolve_smtp_config,
    send_judge_authorization_decision,
    send_mail,
    test_imap_connection,
    test_smtp_connection,
)
from tsa.services.updater import get_update_status as fetch_update_status, trigger_update as run_trigger_update
from tsa.services.sample_data import get_sample_data_status, load_sample_data, purge_sample_data
import copy
import os
import re
import shutil
import subprocess
import time
from email.utils import parsedate_to_datetime
from pathlib import Path

router = APIRouter(prefix="/api/admin", tags=["admin"])

PHONE_RE = re.compile(r"^\d{3}-\d{3}-\d{4}$")
TLS_DOMAIN_RE = re.compile(r"^(?!-)[A-Za-z0-9-]{1,63}(?<!-)(\.(?!-)[A-Za-z0-9-]{1,63}(?<!-))+$")
NGINX_SITE_PATH = Path("/etc/nginx/sites-available/tsa")

# ── Manual DNS-01 challenge state (one pending challenge at a time) ─────────
MANUAL_ACME_HOOK_PATH = Path("/tmp/tsa_certbot_auth_hook.sh")
MANUAL_ACME_TOKEN_PATH = Path("/tmp/tsa_acme_token")
MANUAL_ACME_PROCEED_PATH = Path("/tmp/tsa_acme_proceed")
MANUAL_CERTBOT_LOG_PATH = Path("/tmp/tsa_certbot_manual.log")

_MANUAL_AUTH_HOOK_SCRIPT = """#!/bin/sh
# TSA manual DNS-01 auth hook: publish the challenge token for the admin UI,
# then block until the admin signals the TXT record has been added.
echo "$CERTBOT_VALIDATION" > /tmp/tsa_acme_token
waited=0
while [ ! -f /tmp/tsa_acme_proceed ]; do
    if [ "$waited" -ge 600 ]; then
        exit 1
    fi
    sleep 1
    waited=$((waited + 1))
done
exit 0
"""

_manual_certbot_proc: Optional[subprocess.Popen] = None
_manual_challenge_domain: str = ""


def _split_name(full_name: str) -> tuple[str, str]:
    parts = str(full_name or "").strip().split(None, 1)
    if not parts:
        return "", ""
    if len(parts) == 1:
        return parts[0], ""
    return parts[0], parts[1]


def _user_profile_fields(u: dict) -> dict:
    derived_first, derived_last = _split_name(u.get("name", ""))
    return {
        "firstName": u.get("firstName") if u.get("firstName") is not None else derived_first,
        "lastName": u.get("lastName") if u.get("lastName") is not None else derived_last,
        "phone": u.get("phone") or "",
        "heardFrom": u.get("heardFrom") or "",
        "returningJudge": bool(u.get("returningJudge", False)),
        "initialEmailConfirmation": bool(u.get("initialEmailConfirmation", False)),
        "hasLaptop": bool(u.get("hasLaptop", False)),
        "finalConfirmation": bool(u.get("finalConfirmation", False)),
        "judgingComplete": bool(u.get("judgingComplete", False)),
        "generalNotes": u.get("generalNotes") or "",
    }


def _user_summary(u: dict, state_map: dict[int, str]) -> dict:
    return {
        "id": u["id"],
        "email": u["email"],
        "name": u["name"],
        **_user_profile_fields(u),
        "role": u["role"],
        "stateId": u.get("stateId"),
        "stateName": state_map.get(u.get("stateId")),
        "judgeRequested": u.get("judgeRequested", False),
        "chapter": u.get("chapter"),
        "createdAt": u["createdAt"],
        "hasVaultPassword": bool(u.get("vaultPasswordSecret")),
    }

class AdminCreateUserIn(BaseModel):
    email: str
    name: str
    password: Optional[str] = None
    vaultPasswordSecret: Optional[str] = None
    vaultSecretRef: Optional[str] = None
    role: Literal["ADMIN", "JUDGE", "COMPETITOR", "CHECKIN"] = "COMPETITOR"
    stateId: Optional[int] = None
    chapter: Optional[str] = None
    generatePassword: bool = False
    sendPasswordEmail: bool = False

class RoleIn(BaseModel):
    role: Literal["ADMIN", "JUDGE", "COMPETITOR", "CHECKIN"]


class AdminResetPasswordIn(BaseModel):
    newPassword: str = Field(..., min_length=6)


class AdminUpdateUserIn(BaseModel):
    firstName: Optional[str] = Field(default=None, max_length=120)
    lastName: Optional[str] = Field(default=None, max_length=120)
    name: Optional[str] = Field(default=None, max_length=240)
    email: Optional[str] = Field(default=None, max_length=255)
    phone: Optional[str] = Field(default=None, max_length=30)
    heardFrom: Optional[str] = Field(default=None, max_length=300)
    chapter: Optional[str] = Field(default=None, max_length=200)
    organizationId: Optional[int] = None
    returningJudge: Optional[bool] = None
    initialEmailConfirmation: Optional[bool] = None
    hasLaptop: Optional[bool] = None
    finalConfirmation: Optional[bool] = None
    judgingComplete: Optional[bool] = None
    generalNotes: Optional[str] = Field(default=None, max_length=10000)

class VaultConfigIn(BaseModel):
    provider: Literal["none", "azure", "oci"]
    azure: dict = {}
    oci: dict = {}

class UpdateApplyIn(BaseModel):
    force: bool = False


class JudgeEmailTemplatePutIn(BaseModel):
    scope: Literal["global", "state"]
    stateId: Optional[int] = None
    subject: str = Field(..., min_length=1, max_length=300)
    body: str = Field(..., min_length=1, max_length=20000)


class JudgeEmailPreviewIn(BaseModel):
    subject: Optional[str] = Field(default=None, max_length=300)
    body: Optional[str] = Field(default=None, max_length=20000)
    stateId: Optional[int] = None


class JudgeEmailTestIn(BaseModel):
    toEmail: Optional[str] = None
    subject: Optional[str] = Field(default=None, max_length=300)
    body: Optional[str] = Field(default=None, max_length=20000)
    stateId: Optional[int] = None


class SmtpConfigIn(BaseModel):
    enabled: bool = False
    host: str = Field(default="", max_length=255)
    port: int = Field(default=587, ge=1, le=65535)
    security: Literal["starttls", "ssl", "none"] = "starttls"
    username: str = Field(default="", max_length=255)
    password: Optional[str] = Field(default=None, max_length=1000)
    clearPassword: bool = False
    authType: Literal["basic", "oauth2"] = "basic"
    tenantId: str = Field(default="", max_length=255)
    clientId: str = Field(default="", max_length=255)
    clientSecret: Optional[str] = Field(default=None, max_length=2000)
    defaultFromUser: str = Field(default="", max_length=255)
    fromAddress: str = Field(default="TSA <no-reply@example.org>", max_length=255)
    replyTo: str = Field(default="", max_length=255)
    timeoutSeconds: int = Field(default=15, ge=3, le=120)


class ImapConfigIn(BaseModel):
    enabled: bool = False
    host: str = Field(default="", max_length=255)
    port: int = Field(default=993, ge=1, le=65535)
    security: Literal["ssl", "starttls", "none"] = "ssl"
    username: str = Field(default="", max_length=255)
    password: Optional[str] = Field(default=None, max_length=1000)
    clearPassword: bool = False
    authType: Literal["basic", "oauth2"] = "basic"
    tenantId: str = Field(default="", max_length=255)
    clientId: str = Field(default="", max_length=255)
    clientSecret: Optional[str] = Field(default=None, max_length=2000)
    mailbox: str = Field(default="INBOX", max_length=128)
    pollIntervalSeconds: int = Field(default=300, ge=30, le=86400)
    timeoutSeconds: int = Field(default=15, ge=3, le=120)


class EmailConfigPutIn(BaseModel):
    smtp: SmtpConfigIn
    imap: ImapConfigIn


class SmtpTestIn(BaseModel):
    smtp: Optional[SmtpConfigIn] = None
    sendTestTo: Optional[str] = None


class ImapTestIn(BaseModel):
    imap: Optional[ImapConfigIn] = None


class TlsSetupIn(BaseModel):
    domain: str = Field(..., min_length=4, max_length=255)
    email: str = Field(default="", max_length=255)
    dnsProvider: Literal["cloudflare", "azure", "route53", "he", "godaddy", "manual"] = "cloudflare"
    apiToken: str = Field(default="", max_length=2000)


class TlsRenewIn(BaseModel):
    dryRun: bool = False


class TlsManualStartIn(BaseModel):
    domain: str = Field(..., min_length=4, max_length=255)
    email: str = Field(default="", max_length=255)


class TlsManualCompleteIn(BaseModel):
    domain: str = Field(default="", max_length=255)


class EntraConfigIn(BaseModel):
    enabled: bool = False
    tenantId: str = Field(default="", max_length=255)
    clientId: str = Field(default="", max_length=255)
    clientSecret: str = Field(default="", max_length=2000)
    adminGroupId: str = Field(default="", max_length=255)
    judgeGroupId: str = Field(default="", max_length=255)
    studentGroupId: str = Field(default="", max_length=255)
    requireGroupMembership: bool = False


# ── TLS / Let's Encrypt (DNS-01) helpers ────────────────────────────────────


def _run_cmd(cmd: list[str], timeout: int = 300) -> tuple[int, str]:
    """Run a command, returning (returncode, combined output). Never raises for a missing binary."""
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return proc.returncode, f"{proc.stdout or ''}{proc.stderr or ''}"
    except FileNotFoundError:
        return 127, f"command not found: {cmd[0]}"
    except subprocess.TimeoutExpired:
        return 124, f"command timed out after {timeout}s: {' '.join(cmd)}"


def _certbot_installed() -> bool:
    return shutil.which("certbot") is not None


def _cert_expiry(domain: str) -> Optional[str]:
    """Return the ISO-8601 notAfter date of the live certificate for a domain, or None."""
    if not domain:
        return None
    pem = Path(f"/etc/letsencrypt/live/{domain}/fullchain.pem")
    if not pem.exists():
        return None
    rc, out = _run_cmd(["openssl", "x509", "-enddate", "-noout", "-in", str(pem)], timeout=15)
    if rc != 0:
        return None
    match = re.search(r"notAfter=(\w{3} +\d+ +[\d:]+ +\d+)", out)
    if not match:
        return None
    try:
        return parsedate_to_datetime(match.group(1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError):
        return None


def _certbot_timer_enabled() -> bool:
    """True when certbot.timer is enabled on systemd (False on non-systemd hosts)."""
    rc, _ = _run_cmd(["systemctl", "is-enabled", "certbot.timer"], timeout=15)
    return rc == 0


def _dns_credentials_path(store: JsonStore) -> Path:
    """Preferred credentials file location; falls back to the data dir when /etc/tsa is unwritable."""
    try:
        etc_dir = Path("/etc/tsa")
        etc_dir.mkdir(parents=True, exist_ok=True)
        if os.access(etc_dir, os.W_OK):
            return etc_dir / "dns-credentials.ini"
    except OSError:
        pass
    return Path(store.data_dir) / "dns-credentials.ini"


def _dns_credentials_content(provider: str, token: str) -> str:
    """Render a certbot DNS plugin credentials ini for the given provider."""
    if provider == "cloudflare":
        return f"# TSA DNS-01 credentials (certbot-dns-cloudflare)\ndns_cloudflare_api_token = {token}\n"
    if provider == "azure":
        return (
            "# TSA DNS-01 credentials (certbot-dns-azure)\n"
            "[dns_azure]\n"
            f"azure_dns_api_token = {token}\n"
        )
    if provider == "he":
        return (
            "# TSA DNS-01 credentials (certbot-dns-he)\n"
            "[dns_he]\n"
            f"dns_he_token = {token}\n"
        )
    if provider == "godaddy":
        return (
            "# TSA DNS-01 credentials (certbot-dns-godaddy)\n"
            "[dns_godaddy]\n"
            f"dns_godaddy_key = {token}\n"
        )
    return (
        "# TSA DNS-01 credentials (certbot-dns-route53)\n"
        "[dns_route53]\n"
        f"aws_access_key_id = {token}\n"
    )


def _update_nginx_tls(domain: str) -> tuple[bool, str]:
    """Point the TSA nginx site at the Let's Encrypt cert and reload; (ok, output)."""
    site = NGINX_SITE_PATH
    if not site.exists():
        return True, "No nginx site file at /etc/nginx/sites-available/tsa — skipped nginx update."
    original = site.read_text()
    cert_line = f"ssl_certificate /etc/letsencrypt/live/{domain}/fullchain.pem;"
    key_line = f"ssl_certificate_key /etc/letsencrypt/live/{domain}/privkey.pem;"
    if re.search(r"^[ \t]*ssl_certificate\s", original, re.M):
        updated = re.sub(r"^[ \t]*ssl_certificate\s+[^;]+;", cert_line, original, flags=re.M)
        updated = re.sub(r"^[ \t]*ssl_certificate_key\s+[^;]+;", key_line, updated, flags=re.M)
    else:
        updated = f"{cert_line}\n{key_line}\n{original}"
    site.write_text(updated)
    rc, out = _run_cmd(["nginx", "-t"], timeout=30)
    if rc != 0:
        site.write_text(original)
        return False, f"nginx -t failed — site config restored:\n{out}"
    rc, out = _run_cmd(["systemctl", "reload", "nginx"], timeout=30)
    if rc != 0:
        return False, f"nginx config updated but reload failed:\n{out}"
    return True, "nginx site updated to the Let's Encrypt certificate and reloaded."


@router.get("/tls", response_model=Dict[str, Any])
async def get_tls_status(
    request: Request,
    admin: dict = Depends(require_role("ADMIN")),
):
    """Return the current DNS-01 TLS configuration and certificate status (token masked)."""
    store: JsonStore = request.app.state.store
    cfg = store.get_tls_config()
    domain = str(cfg.get("domain") or "")
    cred_path = _dns_credentials_path(store)
    return {
        "domain": domain,
        "email": cfg.get("email") or "",
        "dnsProvider": cfg.get("dnsProvider") or "cloudflare",
        "hasCredentials": bool(cfg.get("apiToken")) and cred_path.exists(),
        "certExpiresAt": _cert_expiry(domain),
        "autoRenewEnabled": _certbot_timer_enabled(),
        "lastMessage": cfg.get("lastMessage") or "",
        "apiToken": "***" if cfg.get("apiToken") else "",
    }


@router.post("/tls/setup", response_model=Dict[str, Any])
async def setup_tls(
    request: Request,
    body: TlsSetupIn,
    admin: dict = Depends(require_role("ADMIN")),
):
    """Issue a Let's Encrypt certificate via DNS-01, wire nginx to it, and enable auto-renew."""
    store: JsonStore = request.app.state.store
    domain = body.domain.strip().lower()
    if not TLS_DOMAIN_RE.match(domain):
        raise HTTPException(400, "Invalid domain name")
    current = store.get_tls_config()
    token = body.apiToken
    if token in ("", "***"):
        token = current.get("apiToken") or ""

    if not _certbot_installed():
        raise HTTPException(
            500,
            "certbot is not installed on this server. Install certbot and the matching DNS plugin "
            "(e.g. `sudo apt install certbot python3-certbot-dns-cloudflare`) and retry.",
        )

    cred_path = _dns_credentials_path(store)
    cred_path.write_text(_dns_credentials_content(body.dnsProvider, token))
    os.chmod(cred_path, 0o600)

    cmd = [
        "certbot", "certonly", "--non-interactive", "--agree-tos",
        f"--dns-{body.dnsProvider}",
        f"--dns-{body.dnsProvider}-credentials", str(cred_path),
        "-d", domain,
    ]
    if body.email.strip():
        cmd += ["--email", body.email.strip()]
    else:
        cmd.append("--register-unsafely-without-email")
    rc, out = _run_cmd(cmd, timeout=600)

    if rc == 0:
        nginx_ok, nginx_out = _update_nginx_tls(domain)
        _, timer_out = _run_cmd(["systemctl", "enable", "--now", "certbot.timer"], timeout=30)
        message = (
            f"Certificate issued for {domain}."
            + ("" if nginx_ok else f" nginx: {nginx_out}")
            + (f" certbot.timer: {timer_out.strip()}" if timer_out.strip() else "")
        )
    else:
        message = f"certbot failed for {domain} (exit {rc})."

    store.save_tls_config(
        {
            "domain": domain,
            "email": body.email.strip(),
            "dnsProvider": body.dnsProvider,
            "apiToken": token,
            "lastMessage": message,
        },
        updated_by=admin.get("email", "admin"),
    )
    return {
        "ok": rc == 0,
        "domain": domain,
        "returnCode": rc,
        "output": out,
        "message": message,
    }


@router.post("/tls/renew", response_model=Dict[str, Any])
async def renew_tls(
    request: Request,
    body: TlsRenewIn = TlsRenewIn(),
    admin: dict = Depends(require_role("ADMIN")),
):
    """Run `certbot renew` (optionally a dry run) and reload nginx afterwards."""
    store: JsonStore = request.app.state.store
    if not _certbot_installed():
        raise HTTPException(
            500,
            "certbot is not installed on this server. Install certbot and retry.",
        )
    cmd = ["certbot", "renew", "--non-interactive"]
    if body.dryRun:
        cmd.append("--dry-run")
    rc, out = _run_cmd(cmd, timeout=600)
    reload_msg = ""
    if rc == 0 and not body.dryRun:
        rrc, rout = _run_cmd(["systemctl", "reload", "nginx"], timeout=30)
        reload_msg = "nginx reloaded." if rrc == 0 else f"nginx reload failed: {rout.strip()}"
    message = (
        f"certbot {'dry-run ' if body.dryRun else ''}renew "
        f"{'succeeded' if rc == 0 else 'failed'} (exit {rc})."
        + (f" {reload_msg}" if reload_msg else "")
    )
    store.save_tls_config({"lastMessage": message}, updated_by=admin.get("email", "admin"))
    return {
        "ok": rc == 0,
        "dryRun": body.dryRun,
        "returnCode": rc,
        "output": out,
        "message": message,
    }


@router.post("/tls/manual-start", response_model=Dict[str, Any])
async def manual_start_tls(
    request: Request,
    body: TlsManualStartIn,
    admin: dict = Depends(require_role("ADMIN")),
):
    """Step 1 of the manual DNS-01 flow: start certbot with an auth hook and
    return the `_acme-challenge` TXT record the admin must add by hand."""
    global _manual_certbot_proc, _manual_challenge_domain
    store: JsonStore = request.app.state.store
    domain = body.domain.strip().lower()
    if not TLS_DOMAIN_RE.match(domain):
        raise HTTPException(400, "Invalid domain name")
    if not _certbot_installed():
        raise HTTPException(
            500,
            "certbot is not installed on this server. Install certbot and retry.",
        )
    if _manual_certbot_proc is not None and _manual_certbot_proc.poll() is None:
        raise HTTPException(409, "A manual DNS-01 challenge is already pending — complete or cancel it first.")

    # Clean up stale challenge artifacts so the hook writes a fresh token.
    for stale in (MANUAL_ACME_TOKEN_PATH, MANUAL_ACME_PROCEED_PATH):
        try:
            stale.unlink()
        except FileNotFoundError:
            pass

    MANUAL_ACME_HOOK_PATH.write_text(_MANUAL_AUTH_HOOK_SCRIPT)
    os.chmod(MANUAL_ACME_HOOK_PATH, 0o700)

    cmd = [
        "certbot", "certonly", "--manual", "--preferred-challenges", "dns",
        "--manual-auth-hook", str(MANUAL_ACME_HOOK_PATH),
        "--non-interactive", "--agree-tos",
        "-d", domain,
    ]
    if body.email.strip():
        cmd += ["--email", body.email.strip()]
    else:
        cmd.append("--register-unsafely-without-email")

    with open(MANUAL_CERTBOT_LOG_PATH, "w") as log_fh:
        _manual_certbot_proc = subprocess.Popen(
            cmd, stdout=log_fh, stderr=subprocess.STDOUT,
        )
    _manual_challenge_domain = domain

    # The auth hook writes the validation token within a second or two; give it 15s.
    token = ""
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if MANUAL_ACME_TOKEN_PATH.exists():
            token = MANUAL_ACME_TOKEN_PATH.read_text().strip()
            if token:
                break
        time.sleep(0.5)

    if not token:
        rc = _manual_certbot_proc.poll()
        output = ""
        if MANUAL_CERTBOT_LOG_PATH.exists():
            output = MANUAL_CERTBOT_LOG_PATH.read_text()
        if rc is None:
            _manual_certbot_proc.kill()
        _manual_certbot_proc = None
        _manual_challenge_domain = ""
        raise HTTPException(
            502,
            f"certbot did not produce a challenge token within 15s (exit {rc}).\n{output}".strip(),
        )

    store.save_tls_config(
        {"dnsProvider": "manual", "lastMessage": f"Manual DNS-01 challenge started for {domain}."},
        updated_by=admin.get("email", "admin"),
    )
    return {
        "ok": True,
        "recordName": f"_acme-challenge.{domain}",
        "recordValue": token,
    }


@router.post("/tls/manual-complete", response_model=Dict[str, Any])
async def manual_complete_tls(
    request: Request,
    body: TlsManualCompleteIn = TlsManualCompleteIn(),
    admin: dict = Depends(require_role("ADMIN")),
):
    """Step 2 of the manual DNS-01 flow: signal the hook to proceed, wait for
    certbot to finish, and wire nginx to the new certificate."""
    global _manual_certbot_proc, _manual_challenge_domain
    store: JsonStore = request.app.state.store
    proc = _manual_certbot_proc
    if proc is None:
        raise HTTPException(409, "No pending manual DNS-01 challenge — start one first.")

    domain = body.domain.strip().lower() or _manual_challenge_domain
    MANUAL_ACME_PROCEED_PATH.touch()

    try:
        rc = proc.wait(timeout=660)
    except subprocess.TimeoutExpired:
        proc.kill()
        rc = proc.wait()
        output = MANUAL_CERTBOT_LOG_PATH.read_text() if MANUAL_CERTBOT_LOG_PATH.exists() else ""
        _manual_certbot_proc = None
        _manual_challenge_domain = ""
        return {
            "ok": False,
            "domain": domain,
            "returnCode": rc,
            "output": f"certbot did not finish after the TXT record was signalled.\n{output}",
        }

    output = MANUAL_CERTBOT_LOG_PATH.read_text() if MANUAL_CERTBOT_LOG_PATH.exists() else ""
    message = ""
    if rc == 0 and domain:
        nginx_ok, nginx_out = _update_nginx_tls(domain)
        _, timer_out = _run_cmd(["systemctl", "enable", "--now", "certbot.timer"], timeout=30)
        message = (
            f"Manual DNS-01 certificate issued for {domain}."
            + ("" if nginx_ok else f" nginx: {nginx_out}")
            + (f" certbot.timer: {timer_out.strip()}" if timer_out.strip() else "")
        )
    elif rc != 0:
        message = f"certbot failed for {domain or 'unknown domain'} (exit {rc})."

    store.save_tls_config({"lastMessage": message}, updated_by=admin.get("email", "admin"))
    _manual_certbot_proc = None
    _manual_challenge_domain = ""
    return {
        "ok": rc == 0,
        "domain": domain,
        "returnCode": rc,
        "output": output,
        "message": message,
    }


# ── Microsoft Entra ID (Azure AD) SSO ──────────────────────────────────────


@router.get("/entra", response_model=Dict[str, Any])
async def get_entra_config(
    request: Request,
    admin: dict = Depends(require_role("ADMIN")),
):
    """Return the Entra ID SSO configuration with the client secret masked."""
    store: JsonStore = request.app.state.store
    cfg = store.get_entra_config()
    secret = str(cfg.get("clientSecret") or "")
    return {
        "enabled": bool(cfg.get("enabled")),
        "tenantId": cfg.get("tenantId") or "",
        "clientId": cfg.get("clientId") or "",
        "clientSecret": "***" if secret else "",
        "hasClientSecret": bool(secret),
        "adminGroupId": cfg.get("adminGroupId") or "",
        "judgeGroupId": cfg.get("judgeGroupId") or "",
        "studentGroupId": cfg.get("studentGroupId") or "",
        "requireGroupMembership": bool(cfg.get("requireGroupMembership")),
    }


@router.put("/entra", response_model=Dict[str, Any])
async def put_entra_config(
    request: Request,
    body: EntraConfigIn,
    admin: dict = Depends(require_role("ADMIN")),
):
    """Save the Entra ID SSO configuration; a masked ('***') secret keeps the stored value."""
    store: JsonStore = request.app.state.store
    # Blank or the masked placeholder ('***') keeps the stored secret (same as the TLS token field).
    if body.clientSecret in ("", "***"):
        secret = str(store.get_entra_config().get("clientSecret") or "")
    else:
        secret = body.clientSecret
    saved = store.save_entra_config(
        {
            "enabled": body.enabled,
            "tenantId": body.tenantId.strip(),
            "clientId": body.clientId.strip(),
            "clientSecret": secret,
            "adminGroupId": body.adminGroupId.strip(),
            "judgeGroupId": body.judgeGroupId.strip(),
            "studentGroupId": body.studentGroupId.strip(),
            "requireGroupMembership": body.requireGroupMembership,
        },
        updated_by=admin.get("email", "admin"),
    )
    return {
        "enabled": bool(saved.get("enabled")),
        "tenantId": saved.get("tenantId") or "",
        "clientId": saved.get("clientId") or "",
        "clientSecret": "***" if saved.get("clientSecret") else "",
        "hasClientSecret": bool(saved.get("clientSecret")),
        "adminGroupId": saved.get("adminGroupId") or "",
        "judgeGroupId": saved.get("judgeGroupId") or "",
        "studentGroupId": saved.get("studentGroupId") or "",
        "requireGroupMembership": bool(saved.get("requireGroupMembership")),
    }


def _sync_entra_group_users(store: JsonStore, cfg: dict) -> None:
    """Pull members from the 3 configured Entra ID groups into the local user store."""
    import urllib.request
    import urllib.parse

    tenant_id = str(cfg.get("tenantId") or "").strip()
    client_id = str(cfg.get("clientId") or "").strip()
    client_secret = str(cfg.get("clientSecret") or "").strip()
    if not tenant_id or not client_id or not client_secret:
        return

    token_url = f"https://login.microsoftonline.com/{urllib.parse.quote(tenant_id)}/oauth2/v2.0/token"
    token_data = urllib.parse.urlencode({
        "client_id": client_id,
        "client_secret": client_secret,
        "scope": "https://graph.microsoft.com/.default",
        "grant_type": "client_credentials",
    }).encode("utf-8")
    req = urllib.request.Request(token_url, data=token_data, method="POST")
    with urllib.request.urlopen(req, timeout=10) as resp:
        tok = json.loads(resp.read().decode("utf-8")).get("access_token")
    if not tok:
        return

    existing_by_email = {str(u.get("email") or "").lower(): u for u in store.list_users(include_super_admins=True)}
    default_state_id = (store.list_states() or [{}])[0].get("id")
    now = datetime.now(timezone.utc).isoformat()

    for gid_key, role in (("adminGroupId", "ADMIN"), ("judgeGroupId", "JUDGE"), ("studentGroupId", "COMPETITOR")):
        gid = str(cfg.get(gid_key) or "").strip()
        if not gid:
            continue
        url = f"https://graph.microsoft.com/v1.0/groups/{urllib.parse.quote(gid)}/members?$select=id,displayName,mail,userPrincipalName"
        g_req = urllib.request.Request(url, headers={"Authorization": f"Bearer {tok}"})
        with urllib.request.urlopen(g_req, timeout=10) as resp:
            members = json.loads(resp.read().decode("utf-8")).get("value", [])
        for m in members:
            email = str(m.get("mail") or m.get("userPrincipalName") or "").strip().lower()
            if not email or email in existing_by_email:
                continue
            name = str(m.get("displayName") or email.split("@")[0]).strip()
            user_rec = {
                "id": store.next_id("user"),
                "email": email,
                "name": name,
                "role": role,
                "stateId": default_state_id,
                "entraOid": str(m.get("id") or ""),
                "authProvider": "entra",
                "createdAt": now,
            }
            store.save_user(user_rec)
            existing_by_email[email] = user_rec


@router.get("/users", response_model=List[Dict[str, Any]])
async def list_users(
    request: Request,
    stateId: Optional[int] = Query(None),
    pendingJudges: bool = Query(False),
    admin: dict = Depends(require_role("ADMIN")),
):
    store: JsonStore = request.app.state.store
    entra_cfg = store.get_entra_config()
    if entra_cfg.get("enabled"):
        try:
            _sync_entra_group_users(store, entra_cfg)
        except Exception:
            pass
    if not is_super_admin(admin):
        if stateId is not None and stateId != admin["stateId"]:
            raise HTTPException(403, "State access denied")
        effective_state_id = admin["stateId"]
    else:
        effective_state_id = stateId

    users = store.list_users(state_id=effective_state_id, include_super_admins=is_super_admin(admin))
    if pendingJudges:
        users = [u for u in users if u.get("judgeRequested")]
    else:
        users = [u for u in users if not u.get("judgeRequested")]
    users.sort(key=lambda u: (not u.get("judgeRequested"), u["createdAt"]), reverse=True)
    state_map = {s["id"]: s["name"] for s in store.list_states()}
    return [_user_summary(u, state_map) for u in users]

@router.post("/users", status_code=201, response_model=Dict[str, Any])
async def create_user(
    request: Request,
    body: AdminCreateUserIn,
    admin: dict = Depends(require_role("ADMIN")),
):
    store: JsonStore = request.app.state.store
    if not body.generatePassword and not body.password and not (body.vaultPasswordSecret and body.vaultPasswordSecret.startswith("kv:")):
        raise HTTPException(400, "Either password or vaultPasswordSecret must be provided")
    if body.password and len(body.password) < 8:
        raise HTTPException(400, "Password must be at least 8 characters long")
    if store.find_user_by_email(body.email):
        raise HTTPException(409, "Email already registered")
    password_hash = hash_password(body.password) if body.password else ""
    first_name, last_name = _split_name(body.name)
    user = {
        "id": store.next_id("user"),
        "email": body.email.strip().lower(),
        "passwordHash": password_hash,
        "name": body.name,
        "firstName": first_name,
        "lastName": last_name,
        "role": body.role,
        "stateId": body.stateId,
        "judgeRequested": False,
        "chapter": body.chapter,
        "phone": None,
        "heardFrom": "",
        "returningJudge": False,
        "initialEmailConfirmation": False,
        "hasLaptop": False,
        "finalConfirmation": False,
        "judgingComplete": False,
        "generalNotes": "",
        "createdAt": utc_now_iso(),
    }
    vault_ref = body.vaultPasswordSecret or body.vaultSecretRef
    if vault_ref:
        user["vaultPasswordSecret"] = vault_ref
    if not is_super_admin(admin):
        if body.role == "ADMIN":
            raise HTTPException(403, "Only super admins can create admin accounts")
        if body.stateId is not None and body.stateId != admin["stateId"]:
            raise HTTPException(403, "State admins can only create users in their assigned state")
        user["stateId"] = admin["stateId"]
    else:
        if body.stateId is not None:
            state = store.get_state(body.stateId)
            if not state:
                raise HTTPException(400, "State does not exist")
    temp_pw = None
    if body.generatePassword:
        import secrets
        temp_pw = secrets.token_urlsafe(12)
        user["passwordHash"] = hash_password(temp_pw)
        user["mustChangePassword"] = True

    store.save_user(user)

    email_sent = False
    email_error = None
    if temp_pw and body.sendPasswordEmail:
        try:
            from ..services.notifications import send_mail
            base_url = str(request.base_url).rstrip("/")
            ctx = {
                "name": user["name"],
                "email": user["email"],
                "password": temp_pw,
                "base_url": base_url,
            }
            rule = next((r for r in store.list_email_rules() if r.get("triggerType") == "ON_NEW_USER_PASSWORD"), None)
            if rule is None or rule.get("enabled", True):
                if rule:
                    subj = str(rule.get("subject") or "")
                    body_text = str(rule.get("body") or "")
                    for k, v in ctx.items():
                        subj = subj.replace("{{" + k + "}}", str(v or ""))
                        body_text = body_text.replace("{{" + k + "}}", str(v or ""))
                else:
                    subj, body_text = resolve_system_email_template(store, "newUserPassword", ctx)
                extra = [
                    e.strip()
                    for field in (rule.get("cc", "") if rule else "", rule.get("customEmails", "") if rule else "")
                    for e in str(field).split(",")
                    if e.strip()
                ]
                for rcpt in [user["email"], *extra]:
                    send_mail(to=rcpt, subject=subj, text=body_text, store=store)
                email_sent = True
        except Exception as exc:
            email_error = str(exc)

    state_map = {s["id"]: s["name"] for s in store.list_states()}
    out = _user_summary(user, state_map)
    if temp_pw:
        out["generatedPassword"] = temp_pw
        out["emailSent"] = email_sent
        if email_error:
            out["emailError"] = email_error
    return out


@router.post("/users/{user_id}/reset-temp-password", response_model=Dict[str, Any])
async def reset_temp_password(
    request: Request,
    user_id: int,
    admin: dict = Depends(require_role("ADMIN")),
):
    import secrets
    store: JsonStore = request.app.state.store
    target = store.get_user(user_id)
    if not target:
        raise HTTPException(404, "User not found")
    if not is_super_admin(admin):
        assert_state_access(admin, target.get("stateId"))
    temp_pw = secrets.token_urlsafe(12)
    target["passwordHash"] = hash_password(temp_pw)
    target["mustChangePassword"] = True
    store.save_user(target)

    email_sent = False
    email_error = None
    try:
        from ..services.notifications import send_mail
        base_url = str(request.base_url).rstrip("/")
        send_mail(
            to=target["email"],
            subject="Your TSA Account Temporary Password",
            text=(
                f"Hello {target.get('name', '')},\n\n"
                f"Your temporary password for {base_url} has been reset.\n"
                f"Email: {target['email']}\n"
                f"Temporary Password: {temp_pw}\n\n"
                "You will be required to change this password when you next log in.\n"
            ),
            store=store,
        )
        email_sent = True
    except Exception as exc:
        email_error = str(exc)
    return {"ok": True, "generatedPassword": temp_pw, "emailSent": email_sent, "emailError": email_error}

@router.post("/users/{user_id}/approve-judge", response_model=Dict[str, Any])
async def approve_judge(
    request: Request,
    user_id: int,
    admin: dict = Depends(require_role("ADMIN")),
):
    store: JsonStore = request.app.state.store
    target = store.get_user(user_id)
    if not target:
        raise HTTPException(404, "User not found")
    assert_state_access(admin, target.get("stateId"))
    if target["role"] == "ADMIN":
        raise HTTPException(403, "Cannot promote an admin to judge")
    target["role"] = "JUDGE"
    target["judgeRequested"] = False
    store.save_user(target)
    send_judge_authorization_decision(target["email"], target["name"], approved=True, store=store)
    state_map = {s["id"]: s["name"] for s in store.list_states()}
    return _user_summary(target, state_map)

@router.post("/users/{user_id}/reject-judge", response_model=Dict[str, Any])
async def reject_judge(
    request: Request,
    user_id: int,
    admin: dict = Depends(require_role("ADMIN")),
):
    store: JsonStore = request.app.state.store
    target = store.get_user(user_id)
    if not target:
        raise HTTPException(404, "User not found")
    assert_state_access(admin, target.get("stateId"))
    target["judgeRequested"] = False
    store.save_user(target)
    send_judge_authorization_decision(target["email"], target["name"], approved=False, store=store)
    state_map = {s["id"]: s["name"] for s in store.list_states()}
    return _user_summary(target, state_map)

def _collect_user_signups(store: JsonStore, target: dict) -> list[dict[str, Any]]:
    conferences_by_id = {e["id"]: e for e in store.list_conferences()}
    signups: list[dict[str, Any]] = []
    for sess in store.list_events(state_id=target.get("stateId")):
        slots_by_id = {sl["id"]: sl for sl in sess.get("timeSlots", [])}
        ev = conferences_by_id.get(sess.get("conferenceId"), {})
        for su in sess.get("signups", []):
            if su.get("userId") != target["id"]:
                continue
            slot = slots_by_id.get(su.get("timeSlotId"), {})
            signups.append({
                "id": su.get("id"),
                "eventId": sess.get("id"),
                "eventName": sess.get("name", ""),
                "conferenceId": sess.get("conferenceId"),
                "conferenceName": ev.get("name", ""),
                "role": su.get("role", ""),
                "approved": bool(su.get("approved")),
                "startsAt": slot.get("startsAt", sess.get("startsAt", "")),
                "endsAt": slot.get("endsAt", sess.get("endsAt", "")),
                "room": slot.get("room", ""),
                "teamName": su.get("teamName") or "",
                "chapter": su.get("chapter") or "",
            })
    return signups


@router.get("/users/{user_id}", response_model=Dict[str, Any])
async def get_user_detail(
    request: Request,
    user_id: int,
    admin: dict = Depends(require_role("ADMIN")),
):
    store: JsonStore = request.app.state.store
    target = store.get_user(user_id)
    if not target:
        raise HTTPException(404, "User not found")
    if target.get("stateId") is None and not is_super_admin(admin):
        raise HTTPException(403, "Only super admins can view global admin accounts")
    assert_state_access(admin, target.get("stateId"))
    state_map = {s["id"]: s["name"] for s in store.list_states()}
    return {**_user_summary(target, state_map), "signups": _collect_user_signups(store, target)}


@router.patch("/users/{user_id}", response_model=Dict[str, Any])
async def update_user_detail(
    request: Request,
    user_id: int,
    body: AdminUpdateUserIn,
    admin: dict = Depends(require_role("ADMIN")),
):
    store: JsonStore = request.app.state.store
    target = store.get_user(user_id)
    if not target:
        raise HTTPException(404, "User not found")
    if target.get("stateId") is None and not is_super_admin(admin):
        raise HTTPException(403, "Only super admins can update global admin accounts")
    assert_state_access(admin, target.get("stateId"))
    if target.get("role") == "ADMIN" and not is_super_admin(admin) and target["id"] != admin["id"]:
        raise HTTPException(403, "State admins cannot edit other admin accounts")

    updates = body.model_dump(exclude_unset=True)
    if "email" in updates:
        cleaned_email = str(updates["email"] or "").strip().lower()
        if "@" not in cleaned_email or "." not in cleaned_email.split("@", 1)[1]:
            raise HTTPException(400, "Invalid email format")
        existing = store.find_user_by_email(cleaned_email)
        if existing and existing["id"] != target["id"]:
            raise HTTPException(409, "Email already registered")
        target["email"] = cleaned_email

    if "phone" in updates:
        cleaned_phone = str(updates["phone"] or "").strip()
        if cleaned_phone and not PHONE_RE.match(cleaned_phone):
            raise HTTPException(400, "Phone number must be formatted as 555-444-1234")
        target["phone"] = cleaned_phone or None

    if "firstName" in updates or "lastName" in updates:
        cur_first, cur_last = _split_name(target.get("name", ""))
        fn = str(updates["firstName"] if "firstName" in updates else (target.get("firstName") if target.get("firstName") is not None else cur_first)).strip()
        ln = str(updates["lastName"] if "lastName" in updates else (target.get("lastName") if target.get("lastName") is not None else cur_last)).strip()
        combined = " ".join(p for p in (fn, ln) if p).strip()
        if not combined:
            raise HTTPException(400, "Name cannot be empty")
        target["firstName"] = fn
        target["lastName"] = ln
        target["name"] = combined
    elif "name" in updates:
        cleaned_name = str(updates["name"] or "").strip()
        if not cleaned_name:
            raise HTTPException(400, "Name cannot be empty")
        target["name"] = cleaned_name
        target["firstName"], target["lastName"] = _split_name(cleaned_name)

    if "heardFrom" in updates:
        target["heardFrom"] = str(updates["heardFrom"] or "").strip()
    if "chapter" in updates:
        target["chapter"] = str(updates["chapter"] or "").strip() or None
    if "organizationId" in updates:
        target["organizationId"] = int(updates["organizationId"]) if updates["organizationId"] is not None else None
    if "generalNotes" in updates:
        target["generalNotes"] = str(updates["generalNotes"] or "")

    for bool_field in (
        "returningJudge",
        "initialEmailConfirmation",
        "hasLaptop",
        "finalConfirmation",
        "judgingComplete",
    ):
        if bool_field in updates and updates[bool_field] is not None:
            target[bool_field] = bool(updates[bool_field])

    store.save_user(target)
    state_map = {s["id"]: s["name"] for s in store.list_states()}
    return {**_user_summary(target, state_map), "signups": _collect_user_signups(store, target)}


@router.patch("/users/{user_id}/role", response_model=Dict[str, Any])
async def update_user_role(
    request: Request,
    user_id: int,
    body: RoleIn,
    admin: dict = Depends(require_role("ADMIN")),
):
    store: JsonStore = request.app.state.store
    target = store.get_user(user_id)
    if not target:
        raise HTTPException(404, "User not found")
    assert_state_access(admin, target.get("stateId"))
    if target["id"] == admin["id"]:
        raise HTTPException(400, "Cannot modify own role")
    if not is_super_admin(admin) and (target["role"] == "ADMIN" or body.role == "ADMIN"):
        raise HTTPException(403, "Only super admins can grant or modify admin roles")
    target["role"] = body.role
    store.save_user(target)
    state_map = {s["id"]: s["name"] for s in store.list_states()}
    return _user_summary(target, state_map)

@router.delete("/users/{user_id}", status_code=204)
async def delete_user(
    request: Request,
    user_id: int,
    admin: dict = Depends(require_role("ADMIN")),
):
    store: JsonStore = request.app.state.store
    target = store.get_user(user_id)
    if not target:
        raise HTTPException(404, "User not found")
    assert_state_access(admin, target.get("stateId"))
    if target["id"] == admin["id"]:
        raise HTTPException(400, "Cannot delete own account")
    if target["role"] == "ADMIN" and not is_super_admin(admin):
        raise HTTPException(403, "State admins cannot delete other admins")
    store.delete_user(user_id)

@router.post("/users/{user_id}/password", response_model=Dict[str, Any])
async def reset_user_password(
    request: Request,
    user_id: int,
    body: AdminResetPasswordIn,
    admin: dict = Depends(require_role("ADMIN")),
):
    store: JsonStore = request.app.state.store
    target = store.get_user(user_id)
    if not target:
        raise HTTPException(404, "User not found")
    if not is_super_admin(admin) and target.get("stateId") != admin.get("stateId"):
        raise HTTPException(403, "Access denied: user belongs to another state")
    target["passwordHash"] = hash_password(body.newPassword)
    store.save_user(target)
    return {"ok": True, "message": "User password updated."}

@router.get("/vault", response_model=Dict[str, Any])
async def get_vault_config(
    request: Request,
    admin: dict = Depends(require_super_admin),
):
    store: JsonStore = request.app.state.store
    config = copy.deepcopy(store.get_vault_config())
    if config.get("azure", {}).get("client_secret"):
        config["azure"]["client_secret"] = "***"
    if config.get("oci", {}).get("private_key_pem"):
        config["oci"]["private_key_pem"] = "***"
    config["activeProvider"] = store.vault.active_provider()
    config["encryptionActive"] = True
    return config

@router.put("/vault", response_model=Dict[str, Any])
async def update_vault_config(
    request: Request,
    body: VaultConfigIn,
    admin: dict = Depends(require_super_admin),
):
    store: JsonStore = request.app.state.store
    current_config = store.get_vault_config()
    if body.provider == "azure":
        if body.azure.get("client_secret") == "***":
            body.azure["client_secret"] = current_config["azure"].get("client_secret")
    if body.provider == "oci":
        if body.oci.get("private_key_pem") == "***":
            body.oci["private_key_pem"] = current_config["oci"].get("private_key_pem")
    store.save_vault_config(body.model_dump())
    return await get_vault_config(request=request, admin=admin)

@router.post("/vault/test", response_model=Dict[str, Any])
async def test_vault_connection(
    request: Request,
    admin: dict = Depends(require_super_admin),
):
    store: JsonStore = request.app.state.store
    return store.vault.test_connection()

@router.get("/update/status", response_model=Dict[str, Any])
async def get_update_status(
    request: Request,
    fetch: bool = False,
    admin: dict = Depends(require_super_admin),
):
    return fetch_update_status(fetch=fetch)

@router.post("/update/apply", response_model=Dict[str, Any])
async def apply_update(
    request: Request,
    body: UpdateApplyIn = UpdateApplyIn(),
    admin: dict = Depends(require_super_admin),
):
    result = run_trigger_update(body.force)
    if not result["ok"]:
        raise HTTPException(500, result["message"])
    return result

@router.post("/update/check", response_model=Dict[str, Any])
async def check_update(
    request: Request,
    admin: dict = Depends(require_super_admin),
):
    return fetch_update_status(fetch=True)

@router.get("/sample-data", response_model=Dict[str, Any])
async def get_sample_data_status_endpoint(
    request: Request,
    admin: dict = Depends(require_super_admin),
):
    store: JsonStore = request.app.state.store
    return get_sample_data_status(store)

@router.post("/sample-data/load", response_model=Dict[str, Any])
async def load_sample_data_endpoint(
    request: Request,
    admin: dict = Depends(require_super_admin),
):
    store: JsonStore = request.app.state.store
    return load_sample_data(store)

@router.post("/sample-data/purge", response_model=Dict[str, Any])
async def purge_sample_data_endpoint(
    request: Request,
    admin: dict = Depends(require_super_admin),
):
    store: JsonStore = request.app.state.store
    return purge_sample_data(store)


def _sample_judge_slots(store: JsonStore, state_id: Optional[int]) -> list[dict[str, Any]]:
    state_obj = store.get_state(state_id) if state_id is not None else None
    state_name = state_obj["name"] if state_obj else "Sample State"
    return [
        {
            "stateId": state_id,
            "stateName": state_name,
            "conferenceName": f"{state_name} State Conference",
            "eventName": "Software Development",
            "startsAt": "2027-04-10T09:00:00Z",
            "endsAt": "2027-04-10T11:30:00Z",
            "room": "Room 204",
            "location": "Main Convention Center",
        },
        {
            "stateId": state_id,
            "stateName": state_name,
            "conferenceName": f"{state_name} State Conference",
            "eventName": "Robotics & Automation",
            "startsAt": "2027-04-10T13:00:00Z",
            "endsAt": "2027-04-10T15:00:00Z",
            "room": "Hall B",
            "location": "Main Convention Center",
        },
    ]


@router.get("/email-templates/judge-signup", response_model=Dict[str, Any])
async def get_judge_signup_email_templates(
    request: Request,
    stateId: Optional[int] = Query(None),
    admin: dict = Depends(require_role("ADMIN")),
):
    """Return global and state-scoped judge signup email template configuration."""
    store: JsonStore = request.app.state.store
    if not is_super_admin(admin):
        if stateId is not None and stateId != admin.get("stateId"):
            raise HTTPException(403, "Access denied: resource belongs to another state")
        target_state_id = admin.get("stateId")
    else:
        target_state_id = stateId

    if target_state_id is not None and not store.get_state(target_state_id):
        raise HTTPException(404, "State not found")

    all_templates = store.get_email_templates()
    global_cfg = all_templates.get("global", {}) or {}
    states_cfg = all_templates.get("states", {}) or {}
    effective = resolve_judge_email_template(store, state_id=target_state_id)

    state_overrides: dict[str, dict[str, Any]] = {}
    if is_super_admin(admin):
        for sid_str, cfg in states_cfg.items():
            state_overrides[sid_str] = {
                "subject": cfg.get("judgeSignupSubject", ""),
                "body": cfg.get("judgeSignupBody", ""),
                "updatedAt": cfg.get("updatedAt"),
                "updatedBy": cfg.get("updatedBy"),
            }
    elif target_state_id is not None and str(target_state_id) in states_cfg:
        cfg = states_cfg[str(target_state_id)]
        state_overrides[str(target_state_id)] = {
            "subject": cfg.get("judgeSignupSubject", ""),
            "body": cfg.get("judgeSignupBody", ""),
            "updatedAt": cfg.get("updatedAt"),
            "updatedBy": cfg.get("updatedBy"),
        }

    return {
        "isSuperAdmin": is_super_admin(admin),
        "stateId": target_state_id,
        "smtpConfigured": is_smtp_configured(store),
        "defaults": {
            "subject": DEFAULT_JUDGE_SIGNUP_SUBJECT,
            "body": DEFAULT_JUDGE_SIGNUP_BODY,
        },
        "global": {
            "subject": global_cfg.get("judgeSignupSubject") or DEFAULT_JUDGE_SIGNUP_SUBJECT,
            "body": global_cfg.get("judgeSignupBody") or DEFAULT_JUDGE_SIGNUP_BODY,
            "isCustomized": bool(global_cfg.get("judgeSignupSubject") or global_cfg.get("judgeSignupBody")),
            "updatedAt": global_cfg.get("updatedAt"),
            "updatedBy": global_cfg.get("updatedBy"),
        },
        "stateOverrides": state_overrides,
        "effective": effective,
        "placeholders": JUDGE_EMAIL_PLACEHOLDERS,
    }


@router.put("/email-templates/judge-signup", response_model=Dict[str, Any])
async def update_judge_signup_email_template(
    request: Request,
    body: JudgeEmailTemplatePutIn,
    admin: dict = Depends(require_role("ADMIN")),
):
    """Save the global or state-level judge signup confirmation email template."""
    store: JsonStore = request.app.state.store
    subject = body.subject.strip()
    body_text = body.body.strip()
    if not subject or not body_text:
        raise HTTPException(400, "Subject and body must not be blank")

    if body.scope == "global":
        if not is_super_admin(admin):
            raise HTTPException(403, "Only super admins can update the global email template")
        store.save_global_email_template(subject, body_text, updated_by=admin.get("email", "admin"))
        return await get_judge_signup_email_templates(request=request, stateId=None, admin=admin)

    target_state_id = body.stateId if is_super_admin(admin) else admin.get("stateId")
    if body.stateId is not None:
        assert_state_access(admin, body.stateId)
        target_state_id = body.stateId
    if target_state_id is None:
        raise HTTPException(400, "stateId is required for state-scoped email templates")
    if not store.get_state(target_state_id):
        raise HTTPException(404, "State not found")

    store.save_state_email_template(target_state_id, subject, body_text, updated_by=admin.get("email", "admin"))
    return await get_judge_signup_email_templates(request=request, stateId=target_state_id, admin=admin)


@router.delete("/email-templates/judge-signup/state/{state_id}", status_code=204)
async def reset_state_judge_signup_email_template(
    request: Request,
    state_id: int,
    admin: dict = Depends(require_role("ADMIN")),
):
    """Delete a state-specific email template override so it inherits the global template."""
    store: JsonStore = request.app.state.store
    assert_state_access(admin, state_id)
    if not store.get_state(state_id):
        raise HTTPException(404, "State not found")
    store.delete_state_email_template(state_id)
    return None


@router.post("/email-templates/judge-signup/preview", response_model=Dict[str, Any])
async def preview_judge_signup_email_template(
    request: Request,
    body: JudgeEmailPreviewIn,
    admin: dict = Depends(require_role("ADMIN")),
):
    """Render a sample preview of a judge signup confirmation email."""
    store: JsonStore = request.app.state.store
    target_state_id = body.stateId if body.stateId is not None else admin.get("stateId")
    if body.stateId is not None:
        assert_state_access(admin, body.stateId)

    effective = resolve_judge_email_template(store, state_id=target_state_id)
    subj_tpl = body.subject if (body.subject is not None and body.subject.strip()) else effective["subject"]
    body_tpl = body.body if (body.body is not None and body.body.strip()) else effective["body"]

    rendered_subject, rendered_body = render_judge_signup_email(
        template_subject=subj_tpl,
        template_body=body_tpl,
        judge_name=admin.get("name") or "Alex Judge",
        judge_email=admin.get("email") or "judge@example.org",
        slots=_sample_judge_slots(store, target_state_id),
        store=store,
    )
    return {"subject": rendered_subject, "body": rendered_body}


@router.post("/email-templates/judge-signup/test", response_model=Dict[str, Any])
async def send_test_judge_signup_email(
    request: Request,
    body: JudgeEmailTestIn,
    admin: dict = Depends(require_role("ADMIN")),
):
    """Send a test judge signup confirmation email using the supplied or saved template."""
    store: JsonStore = request.app.state.store
    target_state_id = body.stateId if body.stateId is not None else admin.get("stateId")
    if body.stateId is not None:
        assert_state_access(admin, body.stateId)

    recipient = (body.toEmail or admin.get("email") or "").strip()
    if "@" not in recipient or "." not in recipient.split("@")[-1]:
        raise HTTPException(400, "Invalid recipient email address")

    effective = resolve_judge_email_template(store, state_id=target_state_id)
    subj_tpl = body.subject if (body.subject is not None and body.subject.strip()) else effective["subject"]
    body_tpl = body.body if (body.body is not None and body.body.strip()) else effective["body"]

    rendered_subject, rendered_body = render_judge_signup_email(
        template_subject=subj_tpl,
        template_body=body_tpl,
        judge_name=admin.get("name") or "Alex Judge",
        judge_email=recipient,
        slots=_sample_judge_slots(store, target_state_id),
        store=store,
    )
    delivered = send_mail(recipient, rendered_subject, rendered_body, store=store)
    return {
        "ok": True,
        "to": recipient,
        "smtpConfigured": is_smtp_configured(store),
        "delivered": delivered,
        "subject": rendered_subject,
        "body": rendered_body,
    }


SYSTEM_EMAIL_TEMPLATE_DEFAULTS: Dict[str, Dict[str, Any]] = {
    "newUserPassword": {
        "label": "New User Temporary Password Email",
        "placeholders": ["{{name}}", "{{email}}", "{{password}}", "{{base_url}}"],
        "subject": "Your TSA Account Temporary Password",
        "body": (
            "Hello {{name}},\n\n"
            "An account has been created for you at {{base_url}}.\n"
            "Email: {{email}}\n"
            "Temporary Password: {{password}}\n\n"
            "You will be required to change this password when you first log in.\n"
        ),
    },
    "judgeRemoved": {
        "label": "Judge Removed from Conference Email",
        "placeholders": ["{{name}}", "{{email}}", "{{conference_name}}", "{{event_name}}", "{{base_url}}"],
        "subject": "Removed from {{event_name}} ({{conference_name}})",
        "body": (
            "Hello {{name}},\n\n"
            "An administrator has removed you as a judge from {{event_name}} ({{conference_name}}).\n"
            "If you have questions, please contact your conference administrator.\n"
        ),
    },
    "userUnregistered": {
        "label": "User Unregistered from Conference Email",
        "placeholders": ["{{name}}", "{{email}}", "{{conference_name}}", "{{event_name}}", "{{base_url}}"],
        "subject": "Unregistered from {{event_name}} ({{conference_name}})",
        "body": (
            "Hello {{name}},\n\n"
            "You have been unregistered from {{event_name}} ({{conference_name}}).\n"
            "If this was a mistake, you can sign up again at {{base_url}}.\n"
        ),
    },
}


def resolve_system_email_template(store: JsonStore, template_key: str, context: Dict[str, str]) -> tuple[str, str]:
    """Return rendered (subject, body) for a system email template using saved overrides or defaults."""
    meta = SYSTEM_EMAIL_TEMPLATE_DEFAULTS[template_key]
    saved = store.get_system_email_templates().get(template_key) or {}
    subj = str(saved.get("subject") or meta["subject"])
    body = str(saved.get("body") or meta["body"])
    for k, v in context.items():
        token = "{{" + k + "}}"
        subj = subj.replace(token, str(v or ""))
        body = body.replace(token, str(v or ""))
    return subj, body


@router.get("/system-email-templates", response_model=Dict[str, Any])
async def get_system_email_templates_endpoint(
    request: Request,
    admin: dict = Depends(require_role("ADMIN")),
):
    store: JsonStore = request.app.state.store
    saved_all = store.get_system_email_templates()
    items = {}
    for key, meta in SYSTEM_EMAIL_TEMPLATE_DEFAULTS.items():
        saved = saved_all.get(key) or {}
        items[key] = {
            "key": key,
            "label": meta["label"],
            "placeholders": meta["placeholders"],
            "subject": saved.get("subject") or meta["subject"],
            "body": saved.get("body") or meta["body"],
            "updatedAt": saved.get("updatedAt"),
            "updatedBy": saved.get("updatedBy"),
        }
    return {"templates": items}


@router.put("/system-email-templates/{template_key}", response_model=Dict[str, Any])
async def update_system_email_template_endpoint(
    request: Request,
    template_key: str,
    body: Dict[str, Any],
    admin: dict = Depends(require_role("ADMIN")),
):
    if template_key not in SYSTEM_EMAIL_TEMPLATE_DEFAULTS:
        raise HTTPException(404, "Unknown system email template")
    subject = str(body.get("subject") or "").strip()
    body_text = str(body.get("body") or "").strip()
    if not subject or not body_text:
        raise HTTPException(400, "Subject and body are required")
    store: JsonStore = request.app.state.store
    entry = store.save_system_email_template(template_key, subject, body_text, updated_by=admin.get("email", "admin"))
    return {"ok": True, "template": entry}


def _merge_service_password(incoming_pw: Optional[str], clear_pw: bool, stored_pw: str) -> str:
    """Resolve whether to clear, preserve, or replace a stored SMTP/IMAP password."""
    if clear_pw:
        return ""
    if incoming_pw is None or incoming_pw == "***" or incoming_pw == "":
        return stored_pw or ""
    return incoming_pw


def _merge_service_secret(incoming_secret: Optional[str], stored_secret: str) -> str:
    """Preserve the stored Office 365 client secret when the masked placeholder is resubmitted."""
    if incoming_secret is None or incoming_secret == "***":
        return stored_secret or ""
    return incoming_secret


def _mask_email_config(store: JsonStore) -> Dict[str, Any]:
    """Return stored SMTP/IMAP configuration with passwords and OAuth secrets masked."""
    cfg = copy.deepcopy(store.get_email_config())
    smtp_has_pw = bool(cfg["smtp"].get("password"))
    imap_has_pw = bool(cfg["imap"].get("password"))
    cfg["smtp"]["password"] = "***" if smtp_has_pw else ""
    cfg["smtp"]["hasPassword"] = smtp_has_pw
    cfg["imap"]["password"] = "***" if imap_has_pw else ""
    cfg["imap"]["hasPassword"] = imap_has_pw
    smtp_has_secret = bool(cfg["smtp"].get("clientSecret"))
    imap_has_secret = bool(cfg["imap"].get("clientSecret"))
    cfg["smtp"]["clientSecret"] = "***" if smtp_has_secret else ""
    cfg["smtp"]["hasClientSecret"] = smtp_has_secret
    cfg["imap"]["clientSecret"] = "***" if imap_has_secret else ""
    cfg["imap"]["hasClientSecret"] = imap_has_secret
    effective_smtp = resolve_smtp_config(store)
    cfg["effectiveSmtpSource"] = effective_smtp.get("source", "unconfigured")
    cfg["smtpConfigured"] = bool(effective_smtp.get("enabled") and effective_smtp.get("host"))
    return cfg


@router.get("/email-config", response_model=Dict[str, Any])
async def get_email_service_config(
    request: Request,
    admin: dict = Depends(require_super_admin),
):
    """Return masked SMTP and IMAP email service configuration for super admins."""
    store: JsonStore = request.app.state.store
    return _mask_email_config(store)


@router.put("/email-config", response_model=Dict[str, Any])
async def update_email_service_config(
    request: Request,
    body: EmailConfigPutIn,
    admin: dict = Depends(require_super_admin),
):
    """Persist encrypted SMTP and IMAP service settings."""
    store: JsonStore = request.app.state.store
    current = store.get_email_config()
    smtp_pw = _merge_service_password(body.smtp.password, body.smtp.clearPassword, current["smtp"].get("password", ""))
    imap_pw = _merge_service_password(body.imap.password, body.imap.clearPassword, current["imap"].get("password", ""))
    smtp_secret = _merge_service_secret(body.smtp.clientSecret, current["smtp"].get("clientSecret", ""))
    imap_secret = _merge_service_secret(body.imap.clientSecret, current["imap"].get("clientSecret", ""))

    new_cfg = {
        "smtp": {
            "enabled": body.smtp.enabled,
            "host": body.smtp.host.strip(),
            "port": body.smtp.port,
            "security": body.smtp.security,
            "username": body.smtp.username.strip(),
            "password": smtp_pw,
            "authType": body.smtp.authType,
            "tenantId": body.smtp.tenantId.strip(),
            "clientId": body.smtp.clientId.strip(),
            "clientSecret": smtp_secret,
            "defaultFromUser": body.smtp.defaultFromUser.strip(),
            "fromAddress": body.smtp.fromAddress.strip() or "TSA <no-reply@example.org>",
            "replyTo": body.smtp.replyTo.strip(),
            "timeoutSeconds": body.smtp.timeoutSeconds,
        },
        "imap": {
            "enabled": body.imap.enabled,
            "host": body.imap.host.strip(),
            "port": body.imap.port,
            "security": body.imap.security,
            "username": body.imap.username.strip(),
            "password": imap_pw,
            "authType": body.imap.authType,
            "tenantId": body.imap.tenantId.strip(),
            "clientId": body.imap.clientId.strip(),
            "clientSecret": imap_secret,
            "mailbox": body.imap.mailbox.strip() or "INBOX",
            "pollIntervalSeconds": body.imap.pollIntervalSeconds,
            "timeoutSeconds": body.imap.timeoutSeconds,
        },
    }
    store.save_email_config(new_cfg, updated_by=admin.get("email", "admin"))
    return _mask_email_config(store)


@router.post("/email-config/test-smtp", response_model=Dict[str, Any])
async def test_smtp_service(
    request: Request,
    body: SmtpTestIn = SmtpTestIn(),
    admin: dict = Depends(require_super_admin),
):
    """Test SMTP server connectivity and authentication using supplied or saved config."""
    store: JsonStore = request.app.state.store
    current = store.get_email_config()
    if body.smtp is not None:
        draft = body.smtp.model_dump()
        draft["password"] = _merge_service_password(body.smtp.password, body.smtp.clearPassword, current["smtp"].get("password", ""))
        draft["clientSecret"] = _merge_service_secret(body.smtp.clientSecret, current["smtp"].get("clientSecret", ""))
    else:
        draft = current["smtp"]

    if body.sendTestTo and ("@" not in body.sendTestTo or "." not in body.sendTestTo.split("@")[-1]):
        raise HTTPException(400, "Invalid test recipient email address")

    return test_smtp_connection(draft, store=store, send_test_to=body.sendTestTo)


@router.post("/email-config/test-imap", response_model=Dict[str, Any])
async def test_imap_service(
    request: Request,
    body: ImapTestIn = ImapTestIn(),
    admin: dict = Depends(require_super_admin),
):
    """Test IMAP server connectivity, authentication, and mailbox selection."""
    store: JsonStore = request.app.state.store
    current = store.get_email_config()
    if body.imap is not None:
        draft = body.imap.model_dump()
        draft["password"] = _merge_service_password(body.imap.password, body.imap.clearPassword, current["imap"].get("password", ""))
        draft["clientSecret"] = _merge_service_secret(body.imap.clientSecret, current["imap"].get("clientSecret", ""))
    else:
        draft = current["imap"]

    return test_imap_connection(draft, store=store)


@router.get("/email-config/imap/messages", response_model=Dict[str, Any])
async def list_imap_inbox_messages(
    request: Request,
    limit: int = Query(15, ge=1, le=50),
    unseenOnly: bool = Query(False),
    admin: dict = Depends(require_super_admin),
):
    """Fetch recent headers from the configured IMAP mailbox for processing verification."""
    store: JsonStore = request.app.state.store
    return fetch_imap_messages(store, limit=limit, unseen_only=unseenOnly)


@router.get("/email/o365-users", response_model=List[Dict[str, str]])
async def list_o365_users(
    request: Request,
    admin: dict = Depends(require_role("ADMIN")),
):
    """List Office 365 tenant users (displayName + email) for multi-sender default selection."""
    store: JsonStore = request.app.state.store
    cfg = resolve_smtp_config(store)
    if str(cfg.get("authType") or "").lower() != "oauth2":
        raise HTTPException(400, "Office 365 OAuth2 must be configured for SMTP before loading users")
    try:
        return list_office365_users(cfg)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


# ── Feature Modules ──────────────────────────────────────────────────────────

class ModulesUpdateIn(BaseModel):
    membership: Optional[bool] = None
    registration: Optional[bool] = None
    cms: Optional[bool] = None
    rubricScore: Optional[bool] = None
    examCenter: Optional[bool] = None


class BaseUrlIn(BaseModel):
    url: str = Field(..., max_length=500)


@router.get("/base-url", response_model=Dict[str, Any])
async def get_app_base_url(
    request: Request,
    admin: dict = Depends(require_role("ADMIN")),
):
    """Return the public base URL used in emails (admin-configured, env fallback)."""
    store: JsonStore = request.app.state.store
    return {"url": store.get_app_base_url()}


@router.put("/base-url", response_model=Dict[str, Any])
async def put_app_base_url(
    request: Request,
    body: BaseUrlIn,
    admin: dict = Depends(require_role("ADMIN")),
):
    """Update the public base URL used in emails; an empty value resets to the env default."""
    store: JsonStore = request.app.state.store
    payload = store.save_app_base_url(body.url, updated_by=admin.get("email") or "admin")
    return {"url": store.get_app_base_url(), "updatedAt": payload.get("updatedAt")}


@router.get("/modules", response_model=Dict[str, bool])
async def get_feature_modules(
    request: Request,
    admin: dict = Depends(require_role("ADMIN")),
):
    """Return which feature modules are enabled (admin toggle state)."""
    store: JsonStore = request.app.state.store
    cfg = store.get_modules_config()
    return {key: bool(cfg.get(key, False)) for key in JsonStore.MODULE_KEYS}


@router.put("/modules", response_model=Dict[str, bool])
async def put_feature_modules(
    request: Request,
    body: ModulesUpdateIn,
    admin: dict = Depends(require_role("ADMIN")),
):
    """Update feature-module toggles; only keys present in the body are changed."""
    store: JsonStore = request.app.state.store
    updates = {key: value for key, value in body.model_dump().items() if value is not None}
    if not updates:
        raise HTTPException(400, "No module toggles provided")
    payload = store.save_modules_config(updates, updated_by=admin.get("email") or "admin")
    return {key: bool(payload.get(key, False)) for key in JsonStore.MODULE_KEYS}


# ── Conference Portal & Timed Document Release ───────────────────────────────────

class PortalConfigPutIn(BaseModel):
    releaseAt: str = Field(default="", max_length=64)
    accessPassword: Optional[str] = Field(default=None, max_length=200)


@router.get("/portal-config", response_model=Dict[str, Any])
async def get_portal_config(
    request: Request,
    admin: dict = Depends(require_role("ADMIN")),
):
    """Return the public conference portal configuration (release time; password only as a flag)."""
    store: JsonStore = request.app.state.store
    cfg = store.get_portal_config()
    return {
        "releaseAt": cfg.get("releaseAt", ""),
        "hasPassword": bool(cfg.get("accessPasswordHash")),
        "updatedAt": cfg.get("updatedAt"),
    }


@router.put("/portal-config", response_model=Dict[str, Any])
async def put_portal_config(
    request: Request,
    body: PortalConfigPutIn,
    admin: dict = Depends(require_role("ADMIN")),
):
    """Update the portal release time and optionally set a new access password."""
    store: JsonStore = request.app.state.store
    updates: Dict[str, Any] = {"releaseAt": (body.releaseAt or "").strip()}
    if body.accessPassword is not None:
        password = body.accessPassword
        updates["accessPasswordHash"] = hash_password(password) if password else ""
    payload = store.save_portal_config(updates, updated_by=admin.get("email") or "admin")
    return {
        "releaseAt": payload.get("releaseAt", ""),
        "hasPassword": bool(payload.get("accessPasswordHash")),
        "updatedAt": payload.get("updatedAt"),
    }


# ── External Links (JudgePro) ───────────────────────────────────────────────

public_router = APIRouter(prefix="/api/public", tags=["public"])


class LinksPutIn(BaseModel):
    judgeProUrl: str = Field(default="", max_length=500)


@public_router.get("/links", response_model=Dict[str, Any])
async def get_public_links(request: Request):
    """Return the public external-links config (JudgePro URL for the top navbar)."""
    store: JsonStore = request.app.state.store
    cfg = store.get_links_config()
    return {"judgeProUrl": cfg.get("judgeProUrl", "")}


@router.put("/links", response_model=Dict[str, Any])
async def put_links(
    request: Request,
    body: LinksPutIn,
    admin: dict = Depends(require_role("ADMIN")),
):
    """Update the external links config; an empty judgeProUrl hides the navbar link."""
    store: JsonStore = request.app.state.store
    payload = store.save_links_config(
        {"judgeProUrl": (body.judgeProUrl or "").strip()},
        updated_by=admin.get("email") or "admin",
    )
    return {
        "judgeProUrl": payload.get("judgeProUrl", ""),
        "updatedAt": payload.get("updatedAt"),
    }
