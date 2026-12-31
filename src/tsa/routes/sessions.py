from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field

from tsa.auth import assert_state_access, get_current_user, require_auth, is_super_admin, require_role
from tsa.store import JsonStore

router = APIRouter(prefix="/api/sessions", tags=["sessions"])

JUDGE_HOLD_TTL_SECONDS = 15 * 60


# ── Pydantic input models ────────────────────────────────────────────────

class TimeSlotIn(BaseModel):
    startsAt: str
    endsAt: str
    capacity: int = Field(default=1, ge=1)
    room: str = "Main"
    judgeCapacity: int = Field(default=2, ge=0)


class SessionCreateIn(BaseModel):
    eventId: int
    name: str
    description: str = ""
    details: str = ""
    location: str = ""
    startsAt: Optional[str] = None
    endsAt: Optional[str] = None
    signupClosesAt: Optional[str] = None
    sessionType: Literal["COMPETITION", "INTERVIEW"] = "COMPETITION"
    participationMode: Literal["INDIVIDUAL", "TEAM", "BOTH"] = "BOTH"
    maxTeamSize: int = Field(default=4, ge=1, le=20)
    category: Literal["PUBLIC", "RESTRICTED"] = "PUBLIC"
    timeSlots: list[TimeSlotIn]


class SessionUpdateIn(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    details: Optional[str] = None
    location: Optional[str] = None
    startsAt: Optional[str] = None
    endsAt: Optional[str] = None
    signupClosesAt: Optional[str] = None
    sessionType: Optional[Literal["COMPETITION", "INTERVIEW"]] = None
    participationMode: Optional[Literal["INDIVIDUAL", "TEAM", "BOTH"]] = None
    maxTeamSize: Optional[int] = Field(default=None, ge=1, le=20)
    status: Optional[Literal["OPEN", "CLOSED", "ASSIGNED"]] = None
    category: Optional[Literal["PUBLIC", "RESTRICTED"]] = None
    linkedSessionId: Optional[int] = None


class JudgeHoldIn(BaseModel):
    timeSlotId: int
    holdToken: str = Field(..., min_length=4, max_length=128)


class SlotUpdateIn(BaseModel):
    startsAt: Optional[str] = None
    endsAt: Optional[str] = None
    room: Optional[str] = None
    capacity: Optional[int] = Field(default=None, ge=1)
    judgeCapacity: Optional[int] = Field(default=None, ge=0)


# ── Helpers ───────────────────────────────────────────────────────────────

def active_judge_holds(session: dict, now: Optional[datetime] = None) -> list[dict]:
    now_dt = now or datetime.now(timezone.utc)
    active = []
    for h in session.get("judgeSlotHolds", []) or []:
        exp = h.get("expiresAt")
        if not exp:
            continue
        try:
            exp_dt = datetime.fromisoformat(str(exp).replace("Z", "+00:00"))
        except ValueError:
            continue
        if exp_dt > now_dt:
            active.append(h)
    return active

def _enrich_slots(session: dict, hold_token: Optional[str] = None) -> list[dict]:
    enriched_slots = []
    holds = active_judge_holds(session)
    for slot in session.get("timeSlots", []):
        sid = slot["id"]
        comp_cap = 1 if session.get("sessionType") == "INTERVIEW" else int(slot.get("capacity", 1))
        judge_cap = int(slot.get("judgeCapacity", 2))
        comp_taken = sum(1 for su in session.get("signups", []) if su.get("role") == "COMPETITOR" and su.get("timeSlotId") == sid)
        judge_taken = sum(1 for su in session.get("signups", []) if su.get("role") == "JUDGE" and su.get("timeSlotId") == sid)
        slot_holds = [h for h in holds if h.get("timeSlotId") == sid]
        my_hold = next((h for h in slot_holds if hold_token and h.get("holdToken") == hold_token), None)
        other_holds = [h for h in slot_holds if not hold_token or h.get("holdToken") != hold_token]
        judge_remaining = max(0, judge_cap - judge_taken - len(other_holds))
        enriched_slots.append({
            **slot,
            "capacity": comp_cap,
            "judgeCapacity": judge_cap,
            "competitorTaken": comp_taken,
            "competitorRemaining": max(0, comp_cap - comp_taken),
            "judgeTaken": judge_taken,
            "judgeRemaining": judge_remaining,
            "heldByMe": my_hold is not None,
            "heldByOther": len(other_holds) > 0,
            "holdExpiresAt": my_hold["expiresAt"] if my_hold else (other_holds[0]["expiresAt"] if other_holds else None),
        })
    return enriched_slots


def _enrich_summary(session: dict, events: list, states: list, hold_token: Optional[str] = None) -> dict:
    ev = next((e for e in events if e["id"] == session.get("eventId")), {})
    st = next((s for s in states if s["id"] == session.get("stateId")), {})
    enriched_slots = _enrich_slots(session, hold_token=hold_token)
    return {
        **session,
        "eventName": ev.get("name", ""),
        "eventLevel": ev.get("level", ""),
        "eventCategory": ev.get("category") or "PUBLIC",
        "category": session.get("category") or "PUBLIC",
        "description": session.get("description", ""),
        "details": session.get("details", ""),
        "stateName": st.get("name", ""),
        "signupCount": len(session.get("signups", [])),
        "slotCount": len(session.get("timeSlots", [])),
        "timeSlots": enriched_slots,
        "availableJudgeSlots": [sl for sl in enriched_slots if sl["judgeRemaining"] > 0],
        "openJudgeSlots": sum(sl["judgeRemaining"] for sl in enriched_slots),
        "availableCompetitorSlots": [sl for sl in enriched_slots if sl["competitorRemaining"] > 0],
    }


def _public_session_summary(session: dict, events: list, states: list, hold_token: Optional[str] = None) -> dict:
    summary = _enrich_summary(session, events, states, hold_token=hold_token)
    slot_keys = ("id", "startsAt", "endsAt", "room", "judgeCapacity", "judgeTaken", "judgeRemaining", "heldByMe", "heldByOther", "holdExpiresAt")
    return {
        "id": summary.get("id"),
        "eventId": summary.get("eventId"),
        "stateId": summary.get("stateId"),
        "eventName": summary.get("eventName", ""),
        "eventLevel": summary.get("eventLevel", ""),
        "eventCategory": summary.get("eventCategory") or "PUBLIC",
        "category": session.get("category") or "PUBLIC",
        "stateName": summary.get("stateName", ""),
        "name": summary.get("name", ""),
        "description": summary.get("description", ""),
        "details": summary.get("details", ""),
        "location": summary.get("location", ""),
        "sessionType": summary.get("sessionType"),
        "status": summary.get("status"),
        "startsAt": summary.get("startsAt"),
        "endsAt": summary.get("endsAt"),
        "signupClosesAt": summary.get("signupClosesAt"),
        "slotCount": summary.get("slotCount", 0),
        "timeSlots": [{k: sl.get(k) for k in slot_keys} for sl in summary.get("timeSlots", [])],
        "availableJudgeSlots": [{k: sl.get(k) for k in slot_keys} for sl in summary.get("availableJudgeSlots", [])],
        "openJudgeSlots": summary.get("openJudgeSlots", 0),
    }


def _org_allowed_filters(store: JsonStore, user: dict) -> tuple[Optional[set[int]], Optional[set[int]]]:
    if user.get("role") == "ADMIN":
        return None, None
    db_user = store.get_user(user["sub"])
    org_id = (db_user or {}).get("organizationId") or user.get("organizationId")
    if org_id is None:
        return None, None
    org = store.get_organization(org_id)
    if not org:
        return set(), set()
    ev_ids = set(org.get("allowedEventIds", []))
    sess_ids = set(org["allowedSessionIds"]) if org.get("allowedSessionIds") is not None else None
    return ev_ids, sess_ids


def _slot_matches_schedule(slot: dict, date_filter: Optional[str], schedule_filter: Optional[str]) -> bool:
    """Check a single time slot against date/schedule filters (AND when both provided)."""
    if date_filter and date_filter.strip():
        df = date_filter.strip()[:10]
        starts_at = str(slot.get("startsAt") or "")
        ends_at = str(slot.get("endsAt") or "")
        start_d, end_d = starts_at[:10], ends_at[:10]
        date_ok = (
            df == start_d
            or df == end_d
            or (len(start_d) == 10 and len(end_d) == 10 and start_d <= df <= end_d)
        )
        if not date_ok:
            return False
    if schedule_filter and schedule_filter.strip():
        sf = schedule_filter.strip().lower()
        candidates = []
        for key in ("startsAt", "endsAt", "room"):
            val = slot.get(key)
            if val:
                candidates.append(str(val))
        for ts_key in ("startsAt", "endsAt"):
            ts = slot.get(ts_key)
            if not ts:
                continue
            try:
                dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
            except ValueError:
                continue
            candidates.append(dt.strftime("%Y-%m-%d %H:%M"))
            candidates.append(dt.strftime("%b %d"))
            candidates.append(dt.strftime("%I:%M %p"))
            # strip leading zeros variants (e.g. "05" -> "5", "09:00" -> "9:00")
            candidates.append(dt.strftime("%Y-%m-%d %H:%M").replace("-0", "-"))
            candidates.append(dt.strftime("%I:%M %p").replace(" 0", " "))
        for cand in candidates:
            if sf in cand.lower():
                return True
        return False
    return True


def _matches_schedule(session: dict, date_filter: Optional[str], schedule_filter: Optional[str], only_open_judge: bool = False) -> bool:
    """Check a session (with enriched timeSlots) against date/schedule filters."""
    has_date = bool(date_filter and date_filter.strip())
    has_schedule = bool(schedule_filter and schedule_filter.strip())
    if not has_date and not has_schedule:
        return True

    slots = session.get("timeSlots", []) or []
    if only_open_judge:
        slots = [sl for sl in slots if sl.get("judgeRemaining", 0) > 0]
    for sl in slots:
        if _slot_matches_schedule(sl, date_filter, schedule_filter):
            return True

    if not only_open_judge or not slots:
        # Fallback: check session top-level fields
        top = {"startsAt": session.get("startsAt"), "endsAt": session.get("endsAt"), "room": session.get("location")}
        if _slot_matches_schedule(top, date_filter, schedule_filter):
            return True
    return False


# ── Routes ────────────────────────────────────────────────────────────────

@router.get("")
async def list_sessions(
    request: Request,
    stateId: Optional[int] = Query(None),
    eventId: Optional[int] = Query(None),
    sessionType: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    onlyOpenJudgeSlots: bool = Query(False),
    date: Optional[str] = Query(None),
    schedule: Optional[str] = Query(None),
    holdToken: Optional[str] = Query(None),
    user: dict = Depends(require_auth),
):
    store: JsonStore = request.app.state.store
    sessions = store.list_sessions(state_id=stateId, event_id=eventId)

    # Enforce state scope for non-super-admins
    if not is_super_admin(user):
        user_state = user.get("stateId")
        if stateId is not None and stateId != user_state:
            raise HTTPException(status_code=403, detail="Cannot access another state's sessions.")
        sessions = [s for s in sessions if s.get("stateId") == user_state]

    if stateId is not None:
        sessions = [s for s in sessions if s.get("stateId") == stateId]
    if eventId is not None:
        sessions = [s for s in sessions if s.get("eventId") == eventId]
    if sessionType is not None:
        sessions = [s for s in sessions if s.get("sessionType") == sessionType]

    events = store.list_events()
    events_by_id = {e["id"]: e for e in events}
    states = store.list_states()

    if user.get("role") != "ADMIN":
        sessions = [
            s for s in sessions
            if (events_by_id.get(s.get("eventId"), {}).get("category") or "PUBLIC") == "PUBLIC"
            and (s.get("category") or "PUBLIC") == "PUBLIC"
        ]
        allowed_ev_ids, allowed_sess_ids = _org_allowed_filters(store, user)
        if allowed_ev_ids is not None:
            sessions = [s for s in sessions if s.get("eventId") in allowed_ev_ids]
        if allowed_sess_ids is not None:
            sessions = [s for s in sessions if s.get("id") in allowed_sess_ids]

    enriched = [_enrich_summary(s, events, states, hold_token=holdToken) for s in sessions]

    if q:
        q_low = q.strip().lower()
        enriched = [s for s in enriched if any(q_low in str(s.get(k) or "").lower() for k in ("name", "description", "details", "location", "eventName", "stateName"))]

    if onlyOpenJudgeSlots:
        enriched = [s for s in enriched if s.get("status") == "OPEN" and s.get("openJudgeSlots", 0) > 0]

    if date or (schedule and schedule.strip()):
        enriched = [s for s in enriched if _matches_schedule(s, date, schedule, only_open_judge=onlyOpenJudgeSlots)]

    if user.get("role") == "ADMIN":
        users_by_id = {u["id"]: u for u in store.list_users()}
        for s in enriched:
            s["judgeSignups"] = [
                {
                    "id": su["id"],
                    "userId": su["userId"],
                    "userName": (users_by_id.get(su["userId"]) or {}).get("name", ""),
                    "userEmail": (users_by_id.get(su["userId"]) or {}).get("email", ""),
                    "userPhone": su.get("phone") or (users_by_id.get(su["userId"]) or {}).get("phone") or "",
                    "timeSlotId": su.get("timeSlotId"),
                    "approved": bool(su.get("approved")),
                }
                for su in s.get("signups", [])
                if su.get("role") == "JUDGE"
            ]

    return enriched


@router.get("/public")
async def list_public_sessions(
    request: Request,
    stateId: Optional[int] = Query(None),
    eventId: Optional[int] = Query(None),
    sessionType: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    onlyOpenJudgeSlots: bool = Query(True),
    date: Optional[str] = Query(None),
    schedule: Optional[str] = Query(None),
    holdToken: Optional[str] = Query(None),
    orgToken: Optional[str] = Query(None),
):
    store: JsonStore = request.app.state.store
    sessions = store.list_sessions(state_id=stateId, event_id=eventId)

    if stateId is not None:
        sessions = [s for s in sessions if s.get("stateId") == stateId]
    if eventId is not None:
        sessions = [s for s in sessions if s.get("eventId") == eventId]
    if sessionType is not None:
        sessions = [s for s in sessions if s.get("sessionType") == sessionType]

    events = store.list_events()
    events_by_id = {e["id"]: e for e in events}
    states = store.list_states()

    sessions = [s for s in sessions if (events_by_id.get(s.get("eventId"), {}).get("category") or "PUBLIC") == "PUBLIC" and (s.get("category") or "PUBLIC") == "PUBLIC"]
    if orgToken and orgToken.strip():
        org = store.find_organization_by_token(orgToken.strip())
        if not org:
            raise HTTPException(status_code=404, detail="Invalid organization link.")
        allowed_ids = set(org.get("allowedEventIds", []))
        sessions = [s for s in sessions if s.get("stateId") == org["stateId"] and s.get("eventId") in allowed_ids]
        if org.get("allowedSessionIds") is not None:
            sessions = [s for s in sessions if s.get("id") in set(org["allowedSessionIds"])]

    enriched = [_public_session_summary(s, events, states, hold_token=holdToken) for s in sessions]

    if q:
        q_low = q.strip().lower()
        enriched = [s for s in enriched if any(q_low in str(s.get(k) or "").lower() for k in ("name", "description", "details", "location", "eventName", "stateName"))]

    if onlyOpenJudgeSlots:
        enriched = [s for s in enriched if s.get("status") == "OPEN" and s.get("openJudgeSlots", 0) > 0]

    if date or (schedule and schedule.strip()):
        enriched = [s for s in enriched if _matches_schedule(s, date, schedule, only_open_judge=onlyOpenJudgeSlots)]

    return enriched


@router.post("/{session_id}/judge-holds")
async def acquire_judge_hold(session_id: int, body: JudgeHoldIn, request: Request):
    store: JsonStore = request.app.state.store
    with store.transaction():
        session = store.get_session(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Session not found.")
        ev = store.get_event(session.get("eventId"))
        is_restricted = ((ev or {}).get("category") or "PUBLIC") != "PUBLIC" or (session.get("category") or "PUBLIC") != "PUBLIC"
        current_user = await get_current_user(request)
        if is_restricted and (not current_user or current_user.get("role") != "ADMIN"):
            raise HTTPException(status_code=403, detail="This event is restricted to administrators.")
        if current_user and current_user.get("role") != "ADMIN":
            allowed_ev_ids, allowed_sess_ids = _org_allowed_filters(store, current_user)
            if (allowed_ev_ids is not None and session.get("eventId") not in allowed_ev_ids) or (allowed_sess_ids is not None and session.get("id") not in allowed_sess_ids):
                raise HTTPException(status_code=403, detail="Access denied: event is not in your organization's allowed list.")
        if session.get("status") != "OPEN":
            raise HTTPException(status_code=409, detail="Session is not open.")
        now = datetime.now(timezone.utc)
        closes_at = session.get("signupClosesAt")
        if closes_at:
            try:
                if now > datetime.fromisoformat(str(closes_at).replace("Z", "+00:00")):
                    raise HTTPException(status_code=409, detail="Signup period has closed.")
            except ValueError:
                pass
        slot = next((ts for ts in session.get("timeSlots", []) if ts["id"] == body.timeSlotId), None)
        if slot is None:
            raise HTTPException(status_code=400, detail="Invalid time slot.")
        raw_holds = session.get("judgeSlotHolds", []) or []
        holds = active_judge_holds(session, now)
        if len(holds) != len(raw_holds):
            session["judgeSlotHolds"] = holds
            store.save_session(session)
        judge_cap = int(slot.get("judgeCapacity", 2))
        judge_taken = sum(
            1 for su in session.get("signups", [])
            if su.get("role") == "JUDGE" and su.get("timeSlotId") == body.timeSlotId
        )
        base_remaining = max(0, judge_cap - judge_taken)
        if base_remaining <= 0:
            raise HTTPException(status_code=409, detail="No judge slots remaining for that time window.")
        if base_remaining > 1:
            return {
                "locked": False,
                "reason": "multiple_slots_available",
                "timeSlotId": body.timeSlotId,
                "judgeRemaining": base_remaining,
                "expiresAt": None,
                "remainingSeconds": 0,
            }
        slot_holds = [h for h in holds if h.get("timeSlotId") == body.timeSlotId]
        my_hold = next((h for h in slot_holds if h.get("holdToken") == body.holdToken), None)
        if my_hold:
            exp_dt = datetime.fromisoformat(str(my_hold["expiresAt"]).replace("Z", "+00:00"))
            rem_sec = max(1, int((exp_dt - now).total_seconds()))
            return {
                "locked": True,
                "timeSlotId": body.timeSlotId,
                "expiresAt": my_hold["expiresAt"],
                "remainingSeconds": rem_sec,
                "judgeRemaining": 1,
            }
        if slot_holds:
            raise HTTPException(
                status_code=409,
                detail="This last judge slot is currently held by another volunteer completing signup. Please try again shortly.",
            )
        expires_at = (now + timedelta(seconds=JUDGE_HOLD_TTL_SECONDS)).isoformat().replace("+00:00", "Z")
        holds.append({
            "timeSlotId": body.timeSlotId,
            "holdToken": body.holdToken,
            "createdAt": now.isoformat().replace("+00:00", "Z"),
            "expiresAt": expires_at,
        })
        session["judgeSlotHolds"] = holds
        store.save_session(session)
        return {
            "locked": True,
            "timeSlotId": body.timeSlotId,
            "expiresAt": expires_at,
            "remainingSeconds": JUDGE_HOLD_TTL_SECONDS,
            "judgeRemaining": 1,
        }


@router.post("/{session_id}/judge-holds/release")
async def release_judge_hold(session_id: int, body: JudgeHoldIn, request: Request):
    store: JsonStore = request.app.state.store
    with store.transaction():
        session = store.get_session(session_id)
        if session is None:
            return {"released": False}
        holds = active_judge_holds(session)
        new_holds = [
            h for h in holds
            if not (h.get("timeSlotId") == body.timeSlotId and h.get("holdToken") == body.holdToken)
        ]
        released = len(new_holds) < len(holds)
        if released or len(holds) != len(session.get("judgeSlotHolds", []) or []):
            session["judgeSlotHolds"] = new_holds
            store.save_session(session)
        return {"released": released}


@router.get("/{session_id}")
async def get_session(session_id: int, request: Request, user: dict = Depends(require_auth)):
    store: JsonStore = request.app.state.store
    session = store.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found.")

    assert_state_access(user, session["stateId"])

    events = store.list_events()
    ev = next((e for e in events if e["id"] == session.get("eventId")), {})
    if user.get("role") != "ADMIN":
        if (ev.get("category") or "PUBLIC") != "PUBLIC" or (s_cat := session.get("category") or "PUBLIC") != "PUBLIC":
            raise HTTPException(status_code=403, detail="This event is restricted to administrators.")
        allowed_ev_ids, allowed_sess_ids = _org_allowed_filters(store, user)
        if (allowed_ev_ids is not None and session.get("eventId") not in allowed_ev_ids) or (allowed_sess_ids is not None and session.get("id") not in allowed_sess_ids):
            raise HTTPException(status_code=403, detail="Access denied: event is not in your organization's allowed list.")
    states = store.list_states()
    users = {u["id"]: u for u in store.list_users()}

    ev = next((e for e in events if e["id"] == session.get("eventId")), {})
    st = next((s for s in states if s["id"] == session.get("stateId")), {})

    # Enrich signups
    slots_by_id = {sl["id"]: sl for sl in session.get("timeSlots", [])}
    enriched_signups = []
    for su in session.get("signups", []):
        u = users.get(su.get("userId"), {})
        slot = slots_by_id.get(su.get("slotId"))
        user_view = {"id": u.get("id"), "name": u.get("name"), "email": u.get("email")}
        if user.get("role") == "ADMIN" or su.get("userId") == user.get("sub"):
            user_view["phone"] = u.get("phone")
        enriched_signups.append({**su, "user": user_view, "timeSlot": slot})

    # Enrich assignments
    signups_by_id = {s["id"]: s for s in session.get("signups", [])}
    enriched_assignments = []
    for a in session.get("assignments", []):
        comp = users.get(a.get("competitorUserId"), {})
        judge = users.get(a.get("judgeUserId"), {})
        slot = slots_by_id.get(a.get("slotId"))
        su = signups_by_id.get(a.get("signupId"))
        enriched_assignments.append({**a, "competitor": {"id": comp.get("id"), "name": comp.get("name")}, "judge": {"id": judge.get("id"), "name": judge.get("name")}, "timeSlot": slot, "signup": su})

    enriched_slots = _enrich_slots(session)
    return {
        **session,
        "signups": enriched_signups,
        "assignments": enriched_assignments,
        "eventName": ev.get("name", ""),
        "eventLevel": ev.get("level", ""),
        "stateName": st.get("name", ""),
        "description": session.get("description", ""),
        "details": session.get("details", ""),
        "timeSlots": enriched_slots,
        "availableJudgeSlots": [sl for sl in enriched_slots if sl["judgeRemaining"] > 0],
        "openJudgeSlots": sum(sl["judgeRemaining"] for sl in enriched_slots),
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_session(body: SessionCreateIn, request: Request, user: dict = Depends(require_role("ADMIN"))):
    store: JsonStore = request.app.state.store

    event = store.get_event(body.eventId)
    if event is None:
        raise HTTPException(status_code=404, detail="Event not found.")
    assert_state_access(user, event["stateId"])

    if len(body.timeSlots) < 1:
        raise HTTPException(status_code=400, detail="At least one time slot is required.")

    slots = []
    for sl in body.timeSlots:
        slot_data = sl.model_dump()
        if body.sessionType == "INTERVIEW":
            slot_data["capacity"] = 1
        slot_data["id"] = store.next_id("slot")
        slots.append(slot_data)

    starts_at = body.startsAt or (slots[0]["startsAt"] if slots else event["startsAt"])
    ends_at = body.endsAt or (slots[-1]["endsAt"] if slots else event["endsAt"])
    signup_closes_at = body.signupClosesAt or starts_at

    session = {
        "id": store.next_id("session"),
        "eventId": body.eventId,
        "stateId": event["stateId"],
        "name": body.name,
        "description": body.description,
        "details": body.details,
        "location": body.location,
        "startsAt": starts_at,
        "endsAt": ends_at,
        "signupClosesAt": signup_closes_at,
        "sessionType": body.sessionType,
        "participationMode": body.participationMode,
        "maxTeamSize": body.maxTeamSize,
        "category": body.category,
        "timeSlots": slots,
        "status": "OPEN",
        "signups": [],
        "assignments": [],
    }
    store.save_session(session)
    return session


@router.patch("/{session_id}")
async def update_session(session_id: int, body: SessionUpdateIn, request: Request, user: dict = Depends(require_role("ADMIN"))):
    store: JsonStore = request.app.state.store
    session = store.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found.")
    assert_state_access(user, session["stateId"])

    updates = body.model_dump(exclude_none=True)
    for key, val in updates.items():
        if key != "linkedSessionId":
            session[key] = val

    if "linkedSessionId" in body.model_fields_set:
        old_linked_id = session.get("linkedSessionId")
        if old_linked_id is not None and int(old_linked_id) != session_id:
            old_target = store.get_session(int(old_linked_id))
            if old_target and old_target.get("linkedSessionId") == session_id:
                old_target["linkedSessionId"] = None
                store.save_session(old_target)
        new_linked_id = body.linkedSessionId
        if new_linked_id is None:
            session["linkedSessionId"] = None
        else:
            if int(new_linked_id) == session_id:
                raise HTTPException(status_code=400, detail="Cannot link a session to itself.")
            target = store.get_session(int(new_linked_id))
            if not target:
                raise HTTPException(status_code=404, detail="Linked session not found.")
            if int(target["stateId"]) != int(session["stateId"]):
                raise HTTPException(status_code=400, detail="Linked session must be in the same state.")
            session["linkedSessionId"] = int(new_linked_id)
            target["linkedSessionId"] = session_id
            store.save_session(target)

    store.save_session(session)
    session["description"] = session.get("description", "")
    session["details"] = session.get("details", "")
    return session


@router.patch("/{session_id}/slots/{slot_id}")
async def update_slot(
    session_id: int,
    slot_id: int,
    body: SlotUpdateIn,
    request: Request,
    user: dict = Depends(require_role("ADMIN")),
):
    """Admin-only: update editable fields on one time slot of an existing session."""
    store: JsonStore = request.app.state.store
    session = store.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found.")
    assert_state_access(user, session["stateId"])

    slot = next((ts for ts in session.get("timeSlots", []) if ts["id"] == slot_id), None)
    if slot is None:
        raise HTTPException(status_code=404, detail="Time slot not found.")

    updates = body.model_dump(exclude_none=True)
    for key, val in updates.items():
        slot[key] = val
    store.save_session(session)
    return {**slot}


@router.patch("/{session_id}/close")
async def close_session(session_id: int, request: Request, user: dict = Depends(require_role("ADMIN"))):
    store: JsonStore = request.app.state.store
    session = store.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found.")
    assert_state_access(user, session["stateId"])

    session["status"] = "CLOSED"
    store.save_session(session)
    return session


@router.delete("/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_session(session_id: int, request: Request, user: dict = Depends(require_role("ADMIN"))):
    store: JsonStore = request.app.state.store
    session = store.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found.")
    assert_state_access(user, session["stateId"])

    store.delete_session(session_id)
