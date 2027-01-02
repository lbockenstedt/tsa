from __future__ import annotations

import base64
from datetime import datetime, timezone
import email as email_stdlib
from email.header import decode_header
from email.message import EmailMessage
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
import html as html_lib
import imaplib
import logging
import re
import smtplib
from typing import TYPE_CHECKING, Any, Optional
from urllib.parse import quote

import httpx

from tsa.config import get_settings

if TYPE_CHECKING:
    from tsa.store import JsonStore

logger = logging.getLogger(__name__)

DEFAULT_JUDGE_SIGNUP_SUBJECT = "TSA Judge Signup Confirmation: {conference_name}"
DEFAULT_JUDGE_SIGNUP_BODY = (
    "Hello {judge_name},\n\n"
    "Thank you for signing up to judge with TSA! Your signup has been confirmed for:\n\n"
    "{slots_summary}\n\n"
    "When you log in at {portal_url}, you can view your Judge Schedule and access the "
    "Conference Document Repository (rubrics, rules, and judge guides) for the conferences you "
    "are signed up to judge.\n\n"
    "Best regards,\n"
    "The TSA Team"
)

JUDGE_EMAIL_PLACEHOLDERS: list[dict[str, str]] = [
    {"token": "{judge_name}", "description": "Judge's full name"},
    {"token": "{judge_email}", "description": "Judge's email address"},
    {"token": "{conference_name}", "description": "Conference / conference name(s)"},
    {"token": "{event_name}", "description": "Individual conference / event name(s)"},
    {"token": "{slot_time}", "description": "Time window(s) for the selected slot(s)"},
    {"token": "{room}", "description": "Assigned room(s)"},
    {"token": "{location}", "description": "Conference / event location(s)"},
    {"token": "{state_name}", "description": "State name(s)"},
    {"token": "{slot_count}", "description": "Number of slots in this signup"},
    {"token": "{slots_summary}", "description": "Formatted list of all signed-up slots"},
    {"token": "{{schedule_table}}", "description": "HTML table (Conference, Room, Day, Time) of all signed-up events"},
    {"token": "{portal_url}", "description": "Base URL of the TSA portal"},
]

# Matches both single-brace {token} and double-brace {{token}} placeholders.
_PLACEHOLDER_RE = re.compile(r"\{{1,2}([a-zA-Z0-9_]+)\}{1,2}")

_HTML_TAG_RE = re.compile(r"<[a-zA-Z][^>]*>")


def looks_like_html(body: str) -> bool:
    """Return True when the body already contains HTML tags."""
    return bool(_HTML_TAG_RE.search(body or ""))


def ensure_html_body(body: str) -> str:
    """Return the body as HTML, escaping plain text and converting newlines to <br> when needed."""
    text = body or ""
    if looks_like_html(text):
        return text
    return html_lib.escape(text, quote=False).replace("\n", "<br>")


def _parse_slot_dt(raw: Any) -> datetime | None:
    """Parse an ISO-8601 slot datetime, returning None when missing or unparseable."""
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def _format_readable_time(dt: datetime) -> str:
    """Format a datetime's time portion as '9:00 AM' (12-hour, no leading zero)."""
    hour12 = dt.hour % 12 or 12
    meridiem = dt.strftime("%p")
    return f"{hour12}:{dt.minute:02d} {meridiem}"


def format_readable_dt(iso_str: str) -> str:
    """Format an ISO-8601 timestamp as 'Thu, Apr 15, 2027 9:00 AM'.

    The timestamp is rendered as stored (a trailing 'Z' means UTC; no
    timezone conversion is applied). Unparseable input falls back to the
    original stripped string so callers never lose data.
    """
    raw = str(iso_str or "").strip()
    dt = _parse_slot_dt(raw)
    if dt is None:
        return raw
    day = f"{dt.strftime('%a, %b')} {dt.day}, {dt.year}"
    return f"{day} {_format_readable_time(dt)}"


def format_csv_dt(iso_str: str) -> str:
    """Format an ISO-8601 timestamp as 'YYYY-MM-DD HH:MM' for CSV export.

    Unparseable input falls back to the original stripped string.
    """
    raw = str(iso_str or "").strip()
    dt = _parse_slot_dt(raw)
    if dt is None:
        return raw
    return dt.strftime("%Y-%m-%d %H:%M")


# Human-readable datetime formats accepted by CSV import (after ISO-8601)
_IMPORT_DT_FORMATS = (
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d %I:%M %p",
    "%m/%d/%Y %I:%M %p",
    "%b %d, %Y %I:%M %p",
)


def normalize_dt_iso(raw: str) -> Optional[str]:
    """Normalize an ISO-8601 or human-readable timestamp to canonical ISO-8601.

    Accepts ISO-8601 plus the human-readable formats 'YYYY-MM-DD HH:MM',
    'YYYY-MM-DD HH:MM AM/PM', 'MM/DD/YYYY HH:MM AM/PM', and
    'Mon DD, YYYY HH:MM AM/PM'. The result is always emitted as
    'YYYY-MM-DDTHH:MM:SSZ': naive times are assumed UTC and UTC offsets are
    converted. Returns None for empty or unparseable input.
    """
    text = str(raw or "").strip()
    if not text:
        return None
    dt = _parse_slot_dt(text)
    if dt is None:
        for fmt in _IMPORT_DT_FORMATS:
            try:
                dt = datetime.strptime(text, fmt)
            except ValueError:
                continue
            break
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.isoformat().replace("+00:00", "Z")


