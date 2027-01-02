from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from tsa.auth import assert_state_access, is_super_admin, require_role
from tsa.services.email_scheduler import (
    EMAIL_RULE_PLACEHOLDERS,
    load_rule_attachments,
    process_due_email_rules,
    render_email_rule,
)
from tsa.services.notifications import (
    DEFAULT_JUDGE_SIGNUP_BODY,
    DEFAULT_JUDGE_SIGNUP_SUBJECT,
    is_smtp_configured,
    send_mail,
)
from tsa.store import JsonStore

router = APIRouter(prefix="/api/admin/email-rules", tags=["email-rules"])


class EmailRuleCreateIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    enabled: bool = True
    scope: Literal["GLOBAL", "STATE", "CONFERENCE"] = "CONFERENCE"
    stateId: Optional[int] = None
    conferenceId: Optional[int] = None
    recipientRoles: List[Literal["JUDGE", "STUDENT", "ADMIN"]] = Field(..., min_length=1)
    recipientScope: Literal["CONFERENCE_SIGNUPS", "STATE_USERS"] = "CONFERENCE_SIGNUPS"
    triggerType: Literal["RELATIVE_TO_CONFERENCE", "SPECIFIC_DATE", "ON_SIGNUP", "ON_UNREGISTER", "ON_JUDGE_REMOVED", "ON_NEW_USER_PASSWORD"] = "RELATIVE_TO_CONFERENCE"
    offsetValue: Optional[int] = Field(default=None, ge=0, le=36500)
    offsetUnit: Optional[Literal["MINUTES", "HOURS", "DAYS"]] = None
    offsetDirection: Optional[Literal["BEFORE", "AFTER"]] = None
    referencePoint: Optional[Literal["CONFERENCE_START", "CONFERENCE_END"]] = None
    scheduledAt: Optional[str] = None
    subject: str = Field(..., min_length=1, max_length=300)
    body: str = Field(..., min_length=1, max_length=20000)
    cc: str = ""
    attachmentDocIds: Optional[List[int]] = None


