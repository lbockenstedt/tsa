from __future__ import annotations
from typing import Any, Dict, List, Optional, Tuple
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel
from tsa.auth import require_auth, require_role, is_super_admin, assert_state_access
from tsa.store import JsonStore
from tsa.services.assignment import run_assignment
from tsa.services.notifications import send_assignment_notification
from tsa.utils.csv_export import to_csv

router = APIRouter(prefix="/api/sessions", tags=["session-ops"])

def _event_state_names(store: JsonStore, session: dict) -> Tuple[str, str]:
    ev = store.get_event(session["eventId"]) if session.get("eventId") is not None else None
    st = store.get_state(session["stateId"]) if session.get("stateId") is not None else None
    return (ev["name"] if ev else "", st["name"] if st else "")

@router.get("/me/assignments", tags=["session-ops"])
async def get_my_assignments(request: Request, user: Dict[str, Any] = Depends(require_auth)) -> Dict[str, List[Dict[str, Any]]]:
    store: JsonStore = request.app.state.store
    sessions = store.list_sessions(state_id=None if is_super_admin(user) else user.get("stateId"))
    as_competitor = []
    as_judge = []

    for session in sessions:
        for a in session.get("assignments", []):
            session_name, session_type = _event_state_names(store, session)
            time_slot = next((ts for ts in session.get("timeSlots", []) if ts["id"] == a["timeSlotId"]), {})
            enriched_assignment = {
                "id": a["id"],
                "sessionId": session["id"],
                "sessionName": session_name,
                "sessionType": session_type,
                "eventName": session.get("eventName", ""),
                "stateName": session.get("stateName", ""),
                "room": a.get("room", ""),
                "timeSlotId": a["timeSlotId"],
                "timeSlot": f"{time_slot.get('start', '')} - {time_slot.get('end', '')}",
                "status": a.get("status", ""),
                "competitor": a.get("competitorName", ""),
                "judge": a.get("judgeName", ""),
                "signup": a.get("signup", "")
            }
            if a["competitorUserId"] == user["sub"]:
                as_competitor.append(enriched_assignment)
            if a["judgeUserId"] == user["sub"]:
                as_judge.append(enriched_assignment)

    return {"asCompetitor": as_competitor, "asJudge": as_judge}

@router.post("/{session_id}/assignments/run", tags=["session-ops"])
async def run_assignments(request: Request, session_id: int, user: Dict[str, Any] = Depends(require_role("ADMIN"))) -> Dict[str, Any]:
    store: JsonStore = request.app.state.store
    session = store.get_session(session_id)
    if not session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    assert_state_access(user, session.get("stateId"))

    assignments = run_assignment(store, session_id)
    for a in assignments:
        competitor = store.get_user(a["competitorUserId"])
        judge = store.get_user(a["judgeUserId"])
        if competitor:
            send_assignment_notification(competitor["email"], competitor["name"], session["name"], f"Room {a['room']}", store=store)
        if judge:
            send_assignment_notification(judge["email"], judge["name"], session["name"], f"Room {a['room']}", store=store)

    return {"count": len(assignments), "status": "ASSIGNED", "assignments": assignments}

class UpdateAssignmentIn(BaseModel):
    timeSlotId: Optional[int] = None
    room: Optional[str] = None
    judgeUserId: Optional[int] = None
    judgeId: Optional[int] = None

@router.patch("/{session_id}/assignments/{assignment_id}", tags=["session-ops"])
async def update_assignment(request: Request, session_id: int, assignment_id: int, update: UpdateAssignmentIn, user: Dict[str, Any] = Depends(require_role("ADMIN"))) -> Dict[str, Any]:
    store: JsonStore = request.app.state.store
    if not update.model_dump(exclude_none=True):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No valid fields to update")

    session = store.get_session(session_id)
    if not session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    assert_state_access(user, session.get("stateId"))

    assignment = next((a for a in session.get("assignments", []) if a["id"] == assignment_id), None)
    if not assignment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found")

    if update.timeSlotId is not None:
        slot = next((ts for ts in session.get("timeSlots", []) if ts["id"] == update.timeSlotId), None)
        if not slot:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Time slot not found")
        assignment["timeSlotId"] = update.timeSlotId
        if update.room is None:
            assignment["room"] = slot.get("room") or slot.get("name") or "Main"

    if update.room is not None:
        assignment["room"] = update.room

    target_judge_id = update.judgeUserId if update.judgeUserId is not None else update.judgeId
    if target_judge_id is not None:
        judge = store.get_user(target_judge_id)
        if not judge or judge["role"] not in ("JUDGE", "ADMIN"):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid judge user")
        if not is_super_admin(user) and judge.get("stateId") != session.get("stateId"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Judge must be in the same state")
        assignment["judgeUserId"] = target_judge_id

    store.save_session(session)
    return assignment

@router.get("/{session_id}/assignments/export.csv", tags=["session-ops"])
async def export_assignments(request: Request, session_id: int, user: Dict[str, Any] = Depends(require_role("ADMIN"))) -> Response:
    store: JsonStore = request.app.state.store
    session = store.get_session(session_id)
    if not session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    assert_state_access(user, session.get("stateId"))

    event_name, state_name = _event_state_names(store, session)
    headers = ["State", "Event", "Session", "Room", "Slot Start", "Slot End", "Entry Type", "Team Name", "Competitor", "Chapter", "Team Members", "Judge"]
    rows = []

    for a in session.get("assignments", []):
        time_slot = next((ts for ts in session.get("timeSlots", []) if ts["id"] == a["timeSlotId"]), {})
        row = [
            state_name,
            event_name,
            session.get("name", ""),
            a.get("room", ""),
            time_slot.get("start", ""),
            time_slot.get("end", ""),
            a.get("entryType", ""),
            a.get("teamName", ""),
            a.get("competitorName", ""),
            a.get("chapter", ""),
            a.get("teamMembers", ""),
            a.get("judgeName", "")
        ]
        rows.append(row)

    return Response(content=to_csv(headers, rows), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="assignments-session-{session_id}.csv"'})
