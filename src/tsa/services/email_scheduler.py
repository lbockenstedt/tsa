from __future__ import annotations

import asyncio
import inspect
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from tsa.config import get_settings
from tsa.services import notifications as _notifications
from tsa.services.notifications import (
    _safe_render,
    _unique_nonempty,
    format_readable_dt,
    format_slots_summary,
    is_smtp_configured,
    render_schedule_table_html,
)
from tsa.store import JsonStore, utc_now_iso

send_mail = _notifications.send_mail
_ORIG_SEND_MAIL = send_mail


def _accepts_kwarg(fn: Any, name: str) -> bool:
    """Return True when a callable accepts a named (or var-keyword) parameter."""
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False
    return any(p.kind is inspect.Parameter.VAR_KEYWORD or p.name == name for p in params.values())


def _accepts_attachments(fn: Any) -> bool:
    """Return True when a callable accepts an attachments keyword (var-keyword or named)."""
    return _accepts_kwarg(fn, "attachments")


def _deliver_mail(to: str, subject: str, text: str, store: Optional[JsonStore] = None,
                  attachments: Optional[list[dict[str, Any]]] = None,
                  cc: Optional[str] = None) -> bool:
    """Dispatch via whichever send_mail reference is active (supports test monkeypatching on either module)."""
    fn = send_mail if send_mail is not _ORIG_SEND_MAIL else _notifications.send_mail
    kwargs: dict[str, Any] = {}
    if attachments and _accepts_attachments(fn):
        kwargs["attachments"] = attachments
    if cc and _accepts_kwarg(fn, "cc"):
        kwargs["cc"] = cc
    return fn(to, subject, text, store=store, **kwargs)

logger = logging.getLogger(__name__)

EMAIL_RULE_PLACEHOLDERS: list[dict[str, str]] = [
    {"token": "{recipient_name}", "description": "Recipient's full name"},
    {"token": "{recipient_email}", "description": "Recipient's email address"},
    {"token": "{recipient_role}", "description": "Recipient role (JUDGE, STUDENT, ADMIN)"},
    {"token": "{judge_name}", "description": "Alias for recipient name"},
    {"token": "{judge_email}", "description": "Alias for recipient email"},
    {"token": "{conference_name}", "description": "Conference / conference name"},
    {"token": "{conference_level}", "description": "Conference level (STATE, REGIONAL, CHAPTER, NATIONAL)"},
    {"token": "{conference_description}", "description": "Conference short description"},
    {"token": "{conference_details}", "description": "Conference longer details"},
    {"token": "{conference_location}", "description": "Conference location"},
    {"token": "{conference_starts_at}", "description": "Conference start date/time"},
    {"token": "{conference_ends_at}", "description": "Conference end date/time"},
    {"token": "{state_name}", "description": "State name"},
    {"token": "{event_name}", "description": "Event name(s)"},
    {"token": "{event_description}", "description": "Event short description(s)"},
    {"token": "{event_details}", "description": "Event details"},
    {"token": "{slot_time}", "description": "Time window(s)"},
    {"token": "{room}", "description": "Assigned room(s)"},
    {"token": "{location}", "description": "Conference or event location"},
    {"token": "{slot_count}", "description": "Number of slots"},
    {"token": "{slots_summary}", "description": "Formatted list of slots"},
    {"token": "{{schedule_table}}", "description": "HTML table (Conference, Room, Day, Time) of all signed-up events"},
    {"token": "{signup_user_name}", "description": "Name of user who signed up (for On Signup rules)"},
    {"token": "{signup_user_email}", "description": "Email of user who signed up (for On Signup rules)"},
    {"token": "{signup_role}", "description": "Role of user who signed up (JUDGE or STUDENT)"},
    {"token": "{portal_url}", "description": "Base URL of the TSA portal"},
]


