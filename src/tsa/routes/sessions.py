from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field

from tsa.auth import assert_state_access, require_auth, is_super_admin, require_role
from tsa.store import JsonStore

router = APIRouter(prefix="/api/sessions", tags=["sessions"])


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
    location: str = ""
    startsAt: Optional[str] = None
    endsAt: Optional[str] = None
    signupClosesAt: Optional[str] = None
    sessionType: Literal["COMPETITION", "INTERVIEW"] = "COMPETITION"
    participationMode: Literal["INDIVIDUAL", "TEAM", "BOTH"] = "BOTH"
    maxTeamSize: int = Field(default=4, ge=1, le=20)
    timeSlots: list[TimeSlotIn]


class SessionUpdateIn(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    location: Optional[str] = None
    startsAt: Optional[str] = None
    endsAt: Optional[str] = None
    signupClosesAt: Optional[str] = None
    sessionType: Optional[Literal["COMPETITION", "INTERVIEW"]] = None
    participationMode: Optional[Literal["INDIVIDUAL", "TEAM", "BOTH"]] = None
    maxTeamSize: Optional[int] = Field(default=None, ge=1, le=20)
    status: Optional[Literal["OPEN", "CLOSED", "ASSIGNED"]] = None


# ── Helpers ───────────────────────────────────────────────────────────────

def _enrich_slots(session: dict) -> list[dict]:
    enriched_slots = []
    for slot in session.get("timeSlots", []):
        sid = slot["id"]
        comp_cap = 1 if session.get("sessionType") == "INTERVIEW" else int(slot.get("capacity", 1))
        judge_cap = int(slot.get("judgeCapacity", 2))
        comp_taken = sum(1 for su in session.get("signups", []) if su.get("role") == "COMPETITOR" and su.get("timeSlotId") == sid)
        judge_taken = sum(1 for su in session.get("signups", []) if su.get("role") == "JUDGE" and su.get("timeSlotId") == sid)
        enriched_slots.append({
            **slot,
            "capacity": comp_cap,
            "judgeCapacity": judge_cap,
            "competitorTaken": comp_taken,
            "competitorRemaining": max(0, comp_cap - comp_taken),
            "judgeTaken": judge_taken,
            "judgeRemaining": max(0, judge_cap - judge_taken)
        })
    return enriched_slots


def _enrich_summary(session: dict, events: list, states: list) -> dict:
    ev = next((e for e in events if e["id"] == session.get("eventId")), {})
    st = next((s for s in states if s["id"] == session.get("stateId")), {})
    enriched_slots = _enrich_slots(session)
    return {
        **session,
        "eventName": ev.get("name", ""),
        "eventLevel": ev.get("level", ""),
        "stateName": st.get("name", ""),
        "signupCount": len(session.get("signups", [])),
        "slotCount": len(session.get("timeSlots", [])),
        "timeSlots": enriched_slots,
        "availableJudgeSlots": [sl for sl in enriched_slots if sl["judgeRemaining"] > 0],
        "openJudgeSlots": sum(sl["judgeRemaining"] for sl in enriched_slots),
        "availableCompetitorSlots": [sl for sl in enriched_slots if sl["competitorRemaining"] > 0],
    }


# ── Routes ────────────────────────────────────────────────────────────────

@router.get("")
async def list_sessions(
    request: Request,
    stateId: Optional[int] = Query(None),
    eventId: Optional[int] = Query(None),
    sessionType: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    onlyOpenJudgeSlots: bool = Query(False),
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
    states = store.list_states()
    enriched = [_enrich_summary(s, events, states) for s in sessions]

    if q:
        q_low = q.strip().lower()
        enriched = [s for s in enriched if any(q_low in str(s.get(k) or "").lower() for k in ("name", "description", "location", "eventName", "stateName"))]

    if onlyOpenJudgeSlots:
        enriched = [s for s in enriched if s.get("status") == "OPEN" and s.get("openJudgeSlots", 0) > 0]

    return enriched


@router.get("/{session_id}")
async def get_session(session_id: int, request: Request, user: dict = Depends(require_auth)):
    store: JsonStore = request.app.state.store
    session = store.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found.")

    assert_state_access(user, session["stateId"])

    events = store.list_events()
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
        enriched_signups.append({**su, "user": {"id": u.get("id"), "name": u.get("name"), "email": u.get("email")}, "timeSlot": slot})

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
        "location": body.location,
        "startsAt": starts_at,
        "endsAt": ends_at,
        "signupClosesAt": signup_closes_at,
        "sessionType": body.sessionType,
        "participationMode": body.participationMode,
        "maxTeamSize": body.maxTeamSize,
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
        session[key] = val
    store.save_session(session)
    return session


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
