from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Literal, Optional, List
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator, model_validator
from tsa.store import JsonStore, utc_now_iso
from tsa.auth import require_auth, require_role, is_super_admin, assert_state_access, set_session_cookie
from tsa.services.notifications import send_signup_confirmation, send_judge_approval_request, send_judge_authorization_decision
from tsa.routes.sessions import active_judge_holds
from tsa.utils.csv_export import to_csv

router = APIRouter(prefix="/api/sessions", tags=["signups"])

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


@router.get("/me/signups")
async def get_my_signups(request: Request, user: dict = Depends(require_auth)):
    store: JsonStore = request.app.state.store
    sessions = store.list_sessions(state_id=None if is_super_admin(user) else user.get("stateId"))
    events_by_id = {e["id"]: e for e in store.list_events()}
    states_by_id = {s["id"]: s for s in store.list_states()}
    signups = []
    for session in sessions:
        for signup in session.get("signups", []):
            if signup["userId"] == user["sub"]:
                signups.append({
                    **signup,
                    "session": {
                        "id": session["id"],
                        "name": session["name"],
                        "sessionType": session.get("sessionType"),
                        "status": session.get("status")
                    },
                    "eventName": events_by_id.get(session["eventId"], {}).get("name", ""),
                    "stateName": states_by_id.get(session["stateId"], {}).get("name", ""),
                    "timeSlot": next((ts for ts in session.get("timeSlots", []) if ts["id"] == signup.get("timeSlotId")), None)
                })
    signups.sort(key=lambda s: s["createdAt"], reverse=True)
    return signups