class EmailRuleUpdateIn(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    enabled: Optional[bool] = None
    scope: Optional[Literal["GLOBAL", "STATE", "CONFERENCE"]] = None
    stateId: Optional[int] = None
    conferenceId: Optional[int] = None
    recipientRoles: Optional[List[Literal["JUDGE", "STUDENT", "ADMIN"]]] = Field(default=None, min_length=1)
    recipientScope: Optional[Literal["CONFERENCE_SIGNUPS", "STATE_USERS"]] = None
    triggerType: Optional[Literal["RELATIVE_TO_CONFERENCE", "SPECIFIC_DATE", "ON_SIGNUP", "ON_UNREGISTER", "ON_JUDGE_REMOVED", "ON_NEW_USER_PASSWORD"]] = None
    offsetValue: Optional[int] = Field(default=None, ge=0, le=36500)
    offsetUnit: Optional[Literal["MINUTES", "HOURS", "DAYS"]] = None
    offsetDirection: Optional[Literal["BEFORE", "AFTER"]] = None
    referencePoint: Optional[Literal["CONFERENCE_START", "CONFERENCE_END"]] = None
    scheduledAt: Optional[str] = None
    subject: Optional[str] = Field(default=None, min_length=1, max_length=300)
    body: Optional[str] = Field(default=None, min_length=1, max_length=20000)
    cc: Optional[str] = None
    attachmentDocIds: Optional[List[int]] = None


class EmailRulePreviewIn(BaseModel):
    subject: str = Field(..., min_length=1, max_length=300)
    body: str = Field(..., min_length=1, max_length=20000)
    conferenceId: Optional[int] = None
    stateId: Optional[int] = None
    recipientRole: Literal["JUDGE", "STUDENT", "ADMIN"] = "JUDGE"


class EmailRuleTestIn(BaseModel):
    toEmail: Optional[str] = None
    conferenceId: Optional[int] = None


class JudgeSignupCustomizeIn(BaseModel):
    stateId: Optional[int] = None


def _assert_rule_access(admin: Dict[str, Any], rule: Dict[str, Any]) -> None:
    if rule.get("scope") == "GLOBAL":
        if not is_super_admin(admin):
            raise HTTPException(403, "Only super admins can manage global email rules")
        return
    assert_state_access(admin, rule.get("stateId"))


def _validate_and_normalize_rule(store: JsonStore, admin: Dict[str, Any], raw: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(raw)
    data["name"] = str(data.get("name") or "").strip()
    data["subject"] = str(data.get("subject") or "").strip()
    data["body"] = str(data.get("body") or "")
    data["cc"] = str(data.get("cc") or "").strip()
    if not data["name"] or not data["subject"] or not data["body"].strip():
        raise HTTPException(400, "Name, subject, and body are required")

    roles: list[str] = []
    for role in data.get("recipientRoles") or []:
        if role not in roles:
            roles.append(role)
    if not roles:
        raise HTTPException(400, "At least one recipient role must be selected")
    data["recipientRoles"] = roles

    doc_ids: list[int] = []
    for raw_id in data.get("attachmentDocIds") or []:
        try:
            doc_id = int(raw_id)
        except (TypeError, ValueError):
            raise HTTPException(400, "attachmentDocIds must be a list of document IDs") from None
        if doc_id in doc_ids:
            continue
        doc = store.get_document(doc_id)
        if not doc:
            raise HTTPException(404, f"Document {doc_id} not found")
        if doc.get("kind") != "FILE":
            raise HTTPException(400, "Only uploaded file documents can be attached to email rules")
        assert_state_access(admin, doc.get("stateId"))
        doc_ids.append(doc_id)
    data["attachmentDocIds"] = doc_ids

    scope = data.get("scope") or "CONFERENCE"
    if scope == "GLOBAL":
        if not is_super_admin(admin):
            raise HTTPException(403, "Only super admins can manage global email rules")
        data["stateId"] = None
        data["conferenceId"] = None
    elif scope == "STATE":
        target_state_id = data.get("stateId")
        if target_state_id is None and not is_super_admin(admin):
            target_state_id = admin.get("stateId")
        if target_state_id is None:
            raise HTTPException(400, "stateId is required for STATE scope")
        assert_state_access(admin, int(target_state_id))
        if not store.get_state(int(target_state_id)):
            raise HTTPException(404, "State not found")
        data["stateId"] = int(target_state_id)
        data["conferenceId"] = None
    elif scope == "CONFERENCE":
        conference_id = data.get("conferenceId")
        if conference_id is None:
            raise HTTPException(400, "conferenceId is required for CONFERENCE scope")
        ev = store.get_conference(int(conference_id))
        if not ev:
            raise HTTPException(404, "Conference not found")
        assert_state_access(admin, ev["stateId"])
        data["conferenceId"] = ev["id"]
        data["stateId"] = ev["stateId"]
    else:
        raise HTTPException(400, "Invalid rule scope")

    trigger = data.get("triggerType") or "RELATIVE_TO_CONFERENCE"
    if trigger == "RELATIVE_TO_CONFERENCE":
        offset_val = data.get("offsetValue")
        if offset_val is None or int(offset_val) < 0:
            raise HTTPException(400, "offsetValue (>= 0) is required for relative conference schedules")
        data["offsetValue"] = int(offset_val)
        data["offsetUnit"] = data.get("offsetUnit") or "DAYS"
        data["offsetDirection"] = data.get("offsetDirection") or "BEFORE"
        data["referencePoint"] = data.get("referencePoint") or "CONFERENCE_START"
        data["scheduledAt"] = None
    elif trigger == "SPECIFIC_DATE":
        raw_dt = str(data.get("scheduledAt") or "").strip()
        if not raw_dt:
            raise HTTPException(400, "scheduledAt is required for specific-date schedules")
        try:
            parsed = datetime.fromisoformat(raw_dt.replace("Z", "+00:00"))
        except ValueError as exc:
            raise HTTPException(400, "scheduledAt must be a valid ISO-8601 datetime") from exc
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        data["scheduledAt"] = parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        data["offsetValue"] = None
        data["offsetUnit"] = None
        data["offsetDirection"] = None
        data["referencePoint"] = None
    elif trigger in ("ON_SIGNUP", "ON_UNREGISTER", "ON_JUDGE_REMOVED", "ON_NEW_USER_PASSWORD"):
        data["offsetValue"] = None
        data["offsetUnit"] = None
        data["offsetDirection"] = None
        data["referencePoint"] = None
        data["scheduledAt"] = None
    else:
        raise HTTPException(400, "Invalid triggerType")

    data["enabled"] = bool(data.get("enabled", True))
    data["recipientScope"] = data.get("recipientScope") or "CONFERENCE_SIGNUPS"
    data["updatedBy"] = admin.get("email", "admin")
    return data


def _enrich_rule(
    rule: Dict[str, Any],
    conferences_by_id: Dict[int, Dict[str, Any]],
    states_by_id: Dict[int, str],
    *,
    inherited: bool = False,
    read_only: bool = False,
) -> Dict[str, Any]:
    ev = conferences_by_id.get(rule.get("conferenceId")) if rule.get("conferenceId") is not None else None
    st_name = states_by_id.get(rule.get("stateId"), "") if rule.get("stateId") is not None else ""
    return {
        **rule,
        "conferenceName": ev.get("name", "") if ev else "",
        "stateName": st_name,
        "inherited": inherited,
        "readOnly": read_only,
    }


def _sample_context(
    store: JsonStore,
    admin: Dict[str, Any],
    conference_id: Optional[int],
    state_id: Optional[int],
    recipient_role: str = "JUDGE",
) -> Dict[str, Any]:
    ev: Dict[str, Any] = {}
    if conference_id is not None:
        found = store.get_conference(conference_id)
        if not found:
            raise HTTPException(404, "Conference not found")
        assert_state_access(admin, found["stateId"])
        ev = found
    elif state_id is not None:
        assert_state_access(admin, state_id)
        ev_list = store.list_conferences(state_id=state_id)
        if ev_list:
            ev = ev_list[0]
    if not ev:
        ev = {
            "name": "Kansas State Conference",
            "level": "STATE",
            "description": "Annual statewide TSA competition and leadership conference",
            "details": "Check-in opens at 8:00 AM in the Main Lobby. Parking is available in Lot B.",
            "location": "Wichita Convention Center",
            "startsAt": "2027-04-15T09:00:00Z",
            "endsAt": "2027-04-16T17:00:00Z",
            "stateId": state_id,
        }
    resolved_state_id = ev.get("stateId") if ev.get("stateId") is not None else state_id
    state_obj = store.get_state(resolved_state_id) if resolved_state_id is not None else None
    state_name = state_obj.get("name", "") if state_obj else "Kansas"
    return {
        "recipientName": admin.get("name") or "Alex Rivera",
        "recipientEmail": admin.get("email") or "recipient@example.org",
        "recipientRole": recipient_role,
        "conference": ev,
        "event": {
            "name": "Software Development",
            "description": "Team software design and presentation",
            "details": "Bring a charged laptop and 3 printed copies of your documentation.",
            "location": "Room 204",
        },
        "stateName": state_name,
        "slots": [
            {
                "conferenceName": ev.get("name", "TSA Conference"),
                "eventName": "Software Development",
                "startsAt": ev.get("startsAt", "2027-04-15T09:00:00Z"),
                "endsAt": ev.get("endsAt", "2027-04-15T11:00:00Z"),
                "room": "Room 204",
                "location": ev.get("location", "Main Hall"),
                "stateName": state_name,
            }
        ],
        "signupUserName": "Taylor Jordan",
        "signupUserEmail": "taylor.jordan@example.org",
        "signupRole": recipient_role if recipient_role in ("JUDGE", "STUDENT") else "JUDGE",
    }


@router.get("", response_model=Dict[str, Any])
async def list_email_rules(
    request: Request,
    stateId: Optional[int] = Query(None),
    conferenceId: Optional[int] = Query(None),
    triggerType: Optional[str] = Query(None),
    admin: Dict[str, Any] = Depends(require_role("ADMIN")),
):
    store: JsonStore = request.app.state.store
    if not is_super_admin(admin):
        if stateId is not None and stateId != admin.get("stateId"):
            raise HTTPException(403, "Access denied: resource belongs to another state")
        effective_state_id = admin.get("stateId")
    else:
        effective_state_id = stateId

    rules = store.list_email_rules(state_id=effective_state_id, conference_id=conferenceId)
    if triggerType:
        rules = [r for r in rules if r.get("triggerType") == triggerType]

    conferences_by_id = {e["id"]: e for e in store.list_conferences()}
    states_by_id = {s["id"]: s.get("name", "") for s in store.list_states()}
    enriched = [_enrich_rule(r, conferences_by_id, states_by_id) for r in rules]

    if not is_super_admin(admin) and conferenceId is None and (not triggerType or triggerType == "ON_SIGNUP"):
        admin_state_id = admin.get("stateId")
        state_sys_key = f"judge_signup_state_{admin_state_id}"
        if not any(r.get("systemKey") == state_sys_key for r in enriched):
            global_rule = store.ensure_default_judge_signup_rule()
            enriched.insert(0, _enrich_rule(global_rule, conferences_by_id, states_by_id, inherited=True, read_only=True))

    return {
        "rules": enriched,
        "placeholders": EMAIL_RULE_PLACEHOLDERS,
        "smtpConfigured": is_smtp_configured(store),
        "defaults": {
            "judgeSignupSubject": DEFAULT_JUDGE_SIGNUP_SUBJECT,
            "judgeSignupBody": DEFAULT_JUDGE_SIGNUP_BODY,
        },
    }


@router.post("", status_code=201, response_model=Dict[str, Any])
async def create_email_rule(
    request: Request,
    body: EmailRuleCreateIn,
    admin: Dict[str, Any] = Depends(require_role("ADMIN")),
):
    store: JsonStore = request.app.state.store
    normalized = _validate_and_normalize_rule(store, admin, body.model_dump())
    saved = store.save_email_rule(normalized)
    conferences_by_id = {e["id"]: e for e in store.list_conferences()}
    states_by_id = {s["id"]: s.get("name", "") for s in store.list_states()}
    return _enrich_rule(saved, conferences_by_id, states_by_id)


@router.patch("/{rule_id}", response_model=Dict[str, Any])
async def update_email_rule(
    request: Request,
    rule_id: int,
    body: EmailRuleUpdateIn,
    admin: Dict[str, Any] = Depends(require_role("ADMIN")),
):
    store: JsonStore = request.app.state.store
    existing = store.get_email_rule(rule_id)
    if not existing:
        raise HTTPException(404, "Email rule not found")
    _assert_rule_access(admin, existing)

    update_payload = body.model_dump(exclude_unset=True)
    attachments_untouched = "attachmentDocIds" not in update_payload
    merged = {**existing, **update_payload, "id": rule_id}
    if attachments_untouched:
        # Preserve existing attachments verbatim; only validate IDs the caller actually set.
        merged.pop("attachmentDocIds", None)
    sys_key = str(existing.get("systemKey") or "")
    if sys_key:
        merged["systemKey"] = sys_key
    if sys_key.startswith("judge_signup_"):
        merged["scope"] = existing["scope"]
        merged["stateId"] = existing.get("stateId")
        merged["conferenceId"] = None
        merged["recipientRoles"] = ["JUDGE"]
        merged["recipientScope"] = "CONFERENCE_SIGNUPS"
        merged["triggerType"] = "ON_SIGNUP"
    normalized = _validate_and_normalize_rule(store, admin, merged)
    if attachments_untouched:
        normalized["attachmentDocIds"] = existing.get("attachmentDocIds") or []
    if sys_key:
        normalized["systemKey"] = sys_key
    saved = store.save_email_rule(normalized)
    conferences_by_id = {e["id"]: e for e in store.list_conferences()}
    states_by_id = {s["id"]: s.get("name", "") for s in store.list_states()}
    return _enrich_rule(saved, conferences_by_id, states_by_id)


@router.post("/judge-signup/customize", response_model=Dict[str, Any])
async def customize_judge_signup_rule(
    request: Request,
    body: JudgeSignupCustomizeIn,
    admin: Dict[str, Any] = Depends(require_role("ADMIN")),
):
    store: JsonStore = request.app.state.store
    target_state_id = body.stateId if is_super_admin(admin) else admin.get("stateId")
    if body.stateId is not None:
        assert_state_access(admin, body.stateId)
        target_state_id = body.stateId
    if target_state_id is None:
        raise HTTPException(400, "stateId is required to customize Judge Signup Confirmation")
    if not store.get_state(int(target_state_id)):
        raise HTTPException(404, "State not found")

    global_rule = store.ensure_default_judge_signup_rule()
    sys_key = f"judge_signup_state_{int(target_state_id)}"
    existing = next((r for r in store.list_email_rules(state_id=int(target_state_id)) if r.get("systemKey") == sys_key), None)
    if existing is None:
        existing = store.save_email_rule({
            "systemKey": sys_key,
            "name": "Judge Signup Confirmation (State Override)",
            "enabled": True,
            "scope": "STATE",
            "stateId": int(target_state_id),
            "conferenceId": None,
            "recipientRoles": ["JUDGE"],
            "recipientScope": "CONFERENCE_SIGNUPS",
            "triggerType": "ON_SIGNUP",
            "offsetValue": None,
            "offsetUnit": None,
            "offsetDirection": None,
            "referencePoint": None,
            "scheduledAt": None,
            "subject": global_rule.get("subject", DEFAULT_JUDGE_SIGNUP_SUBJECT),
            "body": global_rule.get("body", DEFAULT_JUDGE_SIGNUP_BODY),
            "updatedBy": admin.get("email", "admin"),
        })
    conferences_by_id = {e["id"]: e for e in store.list_conferences()}
    states_by_id = {s["id"]: s.get("name", "") for s in store.list_states()}
    return _enrich_rule(existing, conferences_by_id, states_by_id)


@router.delete("/{rule_id}", status_code=204)
async def delete_email_rule(
    request: Request,
    rule_id: int,
    admin: Dict[str, Any] = Depends(require_role("ADMIN")),
):
    store: JsonStore = request.app.state.store
    existing = store.get_email_rule(rule_id)
    if not existing:
        raise HTTPException(404, "Email rule not found")
    _assert_rule_access(admin, existing)
    if existing.get("systemKey") == "judge_signup_global":
        raise HTTPException(400, "The built-in Global Judge Signup Confirmation rule cannot be deleted; pause it instead.")
    store.delete_email_rule(rule_id)
    return None


@router.post("/preview", response_model=Dict[str, Any])
async def preview_email_rule(
    request: Request,
    body: EmailRulePreviewIn,
    admin: Dict[str, Any] = Depends(require_role("ADMIN")),
):
    store: JsonStore = request.app.state.store
    target_state_id = body.stateId if is_super_admin(admin) else admin.get("stateId")
    ctx = _sample_context(store, admin, body.conferenceId, target_state_id, body.recipientRole)
    subject, rendered_body = render_email_rule(body.subject, body.body, ctx, store=store)
    return {"subject": subject, "body": rendered_body}


@router.post("/{rule_id}/test", response_model=Dict[str, Any])
async def send_test_email_rule(
    request: Request,
    rule_id: int,
    body: EmailRuleTestIn,
    admin: Dict[str, Any] = Depends(require_role("ADMIN")),
):
    store: JsonStore = request.app.state.store
    rule = store.get_email_rule(rule_id)
    if not rule:
        raise HTTPException(404, "Email rule not found")
    if rule.get("systemKey") != "judge_signup_global":
        _assert_rule_access(admin, rule)

    to_email = (body.toEmail or admin.get("email") or "").strip()
    if not to_email or "@" not in to_email:
        raise HTTPException(400, "A valid recipient email address is required")

    ev_id = body.conferenceId if body.conferenceId is not None else rule.get("conferenceId")
    roles = rule.get("recipientRoles") or ["JUDGE"]
    ctx = _sample_context(store, admin, ev_id, rule.get("stateId"), roles[0])
    ctx["recipientEmail"] = to_email
    subject, rendered_body = render_email_rule(rule.get("subject", ""), rule.get("body", ""), ctx, store=store)
    attachments = load_rule_attachments(store, rule)
    if attachments:
        delivered = send_mail(to_email, subject, rendered_body, store=store, attachments=attachments)
    else:
        delivered = send_mail(to_email, subject, rendered_body, store=store)
    return {
        "ok": True,
        "to": to_email,
        "delivered": delivered,
        "attachmentCount": len(attachments),
        "smtpConfigured": is_smtp_configured(store),
        "subject": subject,
        "body": rendered_body,
    }


@router.post("/{rule_id}/send-now", response_model=Dict[str, Any])
async def send_email_rule_now(
    request: Request,
    rule_id: int,
    admin: Dict[str, Any] = Depends(require_role("ADMIN")),
):
    store: JsonStore = request.app.state.store
    rule = store.get_email_rule(rule_id)
    if not rule:
        raise HTTPException(404, "Email rule not found")
    _assert_rule_access(admin, rule)
    return process_due_email_rules(store, rule_id=rule_id, force=True)


@router.post("/run-due", response_model=Dict[str, Any])
async def run_due_email_rules(
    request: Request,
    admin: Dict[str, Any] = Depends(require_role("ADMIN")),
):
    store: JsonStore = request.app.state.store
    target_state_id = None if is_super_admin(admin) else admin.get("stateId")
    return process_due_email_rules(store, state_id=target_state_id)


@router.get("/available-documents", response_model=Dict[str, Any])
async def list_attachable_documents(
    request: Request,
    admin: Dict[str, Any] = Depends(require_role("ADMIN")),
):
    """List uploaded FILE documents (conference + event repositories) the admin may attach to email rules."""
    store: JsonStore = request.app.state.store
    docs: List[Dict[str, Any]] = []
    for ev in store.list_conferences():
        try:
            assert_state_access(admin, ev["stateId"])
        except HTTPException:
            continue
        ev_id = int(ev["id"])
        events = store.list_events(state_id=ev.get("stateId"), conference_id=ev_id)
        sess_names = {int(s["id"]): s.get("name", "") for s in events}
        candidates: list[tuple[Dict[str, Any], str]] = [
            (d, "") for d in store.list_conference_documents(ev_id)
        ]
        for sess in events:
            for d in store.list_event_documents(int(sess["id"])):
                candidates.append((d, sess_names.get(int(sess["id"]), "")))
        for d, sess_name in candidates:
            if d.get("kind") != "FILE":
                continue
            docs.append({
                "id": d["id"],
                "title": d.get("title", ""),
                "fileName": d.get("fileName"),
                "contentType": d.get("contentType"),
                "scope": d.get("scope"),
                "conferenceId": d.get("conferenceId"),
                "eventId": d.get("eventId"),
                "conferenceName": ev.get("name", ""),
                "eventName": sess_name,
            })
    docs.sort(key=lambda d: (str(d.get("conferenceName") or ""), str(d.get("title") or "")))
    return {"documents": docs}


@router.get("/deliveries", response_model=Dict[str, Any])
async def list_email_deliveries(
    request: Request,
    ruleId: Optional[int] = Query(None),
    limit: int = Query(100, ge=1, le=500),
    admin: Dict[str, Any] = Depends(require_role("ADMIN")),
):
    store: JsonStore = request.app.state.store
    if ruleId is not None:
        rule = store.get_email_rule(ruleId)
        if not rule:
            raise HTTPException(404, "Email rule not found")
        _assert_rule_access(admin, rule)
    target_state_id = None if is_super_admin(admin) else admin.get("stateId")
    deliveries = store.list_email_deliveries(rule_id=ruleId, state_id=target_state_id, limit=limit)
    return {"deliveries": deliveries}