def render_schedule_table_html(slots: list[dict[str, Any]]) -> str:
    """Render an HTML <table> (Conference, Room, Day, Time) of all events/slots a judge is signed up for."""
    if not slots:
        return "<p>(No scheduled events)</p>"
    rows: list[str] = []
    for slot in slots:
        conference_label = str(slot.get("conferenceName") or slot.get("eventName") or "").strip() or "Event"
        room = str(slot.get("room") or "").strip() or "TBD"
        starts_raw = str(slot.get("startsAt") or "").strip()
        ends_raw = str(slot.get("endsAt") or "").strip()
        starts_dt = _parse_slot_dt(starts_raw)
        ends_dt = _parse_slot_dt(ends_raw)
        day = starts_dt.strftime("%a, %b %d, %Y") if starts_dt is not None else (starts_raw or "TBD")
        if starts_dt is not None and ends_dt is not None:
            time_label = f"{_format_readable_time(starts_dt)} - {_format_readable_time(ends_dt)}"
        elif starts_raw or ends_raw:
            time_label = f"{starts_raw or '?'} to {ends_raw or '?'}"
        else:
            time_label = "TBD"
        rows.append(
            "<tr>"
            f"<td>{html_lib.escape(conference_label)}</td>"
            f"<td>{html_lib.escape(room)}</td>"
            f"<td>{html_lib.escape(day)}</td>"
            f"<td>{html_lib.escape(time_label)}</td>"
            "</tr>"
        )
    return (
        '<table border="1" cellpadding="4" cellspacing="0" style="border-collapse:collapse;">'
        "<thead><tr><th>Conference</th><th>Room</th><th>Day</th><th>Time</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody>"
        "</table>"
    )


def _resolve_kv(value: str, store: JsonStore | None) -> str:
    """Resolve kv:<secret-name> via store.vault when available."""
    raw = str(value or "")
    if raw.startswith("kv:") and store is not None:
        resolved = store.vault.resolve_ref(raw)
        if resolved is not None:
            return resolved
    return raw


# ── Office 365 OAuth2 (Microsoft Graph) helpers ─────────────────────────────

GRAPH_TOKEN_URL_TEMPLATE = "https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token"
GRAPH_SCOPE = "https://graph.microsoft.com/.default"
GRAPH_API_BASE = "https://graph.microsoft.com/v1.0"


def _is_oauth2(cfg: dict[str, Any]) -> bool:
    """Return True when the resolved email config selects Office 365 OAuth2 auth."""
    return str(cfg.get("authType") or "basic").lower() == "oauth2"


def _graph_access_token(cfg: dict[str, Any]) -> str:
    """Obtain a Microsoft Graph access token via client_credentials for an OAuth2 config."""
    tenant_id = str(cfg.get("tenantId") or "").strip()
    client_id = str(cfg.get("clientId") or "").strip()
    client_secret = str(cfg.get("clientSecret") or "").strip()
    if not tenant_id or not client_id or not client_secret:
        raise ValueError("Office 365 OAuth2 requires tenantId, clientId, and clientSecret")
    timeout = int(cfg.get("timeoutSeconds") or 15)
    resp = httpx.post(
        GRAPH_TOKEN_URL_TEMPLATE.format(tenant_id=quote(tenant_id, safe="")),
        data={
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": client_secret,
            "scope": GRAPH_SCOPE,
        },
        timeout=timeout,
    )
    if resp.status_code != 200:
        detail = ""
        try:
            detail = str(resp.json().get("error_description") or resp.json().get("error") or "")
        except Exception:
            detail = (resp.text or "")[:200]
        raise ValueError(f"OAuth2 token request failed (HTTP {resp.status_code}): {detail}".strip())
    token = str(resp.json().get("access_token") or "").strip()
    if not token:
        raise ValueError("OAuth2 token response did not include an access_token")
    return token


def _graph_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def parse_cc_list(cc: str | None) -> list[str]:
    """Split a comma-separated CC string into a clean, de-duplicated list of email addresses."""
    seen: set[str] = set()
    out: list[str] = []
    for part in str(cc or "").split(","):
        addr = part.strip()
        if addr and addr.lower() not in seen:
            seen.add(addr.lower())
            out.append(addr)
    return out


def _build_graph_message(to: str, subject: str, body: str,
                         attachments: list[dict[str, Any]] | None = None,
                         cc: str | None = None) -> dict[str, Any]:
    """Build the Microsoft Graph sendMail payload with an HTML body, optional CCs, and optional file attachments."""
    message: dict[str, Any] = {
        "message": {
            "subject": subject,
            "body": {"contentType": "HTML", "content": ensure_html_body(body)},
            "toRecipients": [{"emailAddress": {"address": to}}],
        }
    }
    cc_recipients = parse_cc_list(cc)
    if cc_recipients:
        message["message"]["ccRecipients"] = [{"emailAddress": {"address": addr}} for addr in cc_recipients]
    if attachments:
        message["message"]["attachments"] = [
            {
                "@odata.type": "#microsoft.graph.fileAttachment",
                "name": str(att.get("filename") or "document.bin"),
                "contentType": (str(att.get("contentType") or "").split(";", 1)[0].strip().lower()
                                or "application/octet-stream"),
                "contentBytes": base64.b64encode(att.get("content") or b"").decode("ascii"),
            }
            for att in attachments
        ]
    return message


