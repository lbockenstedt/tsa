from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field

from tsa.auth import assert_state_access, get_current_user, require_auth, is_super_admin, require_role
from tsa.store import JsonStore

router = APIRouter(prefix="/api/events", tags=["events"])

JUDGE_HOLD_TTL_SECONDS = 15 * 60


# ── Pydantic input models ────────────────────────────────────────────────

class TimeSlotIn(BaseModel):
    startsAt: str
    endsAt: str
    capacity: int = Field(default=1, ge=1)
    room: str = "Main"
    judgeCapacity: int = Field(default=2, ge=0)
    part: Literal["COMPETITION", "INTERVIEW", "VIRTUAL"] = "COMPETITION"


class EventCreateIn(BaseModel):
    conferenceId: int
    name: str
    description: str = ""
    details: str = ""
    location: str = ""
    startsAt: Optional[str] = None
    endsAt: Optional[str] = None
    signupClosesAt: Optional[str] = None
    eventType: Literal["COMPETITION", "INTERVIEW", "VIRTUAL"] = "COMPETITION"
    level: Literal["HS", "MS"] = "HS"
    participationMode: Literal["INDIVIDUAL", "TEAM", "BOTH"] = "BOTH"
    maxTeamSize: int = Field(default=4, ge=1, le=20)
    category: Literal["PUBLIC", "RESTRICTED"] = "PUBLIC"
    timeSlots: list[TimeSlotIn]