def _parse_iso_utc(raw: Optional[str]) -> Optional[datetime]:
    """Parse an ISO-8601 string to a timezone-aware UTC datetime."""
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def render_email_rule(
    subject_tpl: str,
    body_tpl: str,
    context: dict[str, Any],
    portal_url: Optional[str] = None,
    store: Optional[JsonStore] = None,
) -> tuple[str, str]:
    """Render an email rule's subject and plain-text body with safe placeholder substitution."""
    cfg = get_settings()
    base_url = (
        portal_url
        or (store.get_app_base_url() if store is not None else "")
        or cfg.app_base_url
        or ""
    ).strip()

    conference = context.get("conference") or {}
    event = context.get("event") or {}
    slots: list[dict[str, Any]] = list(context.get("slots") or [])

    recipient_name = str(context.get("recipientName") or "Participant").strip() or "Participant"
    recipient_email = str(context.get("recipientEmail") or "").strip()
    recipient_role = str(context.get("recipientRole") or "").strip()

    conference_names = _unique_nonempty([conference.get("name"), *[s.get("conferenceName") for s in slots]])
    event_names = _unique_nonempty([event.get("name"), *[s.get("eventName") for s in slots]])
    event_descs = _unique_nonempty([event.get("description"), *[s.get("eventDescription") for s in slots]])
    event_details = _unique_nonempty([event.get("details"), *[s.get("eventDetails") for s in slots]])
    rooms = _unique_nonempty([s.get("room") for s in slots])
    locations = _unique_nonempty([event.get("location"), *[s.get("location") for s in slots], conference.get("location")])
    state_names = _unique_nonempty([context.get("stateName"), *[s.get("stateName") for s in slots]])
    slot_times = _unique_nonempty(
        [
            f"{format_readable_dt(s.get('startsAt') or '')} to {format_readable_dt(s.get('endsAt') or '')}".strip()
            for s in slots
            if s.get("startsAt") or s.get("endsAt")
        ]
    )

    values = {
        "recipient_name": recipient_name,
        "recipient_email": recipient_email,
        "recipient_role": recipient_role,
        "judge_name": recipient_name,
        "judge_email": recipient_email,
        "conference_name": ", ".join(conference_names) if conference_names else "TSA Conference",
        "conference_level": str(conference.get("level") or ""),
        "conference_description": str(conference.get("description") or ""),
        "conference_details": str(conference.get("details") or ""),
        "conference_location": str(conference.get("location") or ""),
        "conference_starts_at": format_readable_dt(conference.get("startsAt") or ""),
        "conference_ends_at": format_readable_dt(conference.get("endsAt") or ""),
        "state_name": ", ".join(state_names) if state_names else "",
        "event_name": ", ".join(event_names) if event_names else "TSA Event",
        "event_description": " | ".join(event_descs),
        "event_details": "\n\n".join(event_details),
        "slot_time": "; ".join(slot_times) if slot_times else "TBD",
        "room": ", ".join(rooms) if rooms else "TBD",
        "location": ", ".join(locations) if locations else "TBD",
        "slot_count": str(len(slots)),
        "slots_summary": format_slots_summary(slots),
        "schedule_table": render_schedule_table_html(slots),
        "signup_user_name": str(context.get("signupUserName") or ""),
        "signup_user_email": str(context.get("signupUserEmail") or ""),
        "signup_role": str(context.get("signupRole") or ""),
        "portal_url": base_url,
    }
    subject = _safe_render(subject_tpl, values).strip() or "TSA Conference Notification"
    body = _safe_render(body_tpl, values)
    return subject, body


def compute_rule_fire_time(rule: dict[str, Any], conference: Optional[dict[str, Any]] = None) -> Optional[datetime]:
    """Compute the UTC datetime when a scheduled rule should fire for an conference (or standalone)."""
    trigger = rule.get("triggerType")
    if trigger == "SPECIFIC_DATE":
        return _parse_iso_utc(rule.get("scheduledAt"))
    if trigger != "RELATIVE_TO_CONFERENCE" or not conference:
        return None

    ref_key = "endsAt" if rule.get("referencePoint") == "CONFERENCE_END" else "startsAt"
    base_dt = _parse_iso_utc(conference.get(ref_key))
    if base_dt is None:
        return None

    val = int(rule.get("offsetValue") or 0)
    unit = rule.get("offsetUnit") or "DAYS"
    if unit == "MINUTES":
        delta = timedelta(minutes=val)
    elif unit == "HOURS":
        delta = timedelta(hours=val)
    else:
        delta = timedelta(days=val)

    if (rule.get("offsetDirection") or "BEFORE") == "BEFORE":
        return base_dt - delta
    return base_dt + delta