def _send_mail_graph(cfg: dict[str, Any], to: str, subject: str, text: str,
                     token: str | None = None, from_user: str | None = None,
                     attachments: list[dict[str, Any]] | None = None,
                     cc: str | None = None) -> bool:
    """Deliver a message through Microsoft Graph sendMail using an OAuth2 token."""
    sender = str(from_user or cfg.get("defaultFromUser") or cfg.get("username") or "").strip()
    if not sender:
        raise ValueError("A username (mailbox) is required for Office 365 OAuth2 sending")
    token = token or _graph_access_token(cfg)
    message = _build_graph_message(to, subject, text, attachments=attachments, cc=cc)
    if cfg.get("replyTo"):
        message["message"]["replyTo"] = [{"emailAddress": {"address": str(cfg["replyTo"]).strip()}}]
    timeout = int(cfg.get("timeoutSeconds") or 15)
    resp = httpx.post(
        f"{GRAPH_API_BASE}/users/{quote(sender, safe='@.')}/sendMail",
        json=message,
        headers=_graph_headers(token),
        timeout=timeout,
    )
    if resp.status_code not in (200, 202):
        raise ValueError(f"Graph sendMail failed (HTTP {resp.status_code}): {(resp.text or '')[:200]}")
    return True


def _graph_list_messages(cfg: dict[str, Any], top: int = 10) -> list[dict[str, Any]]:
    """Fetch recent message summaries from the mailbox via Microsoft Graph."""
    username = str(cfg.get("username") or "").strip()
    if not username:
        raise ValueError("A username (mailbox) is required for Office 365 OAuth2 reading")
    token = _graph_access_token(cfg)
    timeout = int(cfg.get("timeoutSeconds") or 15)
    resp = httpx.get(
        f"{GRAPH_API_BASE}/users/{quote(username, safe='@.')}/messages?$top={int(top)}",
        headers=_graph_headers(token),
        timeout=timeout,
    )
    if resp.status_code != 200:
        raise ValueError(f"Graph message list failed (HTTP {resp.status_code}): {(resp.text or '')[:200]}")
    value = resp.json().get("value")
    return value if isinstance(value, list) else []


def list_office365_users(cfg: dict[str, Any], top: int = 100) -> list[dict[str, str]]:
    """Fetch tenant users (display name + email) via Microsoft Graph for multi-sender selection."""
    token = _graph_access_token(cfg)
    timeout = int(cfg.get("timeoutSeconds") or 15)
    resp = httpx.get(
        f"{GRAPH_API_BASE}/users?$select=displayName,mail,userPrincipalName&$top={int(top)}",
        headers=_graph_headers(token),
        timeout=timeout,
    )
    if resp.status_code != 200:
        raise ValueError(f"Graph user list failed (HTTP {resp.status_code}): {(resp.text or '')[:200]}")
    value = resp.json().get("value")
    users: list[dict[str, str]] = []
    for user in (value if isinstance(value, list) else []):
        email_addr = str(user.get("mail") or user.get("userPrincipalName") or "").strip()
        users.append({
            "displayName": str(user.get("displayName") or "").strip(),
            "email": email_addr,
        })
    return users


def _graph_message_to_header_dict(msg: dict[str, Any]) -> dict[str, str]:
    """Map a Graph message object onto the IMAP-style header dict used by the UI."""
    sender = msg.get("from") or {}
    sender_addr = sender.get("emailAddress") or {}
    to_recipients = msg.get("toRecipients") or []
    first_to = (to_recipients[0] or {}).get("emailAddress") or {} if to_recipients else {}
    return {
        "id": str(msg.get("id") or ""),
        "from": str(sender_addr.get("address") or sender_addr.get("name") or ""),
        "to": str(first_to.get("address") or ""),
        "subject": str(msg.get("subject") or "(No Subject)"),
        "date": str(msg.get("receivedDateTime") or ""),
        "messageId": str(msg.get("internetMessageId") or ""),
    }


