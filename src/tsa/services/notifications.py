from __future__ import annotations

import logging
import re
import smtplib
from email.message import EmailMessage
from typing import TYPE_CHECKING, Any, Optional

from tsa.config import get_settings

if TYPE_CHECKING:
    from tsa.store import JsonStore

logger = logging.getLogger(__name__)

DEFAULT_JUDGE_SIGNUP_SUBJECT = "TSA Judge Signup Confirmation: {event_name}"
DEFAULT_JUDGE_SIGNUP_BODY = (
    "Hello {judge_name},\n\n"
    "Thank you for signing up to judge with TSA! Your signup has been confirmed for:\n\n"
    "{slots_summary}\n\n"
    "When you log in at {portal_url}, you can view your Judge Schedule and access the "
    "Event Document Repository (rubrics, rules, and judge guides) for the events you "
    "are signed up to judge.\n\n"
    "Best regards,\n"
    "The TSA Team"
)

JUDGE_EMAIL_PLACEHOLDERS: list[dict[str, str]] = [
    {"token": "{judge_name}", "description": "Judge's full name"},
    {"token": "{judge_email}", "description": "Judge's email address"},
    {"token": "{event_name}", "description": "Conference / event name(s)"},
    {"token": "{session_name}", "description": "Individual event / session name(s)"},
    {"token": "{slot_time}", "description": "Time window(s) for the selected slot(s)"},
    {"token": "{room}", "description": "Assigned room(s)"},
    {"token": "{location}", "description": "Event / session location(s)"},
    {"token": "{state_name}", "description": "State name(s)"},
    {"token": "{slot_count}", "description": "Number of slots in this signup"},
    {"token": "{slots_summary}", "description": "Formatted list of all signed-up slots"},
    {"token": "{portal_url}", "description": "Base URL of the TSA portal"},
]

_PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z0-9_]+)\}")


def send_mail(to: str, subject: str, text: str) -> bool:
    """Send a plain-text email via SMTP, or log in dev mode when SMTP_HOST is unset."""
    cfg = get_settings()
    if not cfg.smtp_host:
        logger.info('[email:dev] to=%s subject="%s"', to, subject)
        return False

    try:
        if cfg.smtp_port == 465:
            server = smtplib.SMTP_SSL(cfg.smtp_host, cfg.smtp_port)
        else:
            server = smtplib.SMTP(cfg.smtp_host, cfg.smtp_port)
            server.starttls()

        if cfg.smtp_user:
            server.login(cfg.smtp_user, cfg.smtp_pass)

        msg = EmailMessage()
        msg.set_content(text)
        msg["Subject"] = subject
        msg["From"] = cfg.smtp_from
        msg["To"] = to

        server.send_message(msg)
        server.quit()
        return True
    except Exception as exc:
        logger.error("Failed to send email to %s: %s", to, exc)
        return False


def _safe_render(template: str, values: dict[str, str]) -> str:
    """Substitute known {placeholder} tokens without failing on stray braces or unknown keys."""
    return _PLACEHOLDER_RE.sub(lambda m: values.get(m.group(1), m.group(0)), template or "")


def _unique_nonempty(items: list[Optional[str]]) -> list[str]:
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
        sess = str(slot.get("sessionName") or "Session").strip()
        ev = str(slot.get("eventName") or "").strip()
        starts = str(slot.get("startsAt") or "").strip()
        ends = str(slot.get("endsAt") or "").strip()
        room = str(slot.get("room") or "TBD").strip()
        loc = str(slot.get("location") or "").strip()
        title = f"{sess} ({ev})" if ev else sess
        when = f"{starts} to {ends}" if (starts or ends) else "Time TBD"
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
) -> tuple[str, str]:
    """Render subject and plain-text body for a judge signup confirmation email."""
    cfg = get_settings()
    base_url = (portal_url or cfg.app_base_url or "").strip()
    event_names = _unique_nonempty([s.get("eventName") for s in slots])
    session_names = _unique_nonempty([s.get("sessionName") for s in slots])
    rooms = _unique_nonempty([s.get("room") for s in slots])
    locations = _unique_nonempty([s.get("location") for s in slots])
    state_names = _unique_nonempty([s.get("stateName") for s in slots])
    slot_times = _unique_nonempty(
        [
            f"{s.get('startsAt', '')} to {s.get('endsAt', '')}".strip()
            for s in slots
            if s.get("startsAt") or s.get("endsAt")
        ]
    )

    values = {
        "judge_name": judge_name or "Judge",
        "judge_email": judge_email or "",
        "event_name": ", ".join(event_names) if event_names else "TSA Event",
        "session_name": ", ".join(session_names) if session_names else "TSA Session",
        "slot_time": "; ".join(slot_times) if slot_times else "TBD",
        "room": ", ".join(rooms) if rooms else "TBD",
        "location": ", ".join(locations) if locations else "TBD",
        "state_name": ", ".join(state_names) if state_names else "",
        "slot_count": str(len(slots)),
        "slots_summary": format_slots_summary(slots),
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
    )
    delivered = send_mail(email, subject, body)
    return {
        "sent": delivered,
        "smtpConfigured": bool(get_settings().smtp_host),
        "subject": subject,
        "body": body,
        "source": tpl["source"],
    }


def send_signup_confirmation(email: str, name: str, event_name: str, role: str) -> None:
    subject = f"Welcome to {event_name}!"
    text = f"Hello {name},\n\nYou have successfully signed up as a {role} for {event_name}.\n\nBest regards,\nThe TSA Team"
    send_mail(email, subject, text)


def send_assignment_notification(email: str, name: str, event_name: str, details: str) -> None:
    subject = f"Assignment for {event_name}"
    text = f"Hello {name},\n\nYou have been assigned to {event_name} with the following details:\n{details}\n\nBest regards,\nThe TSA Team"
    send_mail(email, subject, text)


def send_judge_approval_request(
    admin_emails: list[str],
    applicant_name: str,
    applicant_email: str,
    event_name: str | None = None,
) -> None:
    unique_emails = set(filter(None, admin_emails))
    subject = f"Judge Approval Request for {applicant_name}"
    text = (
        f"Dear Admin,\n\nAn applicant named {applicant_name} ({applicant_email}) has requested to become a judge. "
        f"Please review their application.\n\nEvent: {event_name if event_name else 'N/A'}\n\nBest regards,\nThe TSA Team"
    )

    for email in unique_emails:
        send_mail(email, subject, text)


def send_judge_authorization_decision(
    email: str,
    name: str,
    approved: bool,
    event_name: str | None = None,
) -> None:
    subject = "Judge Authorization Decision"
    text = (
        f"Hello {name},\n\nYour request to become a judge for {event_name if event_name else 'the event'} "
        f"has been {'approved' if approved else 'denied'}.\n\nBest regards,\nThe TSA Team"
    )
    send_mail(email, subject, text)