class EventUpdateIn(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    details: Optional[str] = None
    location: Optional[str] = None
    startsAt: Optional[str] = None
    endsAt: Optional[str] = None
    signupClosesAt: Optional[str] = None
    eventType: Optional[Literal["COMPETITION", "INTERVIEW", "VIRTUAL"]] = None
    level: Optional[Literal["HS", "MS"]] = None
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

def active_judge_holds(event: dict, now: Optional[datetime] = None) -> list[dict]:
    now_dt = now or datetime.now(timezone.utc)
    active = []
    for h in event.get("judgeSlotHolds", []) or []:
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

def _enrich_slots(event: dict, hold_token: Optional[str] = None) -> list[dict]:
    enriched_slots = []
    holds = active_judge_holds(event)
    for slot in event.get("timeSlots", []):
        sid = slot["id"]
        comp_cap = 1 if event.get("eventType") == "INTERVIEW" else int(slot.get("capacity", 1))
        judge_cap = int(slot.get("judgeCapacity", 2))
        comp_taken = sum(1 for su in event.get("signups", []) if su.get("role") == "COMPETITOR" and su.get("timeSlotId") == sid)
        judge_taken = sum(1 for su in event.get("signups", []) if su.get("role") == "JUDGE" and su.get("timeSlotId") == sid)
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


def _enrich_summary(event: dict, conferences: list, states: list, hold_token: Optional[str] = None) -> dict:
    ev = next((e for e in conferences if e["id"] == event.get("conferenceId")), {})
    st = next((s for s in states if s["id"] == event.get("stateId")), {})
    enriched_slots = _enrich_slots(event, hold_token=hold_token)
    return {
        **event,
        "conferenceName": ev.get("name", ""),
        "level": event.get("level", "HS"),
        "conferenceLevel": ev.get("level", ""),
        "conferenceCategory": ev.get("category") or "PUBLIC",
        "category": event.get("category") or "PUBLIC",
        "description": event.get("description", ""),
        "details": event.get("details", ""),
        "stateName": st.get("name", ""),
        "signupCount": len(event.get("signups", [])),
        "slotCount": len(event.get("timeSlots", [])),
        "timeSlots": enriched_slots,
        "availableJudgeSlots": [sl for sl in enriched_slots if sl["judgeRemaining"] > 0],
        "openJudgeSlots": sum(sl["judgeRemaining"] for sl in enriched_slots),
        "availableCompetitorSlots": [sl for sl in enriched_slots if sl["competitorRemaining"] > 0],
    }


def _public_event_summary(event: dict, conferences: list, states: list, hold_token: Optional[str] = None) -> dict:
    summary = _enrich_summary(event, conferences, states, hold_token=hold_token)
    slot_keys = ("id", "startsAt", "endsAt", "room", "judgeCapacity", "judgeTaken", "judgeRemaining", "heldByMe", "heldByOther", "holdExpiresAt")
    return {
        "id": summary.get("id"),
        "conferenceId": summary.get("conferenceId"),
        "stateId": summary.get("stateId"),
        "conferenceName": summary.get("conferenceName", ""),
        "conferenceLevel": summary.get("conferenceLevel", ""),
        "conferenceCategory": summary.get("conferenceCategory") or "PUBLIC",
        "category": event.get("category") or "PUBLIC",
        "stateName": summary.get("stateName", ""),
        "name": summary.get("name", ""),
        "description": summary.get("description", ""),
        "details": summary.get("details", ""),
        "location": summary.get("location", ""),
        "eventType": summary.get("eventType"),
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


def _matches_schedule(event: dict, date_filter: Optional[str], schedule_filter: Optional[str], only_open_judge: bool = False) -> bool:
    """Check a event (with enriched timeSlots) against date/schedule filters."""
    has_date = bool(date_filter and date_filter.strip())
    has_schedule = bool(schedule_filter and schedule_filter.strip())
    if not has_date and not has_schedule:
        return True

    slots = event.get("timeSlots", []) or []
    if only_open_judge:
        slots = [sl for sl in slots if sl.get("judgeRemaining", 0) > 0]
    for sl in slots:
        if _slot_matches_schedule(sl, date_filter, schedule_filter):
            return True

    if not only_open_judge or not slots:
        # Fallback: check event top-level fields
        top = {"startsAt": event.get("startsAt"), "endsAt": event.get("endsAt"), "room": event.get("location")}
        if _slot_matches_schedule(top, date_filter, schedule_filter):
            return True
    return False


# ── Routes ────────────────────────────────────────────────────────────────

@router.get("")
async def list_events(
    request: Request,
    stateId: Optional[int] = Query(None),
    conferenceId: Optional[int] = Query(None),
    eventType: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    onlyOpenJudgeSlots: bool = Query(False),
    date: Optional[str] = Query(None),
    schedule: Optional[str] = Query(None),
    holdToken: Optional[str] = Query(None),
    user: dict = Depends(require_auth),
):
    store: JsonStore = request.app.state.store
    events = store.list_events(state_id=stateId, conference_id=conferenceId)

    # Enforce state scope for non-super-admins
    if not is_super_admin(user):
        user_state = user.get("stateId")
        if stateId is not None and stateId != user_state:
            raise HTTPException(status_code=403, detail="Cannot access another state's events.")
        events = [s for s in events if s.get("stateId") == user_state]

    if stateId is not None:
        events = [s for s in events if s.get("stateId") == stateId]
    if conferenceId is not None:
        events = [s for s in events if s.get("conferenceId") == conferenceId]
    if eventType is not None:
        events = [s for s in events if s.get("eventType") == eventType]

    conferences = store.list_conferences()
    conferences_by_id = {e["id"]: e for e in conferences}
    states = store.list_states()

    if user.get("role") != "ADMIN":
        events = [
            s for s in events
            if (conferences_by_id.get(s.get("conferenceId"), {}).get("category") or "PUBLIC") == "PUBLIC"
            and (s.get("category") or "PUBLIC") == "PUBLIC"
        ]
        allowed_ev_ids, allowed_sess_ids = _org_allowed_filters(store, user)
        if allowed_ev_ids is not None:
            events = [s for s in events if s.get("conferenceId") in allowed_ev_ids]
        if allowed_sess_ids is not None:
            events = [s for s in events if s.get("id") in allowed_sess_ids]

    enriched = [_enrich_summary(s, conferences, states, hold_token=holdToken) for s in events]

    if q:
        q_low = q.strip().lower()
        enriched = [s for s in enriched if any(q_low in str(s.get(k) or "").lower() for k in ("name", "description", "details", "location", "conferenceName", "stateName"))]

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
async def list_public_events(
    request: Request,
    stateId: Optional[int] = Query(None),
    conferenceId: Optional[int] = Query(None),
    eventType: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    onlyOpenJudgeSlots: bool = Query(True),
    date: Optional[str] = Query(None),
    schedule: Optional[str] = Query(None),
    holdToken: Optional[str] = Query(None),
    orgToken: Optional[str] = Query(None),
):
    store: JsonStore = request.app.state.store
    events = store.list_events(state_id=stateId, conference_id=conferenceId)

    if stateId is not None:
        events = [s for s in events if s.get("stateId") == stateId]
    if conferenceId is not None:
        events = [s for s in events if s.get("conferenceId") == conferenceId]
    if eventType is not None:
        events = [s for s in events if s.get("eventType") == eventType]

    conferences = store.list_conferences()
    conferences_by_id = {e["id"]: e for e in conferences}
    states = store.list_states()

    events = [s for s in events if (conferences_by_id.get(s.get("conferenceId"), {}).get("category") or "PUBLIC") == "PUBLIC" and (s.get("category") or "PUBLIC") == "PUBLIC"]
    if orgToken and orgToken.strip():
        org = store.find_organization_by_token(orgToken.strip())
        if not org:
            raise HTTPException(status_code=404, detail="Invalid organization link.")
        allowed_ids = set(org.get("allowedEventIds", []))
        events = [s for s in events if s.get("stateId") == org["stateId"] and s.get("conferenceId") in allowed_ids]
        if org.get("allowedSessionIds") is not None:
            events = [s for s in events if s.get("id") in set(org["allowedSessionIds"])]

    enriched = [_public_event_summary(s, conferences, states, hold_token=holdToken) for s in events]

    if q:
        q_low = q.strip().lower()
        enriched = [s for s in enriched if any(q_low in str(s.get(k) or "").lower() for k in ("name", "description", "details", "location", "conferenceName", "stateName"))]

    if onlyOpenJudgeSlots:
        enriched = [s for s in enriched if s.get("status") == "OPEN" and s.get("openJudgeSlots", 0) > 0]

    if date or (schedule and schedule.strip()):
        enriched = [s for s in enriched if _matches_schedule(s, date, schedule, only_open_judge=onlyOpenJudgeSlots)]

    return enriched


@router.post("/{event_id}/judge-holds")
async def acquire_judge_hold(event_id: int, body: JudgeHoldIn, request: Request):
    store: JsonStore = request.app.state.store
    with store.transaction():
        event = store.get_event(event_id)
        if event is None:
            raise HTTPException(status_code=404, detail="Event not found.")
        ev = store.get_conference(event.get("conferenceId"))
        is_restricted = ((ev or {}).get("category") or "PUBLIC") != "PUBLIC" or (event.get("category") or "PUBLIC") != "PUBLIC"
        current_user = await get_current_user(request)
        if is_restricted and (not current_user or current_user.get("role") != "ADMIN"):
            raise HTTPException(status_code=403, detail="This conference is restricted to administrators.")
        if current_user and current_user.get("role") != "ADMIN":
            allowed_ev_ids, allowed_sess_ids = _org_allowed_filters(store, current_user)
            if (allowed_ev_ids is not None and event.get("conferenceId") not in allowed_ev_ids) or (allowed_sess_ids is not None and event.get("id") not in allowed_sess_ids):
                raise HTTPException(status_code=403, detail="Access denied: conference is not in your organization's allowed list.")
        if event.get("status") != "OPEN":
            raise HTTPException(status_code=409, detail="Event is not open.")
        now = datetime.now(timezone.utc)
        closes_at = event.get("signupClosesAt")
        if closes_at:
            try:
                if now > datetime.fromisoformat(str(closes_at).replace("Z", "+00:00")):
                    raise HTTPException(status_code=409, detail="Signup period has closed.")
            except ValueError:
                pass
        slot = next((ts for ts in event.get("timeSlots", []) if ts["id"] == body.timeSlotId), None)
        if slot is None:
            raise HTTPException(status_code=400, detail="Invalid time slot.")
        raw_holds = event.get("judgeSlotHolds", []) or []
        holds = active_judge_holds(event, now)
        if len(holds) != len(raw_holds):
            event["judgeSlotHolds"] = holds
            store.save_event(event)
        judge_cap = int(slot.get("judgeCapacity", 2))
        judge_taken = sum(
            1 for su in event.get("signups", [])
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
        event["judgeSlotHolds"] = holds
        store.save_event(event)
        return {
            "locked": True,
            "timeSlotId": body.timeSlotId,
            "expiresAt": expires_at,
            "remainingSeconds": JUDGE_HOLD_TTL_SECONDS,
            "judgeRemaining": 1,
        }


@router.post("/{event_id}/judge-holds/release")
async def release_judge_hold(event_id: int, body: JudgeHoldIn, request: Request):
    store: JsonStore = request.app.state.store
    with store.transaction():
        event = store.get_event(event_id)
        if event is None:
            return {"released": False}
        holds = active_judge_holds(event)
        new_holds = [
            h for h in holds
            if not (h.get("timeSlotId") == body.timeSlotId and h.get("holdToken") == body.holdToken)
        ]
        released = len(new_holds) < len(holds)
        if released or len(holds) != len(event.get("judgeSlotHolds", []) or []):
            event["judgeSlotHolds"] = new_holds
            store.save_event(event)
        return {"released": released}


@router.get("/{event_id}")
async def get_event(event_id: int, request: Request, user: dict = Depends(require_auth)):
    store: JsonStore = request.app.state.store
    event = store.get_event(event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Event not found.")

    assert_state_access(user, event["stateId"])

    conferences = store.list_conferences()
    ev = next((e for e in conferences if e["id"] == event.get("conferenceId")), {})
    if user.get("role") != "ADMIN":
        if (ev.get("category") or "PUBLIC") != "PUBLIC" or (s_cat := event.get("category") or "PUBLIC") != "PUBLIC":
            raise HTTPException(status_code=403, detail="This conference is restricted to administrators.")
        allowed_ev_ids, allowed_sess_ids = _org_allowed_filters(store, user)
        if (allowed_ev_ids is not None and event.get("conferenceId") not in allowed_ev_ids) or (allowed_sess_ids is not None and event.get("id") not in allowed_sess_ids):
            raise HTTPException(status_code=403, detail="Access denied: conference is not in your organization's allowed list.")
    states = store.list_states()
    users = {u["id"]: u for u in store.list_users()}

    ev = next((e for e in conferences if e["id"] == event.get("conferenceId")), {})
    st = next((s for s in states if s["id"] == event.get("stateId")), {})

    # Enrich signups
    slots_by_id = {sl["id"]: sl for sl in event.get("timeSlots", [])}
    enriched_signups = []
    for su in event.get("signups", []):
        u = users.get(su.get("userId"), {})
        slot = slots_by_id.get(su.get("slotId"))
        user_view = {"id": u.get("id"), "name": u.get("name"), "email": u.get("email")}
        if user.get("role") == "ADMIN" or su.get("userId") == user.get("sub"):
            user_view["phone"] = u.get("phone")
        enriched_signups.append({**su, "user": user_view, "timeSlot": slot})

    # Enrich assignments
    signups_by_id = {s["id"]: s for s in event.get("signups", [])}
    enriched_assignments = []
    for a in event.get("assignments", []):
        comp = users.get(a.get("competitorUserId"), {})
        judge = users.get(a.get("judgeUserId"), {})
        slot = slots_by_id.get(a.get("slotId"))
        su = signups_by_id.get(a.get("signupId"))
        enriched_assignments.append({**a, "competitor": {"id": comp.get("id"), "name": comp.get("name")}, "judge": {"id": judge.get("id"), "name": judge.get("name")}, "timeSlot": slot, "signup": su})

    enriched_slots = _enrich_slots(event)
    return {
        **event,
        "signups": enriched_signups,
        "assignments": enriched_assignments,
        "conferenceName": ev.get("name", ""),
        "level": event.get("level", "HS"),
        "conferenceLevel": ev.get("level", ""),
        "stateName": st.get("name", ""),
        "description": event.get("description", ""),
        "details": event.get("details", ""),
        "timeSlots": enriched_slots,
        "availableJudgeSlots": [sl for sl in enriched_slots if sl["judgeRemaining"] > 0],
        "openJudgeSlots": sum(sl["judgeRemaining"] for sl in enriched_slots),
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_event(body: EventCreateIn, request: Request, user: dict = Depends(require_role("ADMIN"))):
    store: JsonStore = request.app.state.store

    conference = store.get_conference(body.conferenceId)
    if conference is None:
        raise HTTPException(status_code=404, detail="Conference not found.")
    assert_state_access(user, conference["stateId"])

    if len(body.timeSlots) < 1:
        raise HTTPException(status_code=400, detail="At least one time slot is required.")

    slots = []
    for sl in body.timeSlots:
        slot_data = sl.model_dump()
        if body.eventType == "INTERVIEW":
            slot_data["capacity"] = 1
        slot_data["id"] = store.next_id("slot")
        slots.append(slot_data)

    starts_at = body.startsAt or (slots[0]["startsAt"] if slots else conference["startsAt"])
    ends_at = body.endsAt or (slots[-1]["endsAt"] if slots else conference["endsAt"])
    signup_closes_at = body.signupClosesAt or starts_at

    event = {
        "id": store.next_id("event"),
        "conferenceId": body.conferenceId,
        "stateId": conference["stateId"],
        "name": body.name,
        "description": body.description,
        "details": body.details,
        "location": body.location,
        "startsAt": starts_at,
        "endsAt": ends_at,
        "signupClosesAt": signup_closes_at,
        "eventType": body.eventType,
        "participationMode": body.participationMode,
        "maxTeamSize": body.maxTeamSize,
        "category": body.category,
        "timeSlots": slots,
        "status": "OPEN",
        "signups": [],
        "assignments": [],
    }
    store.save_event(event)
    return event


@router.patch("/{event_id}")
async def update_event(event_id: int, body: EventUpdateIn, request: Request, user: dict = Depends(require_role("ADMIN"))):
    store: JsonStore = request.app.state.store
    event = store.get_event(event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Event not found.")
    assert_state_access(user, event["stateId"])

    updates = body.model_dump(exclude_none=True)
    for key, val in updates.items():
        if key != "linkedSessionId":
            event[key] = val

    if "linkedSessionId" in body.model_fields_set:
        old_linked_id = event.get("linkedSessionId")
        if old_linked_id is not None and int(old_linked_id) != event_id:
            old_target = store.get_event(int(old_linked_id))
            if old_target and old_target.get("linkedSessionId") == event_id:
                old_target["linkedSessionId"] = None
                store.save_event(old_target)
        new_linked_id = body.linkedSessionId
        if new_linked_id is None:
            event["linkedSessionId"] = None
        else:
            if int(new_linked_id) == event_id:
                raise HTTPException(status_code=400, detail="Cannot link a event to itself.")
            target = store.get_event(int(new_linked_id))
            if not target:
                raise HTTPException(status_code=404, detail="Linked event not found.")
            if int(target["stateId"]) != int(event["stateId"]):
                raise HTTPException(status_code=400, detail="Linked event must be in the same state.")
            event["linkedSessionId"] = int(new_linked_id)
            target["linkedSessionId"] = event_id
            store.save_event(target)

    store.save_event(event)
    event["description"] = event.get("description", "")
    event["details"] = event.get("details", "")
    return event


@router.patch("/{event_id}/slots/{slot_id}")
async def update_slot(
    event_id: int,
    slot_id: int,
    body: SlotUpdateIn,
    request: Request,
    user: dict = Depends(require_role("ADMIN")),
):
    """Admin-only: update editable fields on one time slot of an existing event."""
    store: JsonStore = request.app.state.store
    event = store.get_event(event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Event not found.")
    assert_state_access(user, event["stateId"])

    slot = next((ts for ts in event.get("timeSlots", []) if ts["id"] == slot_id), None)
    if slot is None:
        raise HTTPException(status_code=404, detail="Time slot not found.")

    updates = body.model_dump(exclude_none=True)
    for key, val in updates.items():
        slot[key] = val
    store.save_event(event)
    return {**slot}


@router.patch("/{event_id}/close")
async def close_event(event_id: int, request: Request, user: dict = Depends(require_role("ADMIN"))):
    store: JsonStore = request.app.state.store
    event = store.get_event(event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Event not found.")
    assert_state_access(user, event["stateId"])

    event["status"] = "CLOSED"
    store.save_event(event)
    return event


@router.delete("/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_event(event_id: int, request: Request, user: dict = Depends(require_role("ADMIN"))):
    store: JsonStore = request.app.state.store
    event = store.get_event(event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Event not found.")
    assert_state_access(user, event["stateId"])

    store.delete_event(event_id)