def _merge_recipient(
    by_email: dict[str, dict[str, Any]],
    email: Optional[str],
    name: Optional[str],
    role: str,
    user_id: Optional[int],
    slot: Optional[dict[str, Any]] = None,
) -> None:
    cleaned = str(email or "").strip()
    if not cleaned:
        return
    key = cleaned.lower()
    existing = by_email.get(key)
    if existing is None:
        existing = {
            "email": cleaned,
            "name": str(name or "").strip() or cleaned,
            "role": role,
            "userId": user_id,
            "slots": [],
        }
        by_email[key] = existing
    if slot is not None:
        existing["slots"].append(slot)


def resolve_rule_recipients(
    store: JsonStore,
    rule: dict[str, Any],
    conference: Optional[dict[str, Any]] = None,
) -> list[dict[str, Any]]:
    """Resolve deduplicated recipient dicts for a rule and optional conference."""
    roles = set(rule.get("recipientRoles") or [])
    rec_scope = rule.get("recipientScope") or "CONFERENCE_SIGNUPS"
    by_email: dict[str, dict[str, Any]] = {}

    if rec_scope == "CONFERENCE_SIGNUPS" and conference is not None:
        users_by_id = {u["id"]: u for u in store.list_users()}
        state_obj = store.get_state(conference["stateId"]) if conference.get("stateId") is not None else None
        state_name = state_obj.get("name", "") if state_obj else ""

        for sess in store.list_events(state_id=conference.get("stateId"), conference_id=conference.get("id")):
            slots_by_id = {ts["id"]: ts for ts in sess.get("timeSlots", [])}
            for su in sess.get("signups", []):
                su_role = su.get("role")
                target_role = "JUDGE" if su_role == "JUDGE" else ("STUDENT" if su_role == "COMPETITOR" else None)
                if target_role is None or target_role not in roles:
                    continue
                user_obj = users_by_id.get(su.get("userId"))
                if not user_obj:
                    continue
                ts = slots_by_id.get(su.get("timeSlotId"), {})
                slot_dict = {
                    "conferenceName": conference.get("name", ""),
                    "eventName": sess.get("name", ""),
                    "eventDescription": sess.get("description", ""),
                    "eventDetails": sess.get("details", ""),
                    "startsAt": ts.get("startsAt", sess.get("startsAt", "")),
                    "endsAt": ts.get("endsAt", sess.get("endsAt", "")),
                    "room": ts.get("room", ""),
                    "location": sess.get("location") or conference.get("location", ""),
                    "stateName": state_name,
                }
                _merge_recipient(by_email, user_obj.get("email"), user_obj.get("name"), target_role, user_obj.get("id"), slot_dict)

        if "ADMIN" in roles:
            for u in store.list_users(state_id=conference.get("stateId"), include_super_admins=True):
                if u.get("role") == "ADMIN":
                    _merge_recipient(by_email, u.get("email"), u.get("name"), "ADMIN", u.get("id"))
    else:
        target_state_id = conference.get("stateId") if conference is not None else rule.get("stateId")
        users = store.list_users(state_id=target_state_id, include_super_admins=("ADMIN" in roles))
        for u in users:
            u_role = u.get("role")
            mapped_role = "JUDGE" if u_role == "JUDGE" else ("STUDENT" if u_role == "COMPETITOR" else ("ADMIN" if u_role == "ADMIN" else None))
            if mapped_role and mapped_role in roles:
                _merge_recipient(by_email, u.get("email"), u.get("name"), mapped_role, u.get("id"))

    return list(by_email.values())


def _matching_conferences_for_rule(store: JsonStore, rule: dict[str, Any]) -> list[dict[str, Any]]:
    scope = rule.get("scope") or "CONFERENCE"
    if scope == "CONFERENCE":
        ev_id = rule.get("conferenceId")
        ev = store.get_conference(int(ev_id)) if ev_id is not None else None
        return [ev] if ev else []
    if scope == "STATE":
        st_id = rule.get("stateId")
        return store.list_conferences(state_id=st_id) if st_id is not None else []
    return store.list_conferences()