def resolve_smtp_config(store: JsonStore | None = None, override: dict[str, Any] | None = None) -> dict[str, Any]:
    """Resolve effective outbound SMTP settings (override -> stored config -> env settings)."""
    if override is not None:
        host = str(override.get("host") or "").strip()
        port = int(override.get("port") or 587)
        security = str(override.get("security") or ("ssl" if port == 465 else "starttls")).lower()
        return {
            "enabled": bool(override.get("enabled", True)) and bool(host),
            "host": host,
            "port": port,
            "security": security if security in ("starttls", "ssl", "none") else "starttls",
            "username": str(override.get("username") or "").strip(),
            "password": _resolve_kv(str(override.get("password") or ""), store),
            "authType": str(override.get("authType") or "basic").lower(),
            "tenantId": str(override.get("tenantId") or "").strip(),
            "clientId": str(override.get("clientId") or "").strip(),
            "clientSecret": _resolve_kv(str(override.get("clientSecret") or ""), store),
            "defaultFromUser": str(override.get("defaultFromUser") or "").strip(),
            "fromAddress": str(override.get("fromAddress") or "TSA <no-reply@example.org>").strip(),
            "replyTo": str(override.get("replyTo") or "").strip(),
            "timeoutSeconds": int(override.get("timeoutSeconds") or 15),
            "source": "override",
        }

    if store is not None:
        stored = store.get_email_config().get("smtp", {})
        host = str(stored.get("host") or "").strip()
        if stored.get("enabled") and host:
            port = int(stored.get("port") or 587)
            security = str(stored.get("security") or ("ssl" if port == 465 else "starttls")).lower()
            return {
                "enabled": True,
                "host": host,
                "port": port,
                "security": security if security in ("starttls", "ssl", "none") else "starttls",
                "username": str(stored.get("username") or "").strip(),
                "password": _resolve_kv(str(stored.get("password") or ""), store),
                "authType": str(stored.get("authType") or "basic").lower(),
                "tenantId": str(stored.get("tenantId") or "").strip(),
                "clientId": str(stored.get("clientId") or "").strip(),
                "clientSecret": _resolve_kv(str(stored.get("clientSecret") or ""), store),
                "defaultFromUser": str(stored.get("defaultFromUser") or "").strip(),
                "fromAddress": str(stored.get("fromAddress") or "TSA <no-reply@example.org>").strip(),
                "replyTo": str(stored.get("replyTo") or "").strip(),
                "timeoutSeconds": int(stored.get("timeoutSeconds") or 15),
                "source": "stored",
            }

    env_cfg = get_settings()
    env_host = str(env_cfg.smtp_host or "").strip()
    env_port = int(env_cfg.smtp_port or 587)
    return {
        "enabled": bool(env_host),
        "host": env_host,
        "port": env_port,
        "security": "ssl" if env_port == 465 else "starttls",
        "username": str(env_cfg.smtp_user or "").strip(),
        "password": str(env_cfg.smtp_pass or ""),
        "authType": "basic",
        "tenantId": "",
        "clientId": "",
        "clientSecret": "",
        "defaultFromUser": "",
        "fromAddress": str(env_cfg.smtp_from or "TSA <no-reply@example.org>").strip(),
        "replyTo": "",
        "timeoutSeconds": 15,
        "source": "env" if env_host else "unconfigured",
    }


def is_smtp_configured(store: JsonStore | None = None) -> bool:
    """Return True when outbound SMTP has an active host configured."""
    cfg = resolve_smtp_config(store)
    return bool(cfg.get("enabled") and cfg.get("host"))


def resolve_imap_config(store: JsonStore, override: dict[str, Any] | None = None) -> dict[str, Any]:
    """Resolve effective inbound IMAP configuration."""
    raw = override if override is not None else store.get_email_config().get("imap", {})
    host = str(raw.get("host") or "").strip()
    port = int(raw.get("port") or 993)
    security = str(raw.get("security") or ("ssl" if port == 993 else "starttls")).lower()
    return {
        "enabled": bool(raw.get("enabled")) and bool(host),
        "host": host,
        "port": port,
        "security": security if security in ("ssl", "starttls", "none") else "ssl",
        "username": str(raw.get("username") or "").strip(),
        "password": _resolve_kv(str(raw.get("password") or ""), store),
        "authType": str(raw.get("authType") or "basic").lower(),
        "tenantId": str(raw.get("tenantId") or "").strip(),
        "clientId": str(raw.get("clientId") or "").strip(),
        "clientSecret": _resolve_kv(str(raw.get("clientSecret") or ""), store),
        "mailbox": str(raw.get("mailbox") or "INBOX").strip() or "INBOX",
        "pollIntervalSeconds": int(raw.get("pollIntervalSeconds") or 300),
        "timeoutSeconds": int(raw.get("timeoutSeconds") or 15),
    }


def _open_smtp_client(cfg: dict[str, Any]) -> smtplib.SMTP:
    """Connect and authenticate to an SMTP server using the resolved config."""
    host = cfg["host"]
    port = int(cfg["port"])
    timeout = int(cfg.get("timeoutSeconds") or 15)
    security = cfg.get("security", "starttls")
    if security == "ssl":
        server: smtplib.SMTP = smtplib.SMTP_SSL(host, port, timeout=timeout)
    else:
        server = smtplib.SMTP(host, port, timeout=timeout)
        if security == "starttls":
            server.starttls()
    if cfg.get("username"):
        server.login(cfg["username"], cfg.get("password") or "")
    return server