@router.post("/{session_id}/signups", status_code=201)
async def create_signup(
    request: Request,
    response: Response,
    session_id: int,
    body: SignupIn,
    user: dict = Depends(require_auth),
):
    store: JsonStore = request.app.state.store
    with store.transaction():
        session = store.get_session(session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")
        assert_state_access(user, session["stateId"])
        event = store.get_event(session["eventId"])
        if (((event or {}).get("category") or "PUBLIC") != "PUBLIC" or (session.get("category") or "PUBLIC") != "PUBLIC") and user.get("role") != "ADMIN":
            raise HTTPException(status_code=403, detail="This event is restricted to administrators")
        db_user = store.get_user(user["sub"])
        cookie_needs_refresh = False
        link_org = None
        if body.orgToken and body.orgToken.strip():
            link_org = store.find_organization_by_token(body.orgToken.strip())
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
            if session["eventId"] not in allowed_ids or (allowed_sess_ids is not None and session["id"] not in allowed_sess_ids):
                raise HTTPException(status_code=403, detail="Access denied: event is not in your organization's allowed list")
        if session["status"] != "OPEN":
            raise HTTPException(status_code=409, detail="Session is not open")
        if datetime.now(timezone.utc) > datetime.fromisoformat(session["signupClosesAt"].replace("Z", "+00:00")):
            raise HTTPException(status_code=409, detail="Signup period has closed")

        # Duplicate check
        if body.role == "COMPETITOR":
            if any(s["userId"] == user["sub"] and s["role"] == "COMPETITOR" for s in session.get("signups", [])):
                raise HTTPException(status_code=409, detail="Duplicate signup")
        elif body.role == "JUDGE":
            if body.timeSlotId is None:
                time_slots = session.get("timeSlots", [])
                if len(time_slots) == 1:
                    body.timeSlotId = time_slots[0]["id"]
                else:
                    raise HTTPException(status_code=400, detail="Please select a time slot to judge")
            resolved_slot_id = body.timeSlotId
            if any(s["userId"] == user["sub"] and s["role"] == "JUDGE" and s.get("timeSlotId") == resolved_slot_id for s in session.get("signups", [])):
                raise HTTPException(status_code=409, detail="Duplicate signup")

            # Time slot validation and judge capacity check
            slot = next((ts for ts in session.get("timeSlots", []) if ts["id"] == resolved_slot_id), None)
            if not slot:
                raise HTTPException(status_code=400, detail="Invalid time slot")
            judge_cap = int(slot.get("judgeCapacity", 2))
            judge_taken = sum(1 for s in session.get("signups", []) if s["role"] == "JUDGE" and s.get("timeSlotId") == resolved_slot_id)
            holds = active_judge_holds(session)
            other_holds = sum(1 for h in holds if h.get("timeSlotId") == resolved_slot_id and (not body.holdToken or h.get("holdToken") != body.holdToken))
            if judge_taken + other_holds >= judge_cap:
                detail = (
                    "This last judge slot is currently held by another volunteer"
                    if judge_taken < judge_cap and other_holds > 0
                    else "No judge slots remaining for that time window"
                )
                raise HTTPException(status_code=409, detail=detail)

        approved = False

        if body.role == "COMPETITOR":
            if session.get("participationMode") == "INDIVIDUAL" and body.isTeam:
                raise HTTPException(status_code=400, detail="Individual participants cannot sign up as a team")
            if session.get("participationMode") == "TEAM" and not body.isTeam:
                raise HTTPException(status_code=400, detail="Team participants must sign up as a team")
            if body.isTeam:
                members = [m.strip() for m in (body.teamMembers or []) if m.strip()]
                if len(members) > session.get("maxTeamSize", 4):
                    raise HTTPException(status_code=400, detail="Too many team members")
            if body.timeSlotId is None:
                raise HTTPException(status_code=400, detail="Time slot must be provided")
            slot = next((ts for ts in session["timeSlots"] if ts["id"] == body.timeSlotId), None)
            if not slot:
                raise HTTPException(status_code=400, detail="Invalid time slot")
            cap = 1 if session.get("sessionType") == "INTERVIEW" else int(slot["capacity"])
            taken = sum(
                1 for s in session.get("signups", [])
                if s["role"] == "COMPETITOR" and s["timeSlotId"] == body.timeSlotId and s["approved"]
            )
            if taken >= cap:
                detail = (
                    "That interview time slot is already booked"
                    if session.get("sessionType") == "INTERVIEW"
                    else "That time slot is full"
                )
                raise HTTPException(status_code=409, detail=detail)
            approved = True

        if body.role == "JUDGE":
            approved = True
            if db_user["role"] != "ADMIN":
                if db_user.get("role") != "JUDGE":
                    db_user["role"] = "JUDGE"
                    cookie_needs_refresh = True
                db_user["judgeRequested"] = False
                if db_user.get("stateId") is None:
                    db_user["stateId"] = session["stateId"]
                    cookie_needs_refresh = True
                if body.phone and db_user.get("phone") != body.phone:
                    db_user["phone"] = body.phone
                store.save_user(db_user)

        effective_chapter = body.chapter or (user_org["name"] if user_org else (link_org["name"] if link_org else db_user.get("chapter")))
        signup_id = store.next_id("signup")
        signup = {
            "id": signup_id,
            "sessionId": session_id,
            "userId": user["sub"],
            "role": body.role,
            "approved": approved,
            "timeSlotId": body.timeSlotId,
            "isTeam": body.isTeam,
            "teamName": body.teamName,
            "teamMembers": body.teamMembers,
            "chapter": effective_chapter,
            "organizationId": user_org["id"] if user_org else (link_org["id"] if link_org else None),
            "phone": body.phone or db_user.get("phone"),
            "createdAt": utc_now_iso(),
        }
        session["signups"] = session.get("signups", []) + [signup]
        if body.role == "JUDGE":
            session["judgeSlotHolds"] = [
                h for h in holds
                if not (h.get("timeSlotId") == resolved_slot_id and body.holdToken and h.get("holdToken") == body.holdToken)
            ]
        store.save_session(session)
        send_signup_confirmation(db_user["email"], db_user["name"], session["name"], body.role)
        if cookie_needs_refresh:
            set_session_cookie(response, db_user)
        return signup


@router.delete("/{session_id}/signups/{signup_id}", status_code=204)
async def delete_signup(
    request: Request,
    session_id: int,
    signup_id: int,
    user: dict = Depends(require_auth),
):
    store: JsonStore = request.app.state.store
    with store.transaction():
        session = store.get_session(session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")
        assert_state_access(user, session["stateId"])
        if session["status"] != "OPEN":
            raise HTTPException(status_code=409, detail="Session is not open")
        signup = next((s for s in session.get("signups", []) if s["id"] == signup_id), None)
        if not signup:
            raise HTTPException(status_code=404, detail="Signup not found")
        if signup["userId"] != user["sub"] and user["role"] != "ADMIN":
            raise HTTPException(status_code=403, detail="Forbidden")
        session["signups"] = [s for s in session["signups"] if s["id"] != signup_id]
        store.save_session(session)


@router.post("/{session_id}/signups/{signup_id}/approve", status_code=200)
@router.patch("/{session_id}/signups/{signup_id}/approve", status_code=200)
async def approve_signup(
    request: Request,
    session_id: int,
    signup_id: int,
    admin: dict = Depends(require_role("ADMIN")),
):
    store: JsonStore = request.app.state.store
    with store.transaction():
        session = store.get_session(session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")
        assert_state_access(admin, session["stateId"])
        signup = next((s for s in session.get("signups", []) if s["id"] == signup_id), None)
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
        for s in session.get("signups", []):
            if s["userId"] == signup["userId"] and s["role"] == "JUDGE" and not s["approved"]:
                s["approved"] = True
        store.save_session(session)
        send_judge_authorization_decision(db_user["email"], db_user["name"], approved=True)
        return signup


@router.post("/{session_id}/signups/{signup_id}/reject", status_code=204)
@router.patch("/{session_id}/signups/{signup_id}/reject", status_code=204)
async def reject_signup(
    request: Request,
    session_id: int,
    signup_id: int,
    admin: dict = Depends(require_role("ADMIN")),
):
    store: JsonStore = request.app.state.store
    with store.transaction():
        session = store.get_session(session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")
        assert_state_access(admin, session["stateId"])
        signup = next((s for s in session.get("signups", []) if s["id"] == signup_id), None)
        if not signup:
            raise HTTPException(status_code=404, detail="Signup not found")
        if signup["role"] != "JUDGE":
            raise HTTPException(status_code=400, detail="Only judge signups can be rejected")
        session["signups"] = [s for s in session["signups"] if s["id"] != signup_id]
        for a in session.get("assignments", []):
            if a.get("judgeUserId") == signup["userId"] and (signup.get("timeSlotId") is None or a.get("timeSlotId") == signup.get("timeSlotId")):
                a["judgeUserId"] = None
        store.save_session(session)
        db_user = store.get_user(signup["userId"])
        pending_judge_signups = [
            s for s in session.get("signups", [])
            if s["userId"] == signup["userId"] and s["role"] == "JUDGE" and not s["approved"]
        ]
        if not pending_judge_signups:
            db_user["judgeRequested"] = False
            store.save_user(db_user)
        send_judge_authorization_decision(db_user["email"], db_user["name"], approved=False)


@router.get("/{session_id}/signups/export.csv")
async def export_signups(
    request: Request,
    session_id: int,
    admin: dict = Depends(require_role("ADMIN")),
):
    store: JsonStore = request.app.state.store
    session = store.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    assert_state_access(admin, session["stateId"])
    signups = session.get("signups", [])
    users_by_id = {u["id"]: u for u in store.list_users()}
    slots_by_id = {ts["id"]: ts for ts in session.get("timeSlots", [])}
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
        headers={"Content-Disposition": f'attachment; filename="signups-session-{session_id}.csv"'},
    )