def load_rule_attachments(store: JsonStore, rule: dict[str, Any]) -> list[dict[str, Any]]:
    """Decrypt the uploaded file documents referenced by a rule into mail attachment dicts.

    Missing, non-FILE, or blob-less documents are skipped so a stale attachmentDocIds
    entry never blocks an email from sending.
    """
    attachments: list[dict[str, Any]] = []
    for raw_id in rule.get("attachmentDocIds") or []:
        try:
            doc = store.get_document(int(raw_id))
        except (TypeError, ValueError):
            doc = None
        if not doc or doc.get("kind") != "FILE":
            continue
        raw = store.read_document_blob(int(raw_id))
        if raw is None:
            continue
        attachments.append({
            "filename": str(doc.get("fileName") or f"document-{raw_id}"),
            "content": raw,
            "contentType": str(doc.get("contentType") or "application/octet-stream"),
        })
    return attachments


def _send_and_record(
    store: JsonStore,
    rule: dict[str, Any],
    recipient: dict[str, Any],
    conference: Optional[dict[str, Any]],
    subject: str,
    body: str,
    dedupe_key: str,
    attachments: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    delivered = _deliver_mail(recipient["email"], subject, body, store=store, attachments=attachments,
                              cc=rule.get("cc") or "")
    entry = store.record_email_delivery(
        {
            "ruleId": rule["id"],
            "ruleName": rule.get("name", ""),
            "conferenceId": conference.get("id") if conference else None,
            "conferenceName": conference.get("name", "") if conference else "",
            "stateId": conference.get("stateId") if conference else rule.get("stateId"),
            "recipientEmail": recipient["email"],
            "recipientName": recipient.get("name", ""),
            "recipientRole": recipient.get("role", ""),
            "triggerType": rule.get("triggerType", ""),
            "subject": subject,
            "delivered": bool(delivered),
            "smtpConfigured": is_smtp_configured(store),
            "dedupeKey": dedupe_key,
            "sentAt": utc_now_iso(),
        }
    )
    return entry


def process_due_email_rules(
    store: JsonStore,
    now: Optional[datetime] = None,
    rule_id: Optional[int] = None,
    force: bool = False,
    state_id: Optional[int] = None,
) -> dict[str, Any]:
    """Evaluate due scheduled email rules and deliver idempotently."""
    now_dt = now or datetime.now(timezone.utc)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=timezone.utc)
    else:
        now_dt = now_dt.astimezone(timezone.utc)

    rules = store.list_email_rules(state_id=state_id)
    if rule_id is not None:
        rules = [r for r in rules if r.get("id") == rule_id]

    states_by_id = {s["id"]: s.get("name", "") for s in store.list_states()}
    processed_rules = 0
    sent_count = 0
    delivered_count = 0
    skipped_count = 0
    deliveries: list[dict[str, Any]] = []

    for rule in rules:
        if not force and (not rule.get("enabled", True) or rule.get("triggerType") == "ON_SIGNUP"):
            continue
        processed_rules += 1
        trigger = rule.get("triggerType")

        if trigger == "SPECIFIC_DATE":
            fire_at = compute_rule_fire_time(rule, None)
            if not force and (fire_at is None or now_dt < fire_at):
                continue
            if rule.get("scope") == "CONFERENCE" or (rule.get("recipientScope") or "CONFERENCE_SIGNUPS") == "CONFERENCE_SIGNUPS":
                targets: list[Optional[dict[str, Any]]] = list(_matching_conferences_for_rule(store, rule))
            else:
                targets = [None]
        elif trigger == "RELATIVE_TO_CONFERENCE":
            targets = []
            for ev in _matching_conferences_for_rule(store, rule):
                fire_at = compute_rule_fire_time(rule, ev)
                if force or (fire_at is not None and now_dt >= fire_at):
                    targets.append(ev)
        else:
            # Forced ON_SIGNUP manual send
            targets = list(_matching_conferences_for_rule(store, rule)) if force else []

        rule_attachments = load_rule_attachments(store, rule)
        for ev in targets:
            ev_key = str(ev["id"]) if ev else "none"
            state_name = states_by_id.get(ev.get("stateId") if ev else rule.get("stateId"), "")
            recipients = resolve_rule_recipients(store, rule, ev)
            for rec in recipients:
                if force:
                    dedupe_key = f"manual:{rule['id']}:conference:{ev_key}:to:{rec['email'].lower()}:{utc_now_iso()}"
                else:
                    dedupe_key = f"rule:{rule['id']}:conference:{ev_key}:to:{rec['email'].lower()}"
                if not force and store.has_email_delivery(dedupe_key):
                    skipped_count += 1
                    continue
                subject, body = render_email_rule(
                    rule.get("subject", ""),
                    rule.get("body", ""),
                    {
                        "recipientName": rec["name"],
                        "recipientEmail": rec["email"],
                        "recipientRole": rec["role"],
                        "conference": ev or {},
                        "stateName": state_name,
                        "slots": rec.get("slots", []),
                    },
                    store=store,
                )
                entry = _send_and_record(store, rule, rec, ev, subject, body, dedupe_key, attachments=rule_attachments)
                deliveries.append(entry)
                sent_count += 1
                if entry.get("delivered"):
                    delivered_count += 1

    return {
        "processedRules": processed_rules,
        "sentCount": sent_count,
        "deliveredCount": delivered_count,
        "skippedCount": skipped_count,
        "deliveries": deliveries,
    }