def _open_imap_client(cfg: dict[str, Any]) -> imaplib.IMAP4:
    """Connect and authenticate to an IMAP server using the resolved config."""
    host = cfg["host"]
    port = int(cfg["port"])
    timeout = int(cfg.get("timeoutSeconds") or 15)
    security = cfg.get("security", "ssl")
    if security == "ssl":
        client: imaplib.IMAP4 = imaplib.IMAP4_SSL(host, port, timeout=timeout)
    else:
        client = imaplib.IMAP4(host, port, timeout=timeout)
        if security == "starttls":
            client.starttls()
    if cfg.get("username"):
        client.login(cfg["username"], cfg.get("password") or "")
    return client


def _attachment_subtype(content_type: Any, filename: str) -> str:
    """Derive a safe MIME subtype from a content type, falling back to the filename extension."""
    ct = str(content_type or "").split(";", 1)[0].strip().lower()
    subtype = ct.split("/", 1)[1].strip() if "/" in ct else ""
    if not subtype and "." in filename:
        subtype = filename.rsplit(".", 1)[-1].lower()
    subtype = re.sub(r"[^A-Za-z0-9._-]", "", subtype)
    return subtype or "octet-stream"


def _build_mime_message(
    to: str,
    subject: str,
    body: str,
    from_address: str,
    reply_to: str | None = None,
    attachments: list[dict[str, Any]] | None = None,
    cc: str | None = None,
) -> MIMEMultipart:
    """Build a multipart/mixed MIME message with an HTML body, optional CCs, and optional file attachments."""
    msg = MIMEMultipart("mixed")
    msg["Subject"] = subject
    msg["From"] = from_address
    msg["To"] = to
    cc_list = parse_cc_list(cc)
    if cc_list:
        msg["Cc"] = ", ".join(cc_list)
    if reply_to:
        msg["Reply-To"] = reply_to
    msg.attach(MIMEText(ensure_html_body(body), "html", "utf-8"))
    for att in attachments or []:
        filename = str(att.get("filename") or "document.bin")
        part = MIMEApplication(att.get("content") or b"", _subtype=_attachment_subtype(att.get("contentType"), filename))
        part.add_header("Content-Disposition", "attachment", filename=filename)
        msg.attach(part)
    return msg


def send_mail(
    to: str,
    subject: str,
    text: str,
    store: JsonStore | None = None,
    smtp_override: dict[str, Any] | None = None,
    from_user: str | None = None,
    attachments: list[dict[str, Any]] | None = None,
    cc: str | None = None,
) -> bool:
    """Send an email via SMTP (HTML body + optional CCs/attachments), or log in dev mode when no SMTP host is active.

    Bodies that already contain HTML tags are sent as-is; plain-text bodies are escaped
    and have their newlines converted to <br> before being sent as HTML.
    """
    cfg = resolve_smtp_config(store, override=smtp_override)
    if not cfg.get("enabled") or not cfg.get("host"):
        extra = f" attachments={len(attachments)}" if attachments else ""
        if parse_cc_list(cc):
            extra += f" cc={cc}"
        logger.info('[email:dev] to=%s subject="%s"%s', to, subject, extra)
        return False

    try:
        if _is_oauth2(cfg):
            return _send_mail_graph(cfg, to, subject, text, from_user=from_user, attachments=attachments, cc=cc)
        server = _open_smtp_client(cfg)
        msg = _build_mime_message(
            to, subject, text, cfg["fromAddress"], reply_to=cfg.get("replyTo"), attachments=attachments, cc=cc
        )
        server.send_message(msg)
        server.quit()
        return True
    except Exception as exc:
        logger.error("Failed to send email to %s: %s", to, exc)
        return False


def test_smtp_connection(
    smtp_cfg: dict[str, Any],
    store: JsonStore | None = None,
    send_test_to: str | None = None,
) -> dict[str, Any]:
    """Verify SMTP connectivity/auth and optionally deliver a test message."""
    resolved = resolve_smtp_config(store, override={**smtp_cfg, "enabled": True})
    if not resolved["host"]:
        return {"ok": False, "message": "SMTP host is required.", "testEmailSent": False}

    if _is_oauth2(resolved):
        try:
            token = _graph_access_token(resolved)
            if send_test_to and send_test_to.strip():
                _send_mail_graph(resolved, send_test_to.strip(), "TSA SMTP Configuration Test",
                                 "This is a test message confirming your TSA Office 365 OAuth2 configuration works.",
                                 token=token)
                return {
                    "ok": True,
                    "message": f"Authenticated with Microsoft Graph (token acquired) and sent test email to {send_test_to.strip()}.",
                    "testEmailSent": True,
                }
            return {
                "ok": True,
                "message": f"Successfully acquired a Microsoft Graph OAuth2 access token for tenant {resolved['tenantId']}.",
                "testEmailSent": False,
            }
        except Exception as exc:
            return {"ok": False, "message": f"Office 365 OAuth2 test failed: {exc}", "testEmailSent": False}

    try:
        server = _open_smtp_client(resolved)
        server.noop()
        if send_test_to and send_test_to.strip():
            msg = EmailMessage()
            msg.set_content("This is a test message confirming your TSA SMTP configuration works.")
            msg["Subject"] = "TSA SMTP Configuration Test"
            msg["From"] = resolved["fromAddress"]
            msg["To"] = send_test_to.strip()
            if resolved.get("replyTo"):
                msg["Reply-To"] = resolved["replyTo"]
            server.send_message(msg)
            server.quit()
            return {
                "ok": True,
                "message": f"Connected to {resolved['host']}:{resolved['port']} and sent test email to {send_test_to.strip()}.",
                "testEmailSent": True,
            }
        server.quit()
        return {
            "ok": True,
            "message": f"Successfully connected and authenticated to SMTP {resolved['host']}:{resolved['port']}.",
            "testEmailSent": False,
        }
    except Exception as exc:
        return {"ok": False, "message": f"SMTP connection failed: {exc}", "testEmailSent": False}


