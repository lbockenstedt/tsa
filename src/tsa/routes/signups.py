from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Literal, Optional, List
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator, model_validator
from tsa.store import JsonStore, utc_now_iso
from tsa.auth import require_auth, require_role, is_super_admin, assert_state_access, set_event_cookie
from tsa.services.notifications import (
    send_signup_confirmation,
    send_judge_approval_request,
    send_judge_authorization_decision,
)
from tsa.services.email_scheduler import (
    dispatch_judge_signup_confirmation,
    dispatch_signup_email_rules,
)
from tsa.routes.events import active_judge_holds
from tsa.utils.csv_export import to_csv

router = APIRouter(prefix="/api/events", tags=["signups"])

PHONE_RE = re.compile(r"^\d{3}-\d{3}-\d{4}$")


class SignupIn(BaseModel):
    role: Literal["JUDGE", "COMPETITOR"] = "COMPETITOR"
    timeSlotId: Optional[int] = None
    isTeam: bool = False
    teamName: Optional[str] = None
    teamMembers: Optional[List[str]] = None
    chapter: Optional[str] = None
    holdToken: Optional[str] = None
    phone: Optional[str] = None
    orgToken: Optional[str] = None

    @field_validator("phone")
    @classmethod
    def phone_must_match_pattern(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip()
        if not PHONE_RE.match(cleaned):
            raise ValueError("Phone number must be formatted as 555-444-1234")
        return cleaned

    @model_validator(mode="after")
    def validate_team_fields(self) -> "SignupIn":
        if self.isTeam:
            if not (self.teamName and self.teamName.strip()):
                raise ValueError("Team name must be provided for team signups")
        return self


class BatchJudgeSignupItem(BaseModel):
    eventId: int
    timeSlotId: Optional[int] = None
    holdToken: Optional[str] = None


class BatchJudgeSignupIn(BaseModel):
    items: List[BatchJudgeSignupItem] = Field(..., min_length=1, max_length=50)
    phone: Optional[str] = None
    orgToken: Optional[str] = None
    chapter: Optional[str] = None

    @field_validator("phone")
    @classmethod
    def phone_must_match_pattern(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip()
        if not PHONE_RE.match(cleaned):
            raise ValueError("Phone number must be formatted as 555-444-1234")
        return cleaned


def _resolve_org_access_and_link(
    store: JsonStore,
    db_user: dict,
    event: dict,
    org_token: Optional[str],
) -> tuple[Optional[dict], Optional[dict], bool]:
    """Validate optional orgToken link and organization conference/event restrictions."""
    cookie_needs_refresh = False
    link_org = None
    if org_token and org_token.strip():
        link_org = store.find_organization_by_token(org_token.strip())
        if not link_org:
            raise HTTPException(status_code=400, detail="Invalid organization link")
        if db_user["role"] != "ADMIN" and db_user.get("organizationId") is None:
            db_user["organizationId"] = link_org["id"]
            db_user["organizationName"] = link_org["name"]
            db_user["chapter"] = db_user.get("chapter") or link_org["name"]
            cookie_needs_refresh = True
            store.save_user(db_user)
    user_org = None
    if db_user["role"] != "ADMIN" and db_user.get("organizationId") is not None:
        user_org = store.get_organization(db_user["organizationId"])
        allowed_ids = set(user_org.get("allowedEventIds", [])) if user_org else set()
        allowed_sess_ids = set(user_org["allowedSessionIds"]) if (user_org and user_org.get("allowedSessionIds") is not None) else None
        if event["conferenceId"] not in allowed_ids or (allowed_sess_ids is not None and event["id"] not in allowed_sess_ids):
            raise HTTPException(status_code=403, detail="Access denied: conference is not in your organization's allowed list")
    return user_org, link_org, cookie_needs_refresh


def _create_judge_signup_in_tx(
    store: JsonStore,
    user: dict,
    event_id: int,
    time_slot_id: Optional[int],
    hold_token: Optional[str],
    phone: Optional[str],
    org_token: Optional[str],
    chapter: Optional[str],
) -> tuple[dict, dict, bool, dict]:
    """Create and auto-approve a single judge slot signup inside an open store transaction."""
    event = store.get_event(event_id)
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    db_user = store.get_user(user["sub"])
    if not db_user:
        raise HTTPException(status_code=401, detail="Authentication required")
    assert_state_access(db_user, event["stateId"])

    conference = store.get_conference(event["conferenceId"])
    if (((conference or {}).get("category") or "PUBLIC") != "PUBLIC" or (event.get("category") or "PUBLIC") != "PUBLIC") and user.get("role") != "ADMIN":
        raise HTTPException(status_code=403, detail="This conference is restricted to administrators")

    user_org, link_org, cookie_needs_refresh = _resolve_org_access_and_link(store, db_user, event, org_token)

    if event["status"] != "OPEN":
        raise HTTPException(status_code=409, detail="Event is not open")
    if datetime.now(timezone.utc) > datetime.fromisoformat(event["signupClosesAt"].replace("Z", "+00:00")):
        raise HTTPException(status_code=409, detail="Signup period has closed")

    resolved_slot_id = time_slot_id
    if resolved_slot_id is None:
        time_slots = event.get("timeSlots", [])
        if len(time_slots) == 1:
            resolved_slot_id = time_slots[0]["id"]
        else:
            raise HTTPException(status_code=400, detail="Please select a time slot to judge")

    if any(
        s["userId"] == user["sub"] and s["role"] == "JUDGE"
        for s in event.get("signups", [])
    ):
        raise HTTPException(status_code=409, detail="You are already signed up to judge this event")

    slot = next((ts for ts in event.get("timeSlots", []) if ts["id"] == resolved_slot_id), None)
    if not slot:
        raise HTTPException(status_code=400, detail="Invalid time slot")

    # Prevent time-overlapping judge signups unless both slots are VIRTUAL
    def _is_virtual_slot(ev_obj: dict, sl_obj: dict) -> bool:
        return (
            str(sl_obj.get("part") or "").upper() == "VIRTUAL"
            or str(ev_obj.get("eventType") or "").upper() == "VIRTUAL"
            or str(sl_obj.get("room") or "").strip().lower().startswith("virtual")
        )

    new_is_virtual = _is_virtual_slot(event, slot)
    new_start = datetime.fromisoformat(slot["startsAt"].replace("Z", "+00:00"))
    new_end = datetime.fromisoformat(slot["endsAt"].replace("Z", "+00:00"))
    for other_sess in store.list_events():
        other_slots = {ts["id"]: ts for ts in other_sess.get("timeSlots", [])}
        for s in other_sess.get("signups", []):
            if s.get("userId") != user["sub"] or s.get("role") != "JUDGE":
                continue
            if str(s.get("status", "")).upper() in ("CANCELLED", "WITHDRAWN"):
                continue
            other_slot = other_slots.get(s.get("timeSlotId"))
            if not other_slot:
                continue
            if new_is_virtual and _is_virtual_slot(other_sess, other_slot):
                continue
            ex_start = datetime.fromisoformat(other_slot["startsAt"].replace("Z", "+00:00"))
            ex_end = datetime.fromisoformat(other_slot["endsAt"].replace("Z", "+00:00"))
            if new_start < ex_end and ex_start < new_end:
                raise HTTPException(
                    status_code=409,
                    detail=f"Time conflict with existing judge signup ({other_sess.get('name', 'another event')})",
                )

    judge_cap = int(slot.get("judgeCapacity", 2))
    judge_taken = sum(
        1 for s in event.get("signups", [])
        if s["role"] == "JUDGE" and s.get("timeSlotId") == resolved_slot_id
    )
    holds = active_judge_holds(event)
    other_holds = sum(
        1 for h in holds
        if h.get("timeSlotId") == resolved_slot_id and (not hold_token or h.get("holdToken") != hold_token)
    )
    if judge_taken + other_holds >= judge_cap:
        detail = (
            "This last judge slot is currently held by another volunteer"
            if judge_taken < judge_cap and other_holds > 0
            else "No judge slots remaining for that time window"
        )
        raise HTTPException(status_code=409, detail=detail)

    user_changed = False
    if db_user["role"] != "ADMIN":
        if db_user.get("role") != "JUDGE":
            db_user["role"] = "JUDGE"
            cookie_needs_refresh = True
            user_changed = True
        if db_user.get("judgeRequested"):
            db_user["judgeRequested"] = False
            user_changed = True
        if db_user.get("stateId") is None:
            db_user["stateId"] = event["stateId"]
            cookie_needs_refresh = True
            user_changed = True
        if phone and db_user.get("phone") != phone:
            db_user["phone"] = phone
            user_changed = True
        if user_changed:
            store.save_user(db_user)

    effective_chapter = chapter or (user_org["name"] if user_org else (link_org["name"] if link_org else db_user.get("chapter")))
    signup_id = store.next_id("signup")
    signup = {
        "id": signup_id,
        "eventId": event_id,
        "userId": user["sub"],
        "role": "JUDGE",
        "approved": True,
        "timeSlotId": resolved_slot_id,
        "isTeam": False,
        "teamName": None,
        "teamMembers": None,
        "chapter": effective_chapter,
        "organizationId": user_org["id"] if user_org else (link_org["id"] if link_org else None),
        "phone": phone or db_user.get("phone"),
        "createdAt": utc_now_iso(),
    }
    event["signups"] = event.get("signups", []) + [signup]
    event["judgeSlotHolds"] = [
        h for h in holds
        if not (h.get("timeSlotId") == resolved_slot_id and hold_token and h.get("holdToken") == hold_token)
    ]
    store.save_event(event)

    state_obj = store.get_state(event["stateId"]) if event.get("stateId") is not None else None
    slot_info = {
        "stateId": event.get("stateId"),
        "stateName": state_obj.get("name", "") if state_obj else "",
        "conferenceId": event.get("conferenceId"),
        "conferenceName": (conference or {}).get("name", ""),
        "eventId": event["id"],
        "eventName": event.get("name", ""),
        "startsAt": slot.get("startsAt", ""),
        "endsAt": slot.get("endsAt", ""),
        "room": slot.get("room", ""),
        "location": event.get("location") or (conference or {}).get("location", ""),
    }
    return signup, slot_info, cookie_needs_refresh, db_user


@router.get("/me/signups")
async def get_my_signups(request: Request, user: dict = Depends(require_auth)):
    store: JsonStore = request.app.state.store
    events = store.list_events(state_id=None if is_super_admin(user) else user.get("stateId"))
    conferences_by_id = {e["id"]: e for e in store.list_conferences()}
    states_by_id = {s["id"]: s for s in store.list_states()}
    signups = []
    for event in events:
        for signup in event.get("signups", []):
            if signup["userId"] == user["sub"]:
                signups.append({
                    **signup,
                    "event": {
                        "id": event["id"],
                        "name": event["name"],
                        "eventType": event.get("eventType"),
                        "status": event.get("status")
                    },
                    "conferenceName": conferences_by_id.get(event["conferenceId"], {}).get("name", ""),
                    "stateName": states_by_id.get(event["stateId"], {}).get("name", ""),
                    "timeSlot": next((ts for ts in event.get("timeSlots", []) if ts["id"] == signup.get("timeSlotId")), None)
                })
    signups.sort(key=lambda s: s["createdAt"], reverse=True)
    return signups


@router.post("/judge-signups/batch", status_code=201)
async def batch_create_judge_signups(
    request: Request,
    response: Response,
    body: BatchJudgeSignupIn,
    user: dict = Depends(require_auth),
):
    """Sign up for multiple judge slots at once and send one combined confirmation email."""
    store: JsonStore = request.app.state.store
    signups: list[dict] = []
    failed: list[dict] = []
    succeeded_slots: list[dict] = []
    cookie_needs_refresh = False
    latest_user: dict | None = None

    with store.transaction():
        for item in body.items:
            try:
                signup, slot_info, item_refresh, db_user = _create_judge_signup_in_tx(
                    store=store,
                    user=user,
                    event_id=item.eventId,
                    time_slot_id=item.timeSlotId,
                    hold_token=item.holdToken,
                    phone=body.phone,
                    org_token=body.orgToken,
                    chapter=body.chapter,
                )
                signups.append(signup)
                succeeded_slots.append(slot_info)
                latest_user = db_user
                if item_refresh:
                    cookie_needs_refresh = True
            except HTTPException as exc:
                failed.append({
                    "eventId": item.eventId,
                    "timeSlotId": item.timeSlotId,
                    "detail": str(exc.detail),
                    "statusCode": exc.status_code,
                })

        if cookie_needs_refresh and latest_user is not None:
            set_event_cookie(response, latest_user)

    email_sent = False
    if succeeded_slots and latest_user is not None:
        state_ids = {s.get("stateId") for s in succeeded_slots if s.get("stateId") is not None}
        email_state_id = next(iter(state_ids)) if len(state_ids) == 1 else None
        conf_res = dispatch_judge_signup_confirmation(
            store,
            latest_user,
            succeeded_slots,
            state_id=email_state_id,
        )
        slots_by_conference: dict[Any, list[dict]] = {}
        for slot_item in succeeded_slots:
            slots_by_conference.setdefault(slot_item.get("conferenceId"), []).append(slot_item)
        for ev_id, ev_slots in slots_by_conference.items():
            ev_obj = store.get_conference(int(ev_id)) if ev_id is not None else None
            dispatch_signup_email_rules(store, latest_user, "JUDGE", ev_slots, conference=ev_obj)
        email_sent = bool(conf_res.get("attempted", True))

    if not signups and failed:
        raise HTTPException(status_code=failed[0]["statusCode"], detail=failed[0]["detail"])

    return {"signups": signups, "failed": failed, "emailSent": email_sent}


@router.post("/{event_id}/signups", status_code=201)
async def create_signup(
    request: Request,
    response: Response,
    event_id: int,
    body: SignupIn,
    user: dict = Depends(require_auth),
):
    store: JsonStore = request.app.state.store
    if body.role == "JUDGE":
        with store.transaction():
            signup, slot_info, cookie_needs_refresh, db_user = _create_judge_signup_in_tx(
                store=store,
                user=user,
                event_id=event_id,
                time_slot_id=body.timeSlotId,
                hold_token=body.holdToken,
                phone=body.phone,
                org_token=body.orgToken,
                chapter=body.chapter,
            )
            if cookie_needs_refresh:
                set_event_cookie(response, db_user)
        dispatch_judge_signup_confirmation(
            store,
            db_user,
            [slot_info],
            state_id=slot_info.get("stateId"),
        )
        ev_obj = store.get_conference(int(slot_info["conferenceId"])) if slot_info.get("conferenceId") is not None else None
        dispatch_signup_email_rules(store, db_user, "JUDGE", [slot_info], conference=ev_obj)
        return signup

    with store.transaction():
        event = store.get_event(event_id)
        if not event:
            raise HTTPException(status_code=404, detail="Event not found")
        assert_state_access(user, event["stateId"])
        conference = store.get_conference(event["conferenceId"])
        if (((conference or {}).get("category") or "PUBLIC") != "PUBLIC" or (event.get("category") or "PUBLIC") != "PUBLIC") and user.get("role") != "ADMIN":
            raise HTTPException(status_code=403, detail="This conference is restricted to administrators")
        db_user = store.get_user(user["sub"])
        user_org, link_org, cookie_needs_refresh = _resolve_org_access_and_link(store, db_user, event, body.orgToken)
        if event["status"] != "OPEN":
            raise HTTPException(status_code=409, detail="Event is not open")
        if datetime.now(timezone.utc) > datetime.fromisoformat(event["signupClosesAt"].replace("Z", "+00:00")):
            raise HTTPException(status_code=409, detail="Signup period has closed")

        if any(s["userId"] == user["sub"] and s["role"] == "COMPETITOR" for s in event.get("signups", [])):
            raise HTTPException(status_code=409, detail="Duplicate signup")

        if event.get("participationMode") == "INDIVIDUAL" and body.isTeam:
            raise HTTPException(status_code=400, detail="Individual participants cannot sign up as a team")
        if event.get("participationMode") == "TEAM" and not body.isTeam:
            raise HTTPException(status_code=400, detail="Team participants must sign up as a team")
        if body.isTeam:
            members = [m.strip() for m in (body.teamMembers or []) if m.strip()]
            if len(members) > event.get("maxTeamSize", 4):
                raise HTTPException(status_code=400, detail="Too many team members")
        if body.timeSlotId is None:
            raise HTTPException(status_code=400, detail="Time slot must be provided")
        slot = next((ts for ts in event["timeSlots"] if ts["id"] == body.timeSlotId), None)
        if not slot:
            raise HTTPException(status_code=400, detail="Invalid time slot")
        cap = 1 if event.get("eventType") == "INTERVIEW" else int(slot["capacity"])
        taken = sum(
            1 for s in event.get("signups", [])
            if s["role"] == "COMPETITOR" and s["timeSlotId"] == body.timeSlotId and s["approved"]
        )
        if taken >= cap:
            detail = (
                "That interview time slot is already booked"
                if event.get("eventType") == "INTERVIEW"
                else "That time slot is full"
            )
            raise HTTPException(status_code=409, detail=detail)

        effective_chapter = body.chapter or (user_org["name"] if user_org else (link_org["name"] if link_org else db_user.get("chapter")))
        signup_id = store.next_id("signup")
        signup = {
            "id": signup_id,
            "eventId": event_id,
            "userId": user["sub"],
            "role": body.role,
            "approved": True,
            "timeSlotId": body.timeSlotId,
            "isTeam": body.isTeam,
            "teamName": body.teamName,
            "teamMembers": body.teamMembers,
            "chapter": effective_chapter,
            "organizationId": user_org["id"] if user_org else (link_org["id"] if link_org else None),
            "phone": body.phone or db_user.get("phone"),
            "createdAt": utc_now_iso(),
        }
        event["signups"] = event.get("signups", []) + [signup]
        store.save_event(event)
        send_signup_confirmation(db_user["email"], db_user["name"], event["name"], body.role, store=store)
        state_obj = store.get_state(event["stateId"]) if event.get("stateId") is not None else None
        student_slot_info = {
            "stateId": event.get("stateId"),
            "stateName": state_obj.get("name", "") if state_obj else "",
            "conferenceId": event.get("conferenceId"),
            "conferenceName": (conference or {}).get("name", ""),
            "eventId": event["id"],
            "eventName": event.get("name", ""),
            "startsAt": slot.get("startsAt", ""),
            "endsAt": slot.get("endsAt", ""),
            "room": slot.get("room", ""),
            "location": event.get("location") or (conference or {}).get("location", ""),
        }
        dispatch_signup_email_rules(store, db_user, "STUDENT", [student_slot_info], conference=conference, event=event)
        if cookie_needs_refresh:
            set_event_cookie(response, db_user)
        return signup


@router.delete("/{event_id}/signups/{signup_id}", status_code=204)
async def delete_signup(
    request: Request,
    event_id: int,
    signup_id: int,
    user: dict = Depends(require_auth),
):
    store: JsonStore = request.app.state.store
    with store.transaction():
        event = store.get_event(event_id)
        if not event:
            raise HTTPException(status_code=404, detail="Event not found")
        assert_state_access(user, event["stateId"])
        if event["status"] != "OPEN":
            raise HTTPException(status_code=409, detail="Event is not open")
        signup = next((s for s in event.get("signups", []) if s["id"] == signup_id), None)
        if not signup:
            raise HTTPException(status_code=404, detail="Signup not found")
        if signup["userId"] != user["sub"] and user["role"] != "ADMIN":
            raise HTTPException(status_code=403, detail="Forbidden")
        event["signups"] = [s for s in event["signups"] if s["id"] != signup_id]
        store.save_event(event)

    if user["role"] == "ADMIN" and signup.get("role") == "JUDGE" and signup.get("userId") != user["sub"]:
        try:
            judge_user = store.get_user(signup["userId"])
            if judge_user and judge_user.get("email"):
                from .admin import resolve_system_email_template
                from ..services.notifications import send_mail
                conference = store.get_conference(event["conferenceId"]) if event.get("conferenceId") else None
                base_url = str(request.base_url).rstrip("/")
                ctx = {
                    "name": judge_user.get("name") or judge_user["email"],
                    "email": judge_user["email"],
                    "conference_name": (conference or {}).get("name") or "",
                    "event_name": event.get("name") or "",
                    "base_url": base_url,
                }
                rule = next((r for r in store.list_email_rules() if r.get("triggerType") == "ON_JUDGE_REMOVED"), None)
                if rule is None or rule.get("enabled", True):
                    if rule:
                        subj = str(rule.get("subject") or "")
                        body_text = str(rule.get("body") or "")
                        for k, v in ctx.items():
                            subj = subj.replace("{{" + k + "}}", str(v or ""))
                            body_text = body_text.replace("{{" + k + "}}", str(v or ""))
                    else:
                        subj, body_text = resolve_system_email_template(store, "judgeRemoved", ctx)
                    extra = [
                        e.strip()
                        for field in (rule.get("cc", "") if rule else "", rule.get("customEmails", "") if rule else "")
                        for e in str(field).split(",")
                        if e.strip()
                    ]
                    for rcpt in [judge_user["email"], *extra]:
                        send_mail(to=rcpt, subject=subj, text=body_text, store=store)
        except Exception:
            pass
    elif signup.get("userId") == user["sub"]:
        try:
            target_user = store.get_user(user["sub"])
            if target_user and target_user.get("email"):
                from .admin import resolve_system_email_template
                from ..services.notifications import send_mail
                conference = store.get_conference(event["conferenceId"]) if event.get("conferenceId") else None
                base_url = str(request.base_url).rstrip("/")
                ctx = {
                    "name": target_user.get("name") or target_user["email"],
                    "email": target_user["email"],
                    "conference_name": (conference or {}).get("name") or "",
                    "event_name": event.get("name") or "",
                    "base_url": base_url,
                }
                rule = next((r for r in store.list_email_rules() if r.get("triggerType") == "ON_UNREGISTER"), None)
                if rule is None or rule.get("enabled", True):
                    if rule:
                        subj = str(rule.get("subject") or "")
                        body_text = str(rule.get("body") or "")
                        for k, v in ctx.items():
                            subj = subj.replace("{{" + k + "}}", str(v or ""))
                            body_text = body_text.replace("{{" + k + "}}", str(v or ""))
                    else:
                        subj, body_text = resolve_system_email_template(store, "userUnregistered", ctx)
                    extra = [
                        e.strip()
                        for field in (rule.get("cc", "") if rule else "", rule.get("customEmails", "") if rule else "")
                        for e in str(field).split(",")
                        if e.strip()
                    ]
                    for rcpt in [target_user["email"], *extra]:
                        send_mail(to=rcpt, subject=subj, text=body_text, store=store)
        except Exception:
            pass


@router.post("/{event_id}/signups/{signup_id}/approve", status_code=200)
@router.patch("/{event_id}/signups/{signup_id}/approve", status_code=200)
async def approve_signup(
    request: Request,
    event_id: int,
    signup_id: int,
    admin: dict = Depends(require_role("ADMIN")),
):
    store: JsonStore = request.app.state.store
    with store.transaction():
        event = store.get_event(event_id)
        if not event:
            raise HTTPException(status_code=404, detail="Event not found")
        assert_state_access(admin, event["stateId"])
        signup = next((s for s in event.get("signups", []) if s["id"] == signup_id), None)
        if not signup:
            raise HTTPException(status_code=404, detail="Signup not found")
        if signup["role"] != "JUDGE":
            raise HTTPException(status_code=400, detail="Only judge signups can be approved")
        signup["approved"] = True
        db_user = store.get_user(signup["userId"])
        if db_user["role"] != "ADMIN":
            db_user["role"] = "JUDGE"
            db_user["judgeRequested"] = False
            store.save_user(db_user)
        for s in event.get("signups", []):
            if s["userId"] == signup["userId"] and s["role"] == "JUDGE" and not s["approved"]:
                s["approved"] = True
        store.save_event(event)
        send_judge_authorization_decision(db_user["email"], db_user["name"], approved=True, store=store)
        return signup


@router.post("/{event_id}/signups/{signup_id}/reject", status_code=204)
@router.patch("/{event_id}/signups/{signup_id}/reject", status_code=204)
async def reject_signup(
    request: Request,
    event_id: int,
    signup_id: int,
    admin: dict = Depends(require_role("ADMIN")),
):
    store: JsonStore = request.app.state.store
    with store.transaction():
        event = store.get_event(event_id)
        if not event:
            raise HTTPException(status_code=404, detail="Event not found")
        assert_state_access(admin, event["stateId"])
        signup = next((s for s in event.get("signups", []) if s["id"] == signup_id), None)
        if not signup:
            raise HTTPException(status_code=404, detail="Signup not found")
        if signup["role"] != "JUDGE":
            raise HTTPException(status_code=400, detail="Only judge signups can be rejected")
        event["signups"] = [s for s in event["signups"] if s["id"] != signup_id]
        for a in event.get("assignments", []):
            if a.get("judgeUserId") == signup["userId"] and (signup.get("timeSlotId") is None or a.get("timeSlotId") == signup.get("timeSlotId")):
                a["judgeUserId"] = None
        store.save_event(event)
        db_user = store.get_user(signup["userId"])
        pending_judge_signups = [
            s for s in event.get("signups", [])
            if s["userId"] == signup["userId"] and s["role"] == "JUDGE" and not s["approved"]
        ]
        if not pending_judge_signups:
            db_user["judgeRequested"] = False
            store.save_user(db_user)
        send_judge_authorization_decision(db_user["email"], db_user["name"], approved=False, store=store)


@router.get("/{event_id}/signups/export.csv")
async def export_signups(
    request: Request,
    event_id: int,
    admin: dict = Depends(require_role("ADMIN")),
):
    store: JsonStore = request.app.state.store
    event = store.get_event(event_id)
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    assert_state_access(admin, event["stateId"])
    signups = event.get("signups", [])
    users_by_id = {u["id"]: u for u in store.list_users()}
    slots_by_id = {ts["id"]: ts for ts in event.get("timeSlots", [])}
    headers = [
        "Signup ID", "Role", "Approved", "User Name", "User Email", "Phone", "Is Team", "Team Name", "Team Members",
        "Chapter", "Room", "Slot Start", "Slot End", "Created At"
    ]
    rows = []
    for signup in signups:
        user = users_by_id.get(signup["userId"])
        slot = slots_by_id.get(signup["timeSlotId"])
        rows.append([
            signup["id"],
            signup["role"],
            signup["approved"],
            user["name"] if user else "",
            user["email"] if user else "",
            (signup.get("phone") or (user.get("phone") if user else "") or ""),
            signup["isTeam"],
            signup["teamName"] if signup["isTeam"] else "",
            ", ".join(signup["teamMembers"] or []) if signup["isTeam"] else "",
            signup["chapter"] or "",
            slot.get("room", "") if slot else "",
            slot.get("startsAt", "") if slot else "",
            slot.get("endsAt", "") if slot else "",
            signup["createdAt"]
        ])
    csv_content = to_csv(headers, rows)
    return Response(
        content=csv_content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="signups-event-{event_id}.csv"'},
    )