def dispatch_signup_email_rules(
    store: JsonStore,
    signup_user: dict[str, Any],
    signup_role: str,
    slots: list[dict[str, Any]],
    conference: Optional[dict[str, Any]] = None,
    event: Optional[dict[str, Any]] = None,
) -> list[dict[str, Any]]:
    """Fire matching enabled ON_SIGNUP rules for a judge or student signup."""
    norm_role = "STUDENT" if signup_role == "COMPETITOR" else signup_role
    ev_id = conference.get("id") if conference else (event.get("conferenceId") if event else None)
    st_id = conference.get("stateId") if conference else (event.get("stateId") if event else None)
    state_obj = store.get_state(st_id) if st_id is not None else None
    state_name = state_obj.get("name", "") if state_obj else ""

    recorded: list[dict[str, Any]] = []
    for rule in store.list_email_rules():
        if str(rule.get("systemKey") or "").startswith("judge_signup_"):
            continue
        if not rule.get("enabled", True) or rule.get("triggerType") != "ON_SIGNUP":
            continue
        scope = rule.get("scope") or "CONFERENCE"
        if scope == "STATE" and rule.get("stateId") != st_id:
            continue
        if scope == "CONFERENCE" and rule.get("conferenceId") != ev_id:
            continue

        target_roles = set(rule.get("recipientRoles") or [])
        base_ctx = {
            "conference": conference or {},
            "event": event or {},
            "slots": slots,
            "stateName": state_name,
            "signupUserName": signup_user.get("name", ""),
            "signupUserEmail": signup_user.get("email", ""),
            "signupRole": norm_role,
        }
        rule_attachments = load_rule_attachments(store, rule)

        sent_emails: set[str] = set()
        if norm_role in target_roles and signup_user.get("email"):
            rec = {
                "email": signup_user["email"],
                "name": signup_user.get("name") or signup_user["email"],
                "role": norm_role,
                "userId": signup_user.get("id"),
                "slots": slots,
            }
            sent_emails.add(rec["email"].lower())
            subject, body = render_email_rule(
                rule.get("subject", ""),
                rule.get("body", ""),
                {**base_ctx, "recipientName": rec["name"], "recipientEmail": rec["email"], "recipientRole": norm_role},
                store=store,
            )
            dedupe_key = f"signup:{rule['id']}:conference:{ev_id}:to:{rec['email'].lower()}:{utc_now_iso()}"
            recorded.append(_send_and_record(store, rule, rec, conference, subject, body, dedupe_key, attachments=rule_attachments))

        if "ADMIN" in target_roles:
            admins = [
                u for u in store.list_users(state_id=st_id, include_super_admins=True)
                if u.get("role") == "ADMIN" and u.get("email")
            ]
            for adm in admins:
                adm_key = adm["email"].lower()
                if adm_key in sent_emails:
                    continue
                sent_emails.add(adm_key)
                rec = {
                    "email": adm["email"],
                    "name": adm.get("name") or adm["email"],
                    "role": "ADMIN",
                    "userId": adm.get("id"),
                    "slots": slots,
                }
                subject, body = render_email_rule(
                    rule.get("subject", ""),
                    rule.get("body", ""),
                    {**base_ctx, "recipientName": rec["name"], "recipientEmail": rec["email"], "recipientRole": "ADMIN"},
                    store=store,
                )
                dedupe_key = f"signup:{rule['id']}:conference:{ev_id}:admin:{adm_key}:{utc_now_iso()}"
                recorded.append(_send_and_record(store, rule, rec, conference, subject, body, dedupe_key, attachments=rule_attachments))

    return recorded