def test_imap_connection(imap_cfg: dict[str, Any], store: JsonStore) -> dict[str, Any]:
    """Verify IMAP connectivity, authentication, and mailbox selection."""
    resolved = resolve_imap_config(store, override={**imap_cfg, "enabled": True})
    if not resolved["host"]:
        return {"ok": False, "message": "IMAP host is required.", "mailbox": resolved["mailbox"], "totalMessages": 0, "unreadMessages": 0}

    if _is_oauth2(resolved):
        try:
            messages = _graph_list_messages(resolved, top=10)
            unread = sum(1 for m in messages if not m.get("isRead", True))
            return {
                "ok": True,
                "message": (
                    f"Authenticated with Microsoft Graph and read {len(messages)} recent message(s) "
                    f"({unread} unread) from the mailbox."
                ),
                "mailbox": "Graph mailbox",
                "totalMessages": len(messages),
                "unreadMessages": unread,
            }
        except Exception as exc:
            return {"ok": False, "message": f"Office 365 OAuth2 inbound test failed: {exc}", "mailbox": "Graph mailbox", "totalMessages": 0, "unreadMessages": 0}

    client: imaplib.IMAP4 | None = None
    try:
        client = _open_imap_client(resolved)
        status, sel_data = client.select(resolved["mailbox"], readonly=True)
        if status != "OK":
            return {"ok": False, "message": f"Could not select mailbox '{resolved['mailbox']}'.", "mailbox": resolved["mailbox"], "totalMessages": 0, "unreadMessages": 0}
        total_msgs = int(sel_data[0]) if sel_data and sel_data[0] else 0
        unseen_status, unseen_data = client.search(None, "UNSEEN")
        unread_count = len(unseen_data[0].split()) if unseen_status == "OK" and unseen_data and unseen_data[0] else 0
        return {
            "ok": True,
            "message": f"Connected to IMAP {resolved['host']}:{resolved['port']} ({resolved['mailbox']}: {total_msgs} total, {unread_count} unread).",
            "mailbox": resolved["mailbox"],
            "totalMessages": total_msgs,
            "unreadMessages": unread_count,
        }
    except Exception as exc:
        return {"ok": False, "message": f"IMAP connection failed: {exc}", "mailbox": resolved["mailbox"], "totalMessages": 0, "unreadMessages": 0}
    finally:
        if client is not None:
            try:
                client.logout()
            except Exception:
                pass


def _decode_mime_header(raw_val: Optional[str]) -> str:
    if not raw_val:
        return ""
    parts: list[str] = []
    for chunk, charset in decode_header(raw_val):
        if isinstance(chunk, bytes):
            parts.append(chunk.decode(charset or "utf-8", errors="replace"))
        else:
            parts.append(str(chunk))
    return "".join(parts).strip()


def fetch_imap_messages(store: JsonStore, limit: int = 15, unseen_only: bool = False) -> dict[str, Any]:
    """Fetch recent message headers from the configured IMAP mailbox for inspection."""
    cfg = resolve_imap_config(store)
    if not cfg.get("enabled") or not cfg.get("host"):
        return {"ok": False, "message": "IMAP service is not enabled or configured.", "mailbox": cfg["mailbox"], "totalMessages": 0, "messages": []}

    if _is_oauth2(cfg):
        try:
            raw_messages = _graph_list_messages(cfg, top=max(int(limit), 10))
            if unseen_only:
                raw_messages = [m for m in raw_messages if not m.get("isRead", True)]
            messages = [_graph_message_to_header_dict(m) for m in raw_messages[-int(limit):]]
            return {
                "ok": True,
                "message": f"Loaded {len(messages)} message(s) from the Office 365 mailbox via Microsoft Graph.",
                "mailbox": "Graph mailbox",
                "totalMessages": len(raw_messages),
                "messages": list(reversed(messages)),
            }
        except Exception as exc:
            return {"ok": False, "message": f"Failed to read Office 365 mailbox: {exc}", "mailbox": "Graph mailbox", "totalMessages": 0, "messages": []}

    client: imaplib.IMAP4 | None = None
    try:
        client = _open_imap_client(cfg)
        status, sel_data = client.select(cfg["mailbox"], readonly=True)
        if status != "OK":
            return {"ok": False, "message": f"Could not select mailbox '{cfg['mailbox']}'.", "mailbox": cfg["mailbox"], "totalMessages": 0, "messages": []}
        total_msgs = int(sel_data[0]) if sel_data and sel_data[0] else 0
        criterion = "UNSEEN" if unseen_only else "ALL"
        s_status, s_data = client.search(None, criterion)
        msg_ids = s_data[0].split() if s_status == "OK" and s_data and s_data[0] else []
        recent_ids = list(reversed(msg_ids[-limit:]))

        messages: list[dict[str, str]] = []
        for raw_id in recent_ids:
            uid_str = raw_id.decode("ascii", errors="replace") if isinstance(raw_id, bytes) else str(raw_id)
            f_status, f_data = client.fetch(raw_id, "(BODY.PEEK[HEADER.FIELDS (FROM TO SUBJECT DATE MESSAGE-ID)])")
            if f_status != "OK" or not f_data:
                continue
            header_bytes = b""
            for item in f_data:
                if isinstance(item, tuple) and len(item) >= 2 and isinstance(item[1], bytes):
                    header_bytes = item[1]
                    break
            parsed = email_stdlib.message_from_bytes(header_bytes)
            messages.append({
                "id": uid_str,
                "from": _decode_mime_header(parsed.get("From")),
                "to": _decode_mime_header(parsed.get("To")),
                "subject": _decode_mime_header(parsed.get("Subject")) or "(No Subject)",
                "date": _decode_mime_header(parsed.get("Date")),
                "messageId": _decode_mime_header(parsed.get("Message-ID")),
            })
        return {
            "ok": True,
            "message": f"Loaded {len(messages)} message(s) from {cfg['mailbox']}.",
            "mailbox": cfg["mailbox"],
            "totalMessages": total_msgs,
            "messages": messages,
        }
    except Exception as exc:
        return {"ok": False, "message": f"Failed to read IMAP mailbox: {exc}", "mailbox": cfg["mailbox"], "totalMessages": 0, "messages": []}
    finally:
        if client is not None:
            try:
                client.logout()
            except Exception:
                pass