def dispatch_judge_signup_confirmation(
    store: JsonStore,
    signup_user: dict[str, Any],
    slots: list[dict[str, Any]],
    state_id: Optional[int] = None,
) -> dict[str, Any]:
    """Send the unified built-in Judge Signup Confirmation rule and record it in email deliveries."""
    global_rule = store.ensure_default_judge_signup_rule()
    rules = store.list_email_rules()
    active_rule = None
    if state_id is not None:
        state_key = f"judge_signup_state_{state_id}"
        active_rule = next((r for r in rules if r.get("systemKey") == state_key), None)
    if active_rule is None:
        active_rule = next((r for r in rules if r.get("systemKey") == "judge_signup_global"), global_rule)

    if not active_rule.get("enabled", True):
        return {
            "sent": False,
            "attempted": False,
            "skipped": True,
            "smtpConfigured": is_smtp_configured(store),
            "subject": "",
            "body": "",
            "ruleId": active_rule.get("id"),
        }

    first_conference_id = slots[0].get("conferenceId") if slots else None
    conference = store.get_conference(int(first_conference_id)) if first_conference_id is not None else None
    state_obj = store.get_state(state_id) if state_id is not None else None
    state_name = state_obj.get("name", "") if state_obj else ""

    email = str(signup_user.get("email") or "").strip()
    name = str(signup_user.get("name") or email or "Judge").strip()
    ctx = {
        "recipientName": name,
        "recipientEmail": email,
        "recipientRole": "JUDGE",
        "conference": conference or {},
        "stateName": state_name,
        "slots": slots,
        "signupUserName": name,
        "signupUserEmail": email,
        "signupRole": "JUDGE",
    }
    subject, body = render_email_rule(active_rule.get("subject", ""), active_rule.get("body", ""), ctx, store=store)
    rec = {
        "email": email,
        "name": name,
        "role": "JUDGE",
        "userId": signup_user.get("id"),
        "slots": slots,
    }
    dedupe_key = f"signup:{active_rule['id']}:judge:{email.lower()}:{utc_now_iso()}"
    entry = _send_and_record(
        store, active_rule, rec, conference, subject, body, dedupe_key,
        attachments=load_rule_attachments(store, active_rule),
    )
    if signup_user.get("id") is not None:
        db_u = store.get_user(int(signup_user["id"]))
        if db_u and not db_u.get("initialEmailConfirmation"):
            db_u["initialEmailConfirmation"] = True
            store.save_user(db_u)
    return {
        "sent": bool(entry.get("delivered")),
        "attempted": True,
        "skipped": False,
        "smtpConfigured": is_smtp_configured(store),
        "subject": subject,
        "body": body,
        "ruleId": active_rule.get("id"),
        "delivery": entry,
    }


async def email_scheduler_loop(store: JsonStore, interval_seconds: int = 60) -> None:
    """Background loop that periodically evaluates due scheduled email rules."""
    while True:
        try:
            process_due_email_rules(store)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Email scheduler tick failed: %s", exc)
        await asyncio.sleep(interval_seconds)