def _safe_render(template: str, values: dict[str, str]) -> str:
    """Substitute known {placeholder} tokens without failing on stray braces or unknown keys."""
    return _PLACEHOLDER_RE.sub(lambda m: values.get(m.group(1), m.group(0)), template or "")


def _unique_nonempty(items: list[Optional[str]]) -> list[str]:
    """Return non-empty trimmed strings in order with duplicates removed."""
    seen: set[str] = set()
    out: list[str] = []
    for raw in items:
        val = str(raw or "").strip()
        if val and val not in seen:
            seen.add(val)
            out.append(val)
    return out


def format_slots_summary(slots: list[dict[str, Any]]) -> str:
    """Format one or more judge slot dicts into human-readable bullet lines."""
    if not slots:
        return "- (No slot details)"
    lines = []
    for slot in slots:
        sess = str(slot.get("eventName") or "Event").strip()
        ev = str(slot.get("conferenceName") or "").strip()
        starts = str(slot.get("startsAt") or "").strip()
        ends = str(slot.get("endsAt") or "").strip()
        room = str(slot.get("room") or "TBD").strip()
        loc = str(slot.get("location") or "").strip()
        title = f"{sess} ({ev})" if ev else sess
        when = (
            f"{format_readable_dt(starts)} to {format_readable_dt(ends)}"
            if (starts or ends)
            else "Time TBD"
        )
        parts = [title, when, f"Room: {room}"]
        if loc:
            parts.append(f"Location: {loc}")
        lines.append("- " + " — ".join(parts))
    return "\n".join(lines)


def resolve_judge_email_template(store: JsonStore, state_id: int | None = None) -> dict[str, Any]:
    """Resolve the active judge signup email template (state override -> global -> default)."""
    templates = store.get_email_templates()
    global_cfg = templates.get("global", {}) or {}
    states_cfg = templates.get("states", {}) or {}

    global_subject = str(global_cfg.get("judgeSignupSubject") or "").strip()
    global_body = str(global_cfg.get("judgeSignupBody") or "").strip()

    state_cfg = states_cfg.get(str(state_id), {}) if state_id is not None else {}
    state_subject = str(state_cfg.get("judgeSignupSubject") or "").strip()
    state_body = str(state_cfg.get("judgeSignupBody") or "").strip()
    has_state_override = bool(state_subject or state_body)

    effective_global_subject = global_subject or DEFAULT_JUDGE_SIGNUP_SUBJECT
    effective_global_body = global_body or DEFAULT_JUDGE_SIGNUP_BODY

    if has_state_override:
        return {
            "subject": state_subject or effective_global_subject,
            "body": state_body or effective_global_body,
            "source": "state",
            "hasStateOverride": True,
            "globalSubject": effective_global_subject,
            "globalBody": effective_global_body,
            "updatedAt": state_cfg.get("updatedAt"),
            "updatedBy": state_cfg.get("updatedBy"),
        }

    if global_subject or global_body:
        return {
            "subject": effective_global_subject,
            "body": effective_global_body,
            "source": "global",
            "hasStateOverride": False,
            "globalSubject": effective_global_subject,
            "globalBody": effective_global_body,
            "updatedAt": global_cfg.get("updatedAt"),
            "updatedBy": global_cfg.get("updatedBy"),
        }

    return {
        "subject": DEFAULT_JUDGE_SIGNUP_SUBJECT,
        "body": DEFAULT_JUDGE_SIGNUP_BODY,
        "source": "default",
        "hasStateOverride": False,
        "globalSubject": DEFAULT_JUDGE_SIGNUP_SUBJECT,
        "globalBody": DEFAULT_JUDGE_SIGNUP_BODY,
        "updatedAt": None,
        "updatedBy": None,
    }


def render_judge_signup_email(
    template_subject: str,
    template_body: str,
    judge_name: str,
    judge_email: str,
    slots: list[dict[str, Any]],
    portal_url: str | None = None,
    store: JsonStore | None = None,
) -> tuple[str, str]:
    """Render subject and plain-text body for a judge signup confirmation email."""
    cfg = get_settings()
    base_url = (
        portal_url
        or (store.get_app_base_url() if store is not None else "")
        or cfg.app_base_url
        or ""
    ).strip()
    conference_names = _unique_nonempty([s.get("conferenceName") for s in slots])
    event_names = _unique_nonempty([s.get("eventName") for s in slots])
    rooms = _unique_nonempty([s.get("room") for s in slots])
    locations = _unique_nonempty([s.get("location") for s in slots])
    state_names = _unique_nonempty([s.get("stateName") for s in slots])
    slot_times = _unique_nonempty(
        [
            f"{format_readable_dt(s.get('startsAt') or '')} to {format_readable_dt(s.get('endsAt') or '')}".strip()
            for s in slots
            if s.get("startsAt") or s.get("endsAt")
        ]
    )

    values = {
        "judge_name": judge_name or "Judge",
        "judge_email": judge_email or "",
        "conference_name": ", ".join(conference_names) if conference_names else "TSA Conference",
        "event_name": ", ".join(event_names) if event_names else "TSA Event",
        "slot_time": "; ".join(slot_times) if slot_times else "TBD",
        "room": ", ".join(rooms) if rooms else "TBD",
        "location": ", ".join(locations) if locations else "TBD",
        "state_name": ", ".join(state_names) if state_names else "",
        "slot_count": str(len(slots)),
        "slots_summary": format_slots_summary(slots),
        "schedule_table": render_schedule_table_html(slots),
        "portal_url": base_url,
    }
    rendered_subject = _safe_render(template_subject, values).strip() or DEFAULT_JUDGE_SIGNUP_SUBJECT
    rendered_body = _safe_render(template_body, values)
    return rendered_subject, rendered_body


def send_judge_signup_confirmation(
    store: JsonStore,
    email: str,
    name: str,
    slots: list[dict[str, Any]],
    state_id: int | None = None,
) -> dict[str, Any]:
    """Send the admin-configured confirmation email immediately upon judge signup."""
    tpl = resolve_judge_email_template(store, state_id=state_id)
    subject, body = render_judge_signup_email(
        template_subject=tpl["subject"],
        template_body=tpl["body"],
        judge_name=name,
        judge_email=email,
        slots=slots,
        store=store,
    )
    delivered = send_mail(email, subject, body, store=store)
    return {
        "sent": delivered,
        "smtpConfigured": is_smtp_configured(store),
        "subject": subject,
        "body": body,
        "source": tpl["source"],
    }


def send_signup_confirmation(
    email: str,
    name: str,
    conference_name: str,
    role: str,
    store: JsonStore | None = None,
) -> None:
    """Send a standard signup confirmation email."""
    subject = f"Welcome to {conference_name}!"
    text = f"Hello {name},\n\nYou have successfully signed up as a {role} for {conference_name}.\n\nBest regards,\nThe TSA Team"
    send_mail(email, subject, text, store=store)


def send_assignment_notification(
    email: str,
    name: str,
    conference_name: str,
    details: str,
    store: JsonStore | None = None,
) -> None:
    """Send an assignment notification email to a competitor or judge."""
    subject = f"Assignment for {conference_name}"
    text = f"Hello {name},\n\nYou have been assigned to {conference_name} with the following details:\n{details}\n\nBest regards,\nThe TSA Team"
    send_mail(email, subject, text, store=store)


def send_judge_approval_request(
    admin_emails: list[str],
    applicant_name: str,
    applicant_email: str,
    conference_name: str | None = None,
    store: JsonStore | None = None,
) -> None:
    """Notify admins of a judge approval request."""
    unique_emails = set(filter(None, admin_emails))
    subject = f"Judge Approval Request for {applicant_name}"
    text = (
        f"Dear Admin,\n\nAn applicant named {applicant_name} ({applicant_email}) has requested to become a judge. "
        f"Please review their application.\n\nEvent: {conference_name if conference_name else 'N/A'}\n\nBest regards,\nThe TSA Team"
    )

    for email in unique_emails:
        send_mail(email, subject, text, store=store)


def send_judge_authorization_decision(
    email: str,
    name: str,
    approved: bool,
    conference_name: str | None = None,
    store: JsonStore | None = None,
) -> None:
    """Notify a judge applicant of approval or denial."""
    subject = "Judge Authorization Decision"
    text = (
        f"Hello {name},\n\nYour request to become a judge for {conference_name if conference_name else 'the conference'} "
        f"has been {'approved' if approved else 'denied'}.\n\nBest regards,\nThe TSA Team"
    )
    send_mail(email, subject, text, store=store)
