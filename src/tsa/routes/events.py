from __future__ import annotations
import csv
import io
from typing import Any, Dict, List, Literal, Optional
from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, Response, UploadFile
from pydantic import BaseModel, Field, ValidationError
from tsa.auth import require_auth, require_role, is_super_admin, assert_state_access
from tsa.services.notifications import format_csv_dt, normalize_dt_iso
from tsa.store import JsonStore, utc_now_iso
from tsa.utils.csv_export import to_csv

router = APIRouter(prefix="/api/events", tags=["events"])


class EventCreateIn(BaseModel):
    stateId: Optional[int] = None
    name: str = Field(..., min_length=1)
    level: Literal["STATE", "REGIONAL", "CHAPTER", "NATIONAL"] = "STATE"
    description: str = ""
    details: str = ""
    location: str = ""
    startsAt: str
    endsAt: str
    category: Literal["PUBLIC", "RESTRICTED"] = "PUBLIC"


class EventUpdateIn(BaseModel):
    name: Optional[str] = None
    level: Optional[Literal["STATE", "REGIONAL", "CHAPTER", "NATIONAL"]] = None
    description: Optional[str] = None
    details: Optional[str] = None
    location: Optional[str] = None
    startsAt: Optional[str] = None
    endsAt: Optional[str] = None
    category: Optional[Literal["PUBLIC", "RESTRICTED"]] = None


def _allowed_org_event_ids(store: JsonStore, user: Dict[str, Any]) -> Optional[set[int]]:
    if user.get("role") == "ADMIN":
        return None
    db_user = store.get_user(user["sub"])
    org_id = (db_user or {}).get("organizationId") or user.get("organizationId")
    if org_id is None:
        return None
    org = store.get_organization(org_id)
    return set(org.get("allowedEventIds", [])) if org else set()


# Columns whose non-empty value makes an import row carry session/slot data
# (participationMode is applied only when a session is created, never a trigger)
SESSION_TRIGGER_COLUMNS = (
    "sessionTitle", "sessionType", "room",
    "slotStartsAt", "slotEndsAt", "competitorCapacity", "judgeSlots",
)


def _apply_imported_session(store: JsonStore, event: Dict[str, Any], parsed: Dict[str, Any]) -> None:
    """Apply an import row's session/slot columns to a just-saved event.

    With no sessions on the event, create one session carrying a single time
    slot built from the row, falling back to the event's startsAt/endsAt for
    the slot times, competitorCapacity 10, judgeSlots 2, sessionType
    "COMPETITION" and participationMode "INDIVIDUAL". With existing sessions,
    overwrite the time slots of the session matching `sessionTitle` (or the
    first session) with the row's judgeSlots/competitorCapacity/room values.
    """
    sessions = store.list_sessions(state_id=event["stateId"], event_id=event["id"])
    if not sessions:
        slot_starts = parsed["slotStarts"] or event.get("startsAt") or ""
        slot_ends = parsed["slotEnds"] or event.get("endsAt") or ""
        session = {
            "id": store.next_id("session"),
            "eventId": event["id"],
            "stateId": event["stateId"],
            "name": parsed["sessionTitle"] or f"{event.get('name', '')} Session",
            "description": "",
            "details": "",
            "location": "",
            "startsAt": slot_starts,
            "endsAt": slot_ends,
            "signupClosesAt": slot_starts,
            "sessionType": parsed["sessionType"] or "COMPETITION",
            "participationMode": parsed["participationMode"] or "INDIVIDUAL",
            "maxTeamSize": 4,
            "category": event.get("category") or "PUBLIC",
            "timeSlots": [
                {
                    "id": store.next_id("slot"),
                    "startsAt": slot_starts,
                    "endsAt": slot_ends,
                    "capacity": 10 if parsed["competitorCapacity"] is None else parsed["competitorCapacity"],
                    "room": parsed["room"],
                    "judgeCapacity": 2 if parsed["judgeSlots"] is None else parsed["judgeSlots"],
                }
            ],
            "status": "OPEN",
            "signups": [],
            "assignments": [],
        }
        store.save_session(session)
        return

    target = sessions[0]
    if parsed["sessionTitle"]:
        target = next((s for s in sessions if s.get("name") == parsed["sessionTitle"]), target)
    changed = False
    for slot in target.get("timeSlots") or []:
        if parsed["judgeSlots"] is not None:
            slot["judgeCapacity"] = parsed["judgeSlots"]
            changed = True
        if parsed["competitorCapacity"] is not None:
            slot["capacity"] = parsed["competitorCapacity"]
            changed = True
        if parsed["room"]:
            slot["room"] = parsed["room"]
            changed = True
    if changed:
        store.save_session(target)


@router.get("", response_model=List[Dict[str, Any]])
async def list_events(
    request: Request,
    user: Dict[str, Any] = Depends(require_auth),
    stateId: Optional[int] = Query(None),
    level: Optional[str] = Query(None)
):
    store: JsonStore = request.app.state.store

    if not is_super_admin(user) and user.get("stateId") is not None:
        if stateId is not None and stateId != user["stateId"]:
            raise HTTPException(403, "Access denied: resource belongs to another state")
        effective_state_id = user["stateId"]
    else:
        effective_state_id = stateId

    events = store.list_events(state_id=effective_state_id)
    if level:
        events = [e for e in events if e.get("level") == level]

    if user.get("role") != "ADMIN":
        events = [e for e in events if (e.get("category") or "PUBLIC") == "PUBLIC"]
    allowed_ids = _allowed_org_event_ids(store, user)
    if allowed_ids is not None:
        events = [e for e in events if e["id"] in allowed_ids]
    for event in events:
        event["category"] = event.get("category") or "PUBLIC"
        event["description"] = event.get("description", "")
        event["details"] = event.get("details", "")

    states = {s["id"]: s["name"] for s in store.list_states()}
    for event in events:
        event["stateName"] = states.get(event["stateId"], "Unknown")
        event["sessionCount"] = len(store.list_sessions(state_id=event["stateId"], event_id=event["id"]))

    return events


@router.get("/public", response_model=List[Dict[str, Any]])
async def list_public_events(
    request: Request,
    stateId: Optional[int] = Query(None),
    level: Optional[str] = Query(None),
    orgToken: Optional[str] = Query(None)
):
    store: JsonStore = request.app.state.store

    events = store.list_events(state_id=stateId)
    if level:
        events = [e for e in events if e.get("level") == level]

    events = [e for e in events if (e.get("category") or "PUBLIC") == "PUBLIC"]

    if orgToken and orgToken.strip():
        org = store.find_organization_by_token(orgToken.strip())
        if not org:
            raise HTTPException(404, "Invalid organization link")
        allowed_ids = set(org.get("allowedEventIds", []))
        events = [e for e in events if e.get("stateId") == org["stateId"] and e["id"] in allowed_ids]

    states = {s["id"]: s["name"] for s in store.list_states()}
    public_events = []
    for event in events:
        public_events.append({
            "id": event["id"],
            "stateId": event.get("stateId"),
            "stateName": states.get(event.get("stateId"), "Unknown"),
            "name": event.get("name", ""),
            "level": event.get("level", ""),
            "description": event.get("description", ""),
            "details": event.get("details", ""),
            "location": event.get("location", ""),
            "startsAt": event.get("startsAt"),
            "endsAt": event.get("endsAt"),
            "category": event.get("category") or "PUBLIC",
            "sessionCount": len(store.list_sessions(state_id=event.get("stateId"), event_id=event["id"])),
        })

    return public_events


@router.get("/export.csv")
async def export_events_csv(
    request: Request,
    user: Dict[str, Any] = Depends(require_role("ADMIN")),
    stateId: Optional[int] = Query(None)
) -> Response:
    store: JsonStore = request.app.state.store

    if is_super_admin(user):
        effective_state_id = stateId
    else:
        if stateId is not None and stateId != user["stateId"]:
            raise HTTPException(403, "Access denied: resource belongs to another state")
        effective_state_id = user["stateId"]

    events = store.list_events(state_id=effective_state_id)
    headers = [
        "name", "level", "description", "details", "location",
        "startsAt", "endsAt", "category", "stateId", "judgeSlots",
        "sessionTitle", "sessionType", "participationMode",
        "room", "slotStartsAt", "slotEndsAt", "competitorCapacity",
    ]
    rows = []
    for event in events:
        sessions = store.list_sessions(state_id=event["stateId"], event_id=event["id"])
        judge_slots = sum(
            int(slot.get("judgeCapacity", 2))
            for session in sessions
            for slot in session.get("timeSlots", [])
        )
        # Session/slot columns describe the event's first session and its
        # first time slot; blank when the event has no sessions yet
        first_session = sessions[0] if sessions else {}
        first_slot = (first_session.get("timeSlots") or [{}])[0]
        rows.append([
            event.get("name", ""),
            event.get("level", ""),
            event.get("description", ""),
            event.get("details", ""),
            event.get("location", ""),
            format_csv_dt(event.get("startsAt", "")),
            format_csv_dt(event.get("endsAt", "")),
            event.get("category") or "PUBLIC",
            event.get("stateId"),
            judge_slots,
            first_session.get("name", ""),
            first_session.get("sessionType", ""),
            first_session.get("participationMode", ""),
            first_slot.get("room", ""),
            format_csv_dt(first_slot.get("startsAt", "")),
            format_csv_dt(first_slot.get("endsAt", "")),
            first_slot.get("capacity", ""),
        ])

    return Response(
        content=to_csv(headers, rows),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="events.csv"'}
    )


@router.post("/import", response_model=Dict[str, Any])
async def import_events_csv(
    request: Request,
    file: UploadFile = File(...),
    stateId: Optional[int] = Query(None),
    user: Dict[str, Any] = Depends(require_role("ADMIN"))
) -> Dict[str, Any]:
    """Import events from an uploaded CSV file (UTF-8, BOM tolerated).

    Rows are matched against existing events by `name` + `stateId`: a match
    updates the event's fields (non-blank cells only). Unmatched rows are
    created. Blank `level` defaults to "STATE" and blank `category` to
    "PUBLIC". `stateId` comes from the row if present, else the query param,
    else the caller's state. Row numbers in `errors` are 1-based CSV line
    numbers (the header line is row 1). Datetime cells (`startsAt`, `endsAt`,
    `slotStartsAt`, `slotEndsAt`) accept ISO-8601 or human-readable formats
    (e.g. "2027-04-15 09:00", "Apr 15, 2027 9:00 AM") and are normalized to
    ISO-8601 on save; a non-blank unparseable value rejects the row.

    The optional session/slot columns (`sessionTitle`, `sessionType`,
    `participationMode`, `room`, `slotStartsAt`, `slotEndsAt`,
    `competitorCapacity`, `judgeSlots`) are applied after the event is created
    or updated: when any of them except `participationMode` is non-empty and
    the event has no sessions, one session with a single time slot is created
    (blank cells fall back to the event's times, competitorCapacity 10,
    judgeSlots 2, sessionType "COMPETITION", participationMode "INDIVIDUAL",
    session title "<event name> Session"). When the event already has
    sessions, the session matching `sessionTitle` (or the first session) gets
    its time slots' `judgeCapacity` overwritten from `judgeSlots`, and
    `capacity`/`room` overwritten when those cells are provided.
    """
    store: JsonStore = request.app.state.store

    try:
        text = (await file.read()).decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(400, "CSV file must be UTF-8 encoded")

    created_events: List[Dict[str, Any]] = []
    updated_events: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []
    states = {s["id"]: s["name"] for s in store.list_states()}

    reader = csv.DictReader(io.StringIO(text))
    for line_no, row in enumerate(reader, start=2):
        row_state_id = (row.get("stateId") or "").strip()
        if row_state_id:
            try:
                target_state_id = int(row_state_id)
            except ValueError:
                errors.append({"row": line_no, "error": "stateId must be an integer"})
                continue
        elif stateId is not None:
            target_state_id = stateId
        else:
            target_state_id = user.get("stateId")

        if target_state_id is None:
            errors.append({"row": line_no, "error": "stateId is required"})
            continue

        try:
            assert_state_access(user, target_state_id)
        except HTTPException as exc:
            errors.append({"row": line_no, "error": str(exc.detail)})
            continue

        if not store.get_state(target_state_id):
            errors.append({"row": line_no, "error": "State not found"})
            continue

        name = (row.get("name") or "").strip()
        if not name:
            errors.append({"row": line_no, "error": "name is required"})
            continue

        # Datetime cells accept ISO-8601 or human-readable formats and are
        # normalized to ISO-8601 on save; a non-blank unparseable value
        # rejects the row with a per-field error
        normalized_dts: Dict[str, str] = {}
        invalid_dt_field: Optional[str] = None
        for field in ("startsAt", "endsAt", "slotStartsAt", "slotEndsAt"):
            raw_value = (row.get(field) or "").strip()
            if not raw_value:
                normalized_dts[field] = ""
                continue
            normalized = normalize_dt_iso(raw_value)
            if normalized is None:
                invalid_dt_field = field
                break
            normalized_dts[field] = normalized
        if invalid_dt_field is not None:
            errors.append({
                "row": line_no,
                "error": (
                    f"{invalid_dt_field} must be a valid date/time (ISO-8601 or e.g. "
                    "'2027-04-15 09:00', 'Apr 15, 2027 9:00 AM')"
                ),
            })
            continue

        judge_slots: Optional[int] = None
        judge_slots_raw = (row.get("judgeSlots") or "").strip()
        if judge_slots_raw:
            try:
                parsed_judge_slots = int(judge_slots_raw)
            except ValueError:
                parsed_judge_slots = None
            if parsed_judge_slots is None or parsed_judge_slots < 0:
                errors.append({"row": line_no, "error": "judgeSlots must be a non-negative integer"})
                continue
            judge_slots = parsed_judge_slots

        session_title = (row.get("sessionTitle") or "").strip()
        session_type = (row.get("sessionType") or "").strip()
        participation_mode = (row.get("participationMode") or "").strip()
        room = (row.get("room") or "").strip()
        slot_starts_at = normalized_dts["slotStartsAt"]
        slot_ends_at = normalized_dts["slotEndsAt"]
        competitor_capacity_raw = (row.get("competitorCapacity") or "").strip()

        if session_type and session_type not in ("COMPETITION", "INTERVIEW"):
            errors.append({"row": line_no, "error": "sessionType must be COMPETITION or INTERVIEW"})
            continue
        if participation_mode and participation_mode not in ("INDIVIDUAL", "TEAM", "BOTH"):
            errors.append({"row": line_no, "error": "participationMode must be INDIVIDUAL, TEAM, or BOTH"})
            continue

        competitor_capacity: Optional[int] = None
        if competitor_capacity_raw:
            try:
                competitor_capacity = int(competitor_capacity_raw)
            except ValueError:
                competitor_capacity = None
            if competitor_capacity is None or competitor_capacity < 1:
                errors.append({"row": line_no, "error": "competitorCapacity must be an integer of 1 or more"})
                continue

        session_columns_present = any(
            (row.get(column) or "").strip() for column in SESSION_TRIGGER_COLUMNS
        )
        parsed_session: Dict[str, Any] = {
            "sessionTitle": session_title,
            "sessionType": session_type,
            "participationMode": participation_mode,
            "room": room,
            "slotStarts": slot_starts_at,
            "slotEnds": slot_ends_at,
            "competitorCapacity": competitor_capacity,
            "judgeSlots": judge_slots,
        }

        existing_event = next(
            (e for e in store.list_events(state_id=target_state_id) if e.get("name") == name),
            None,
        )
        if existing_event is not None:
            # Upsert path: apply only the fields the row actually provides
            updates: Dict[str, Any] = {}
            for field in ("level", "location", "category"):
                val = (row.get(field) or "").strip()
                if val:
                    updates[field] = val
            for field in ("startsAt", "endsAt"):
                if normalized_dts[field]:
                    updates[field] = normalized_dts[field]
            for field in ("description", "details"):
                val = row.get(field) or ""
                if val.strip():
                    updates[field] = val
            try:
                update_body = EventUpdateIn(**updates)
            except ValidationError as exc:
                detail = "; ".join(
                    f"{'.'.join(str(part) for part in err['loc'])}: {err['msg']}"
                    for err in exc.errors()
                )
                errors.append({"row": line_no, "error": detail})
                continue

            existing_event.update(update_body.model_dump(exclude_none=True))
            updated_event = store.save_event(existing_event)

            if session_columns_present:
                _apply_imported_session(store, updated_event, parsed_session)

            updated_event["stateName"] = states.get(updated_event["stateId"], "Unknown")
            updated_event["sessionCount"] = len(store.list_sessions(state_id=updated_event["stateId"], event_id=updated_event["id"]))
            updated_event["description"] = updated_event.get("description", "")
            updated_event["details"] = updated_event.get("details", "")
            updated_events.append(updated_event)
            continue

        payload = {
            "name": name,
            "level": (row.get("level") or "").strip() or "STATE",
            "description": row.get("description") or "",
            "details": row.get("details") or "",
            "location": row.get("location") or "",
            "startsAt": normalized_dts["startsAt"],
            "endsAt": normalized_dts["endsAt"],
            "category": (row.get("category") or "").strip() or "PUBLIC"
        }
        try:
            body = EventCreateIn(**payload)
        except ValidationError as exc:
            detail = "; ".join(
                f"{'.'.join(str(part) for part in err['loc'])}: {err['msg']}"
                for err in exc.errors()
            )
            errors.append({"row": line_no, "error": detail})
            continue

        event = {
            "id": store.next_id("event"),
            "stateId": target_state_id,
            "name": body.name,
            "level": body.level,
            "description": body.description,
            "details": body.details,
            "location": body.location,
            "startsAt": body.startsAt,
            "endsAt": body.endsAt,
            "category": body.category,
            "createdAt": utc_now_iso()
        }

        created_event = store.save_event(event)
        if session_columns_present:
            _apply_imported_session(store, event, parsed_session)
        created_event["stateName"] = states.get(created_event["stateId"], "Unknown")
        created_event["sessionCount"] = len(store.list_sessions(state_id=target_state_id, event_id=event["id"]))
        created_events.append(created_event)

    return {
        "created": len(created_events),
        "updated": len(updated_events),
        "errors": errors,
        "events": created_events,
        "updatedEvents": updated_events,
    }


@router.get("/{event_id}", response_model=Dict[str, Any])
async def get_event(
    request: Request,
    event_id: int,
    user: Dict[str, Any] = Depends(require_auth)
):
    store: JsonStore = request.app.state.store

    event = store.get_event(event_id)
    if not event:
        raise HTTPException(404, "Event not found")
    assert_state_access(user, event["stateId"])

    event["category"] = event.get("category") or "PUBLIC"
    event["description"] = event.get("description", "")
    event["details"] = event.get("details", "")
    if user.get("role") != "ADMIN":
        if event["category"] != "PUBLIC":
            raise HTTPException(403, "This event is restricted to administrators")
        allowed_ids = _allowed_org_event_ids(store, user)
        if allowed_ids is not None and event["id"] not in allowed_ids:
            raise HTTPException(403, "Access denied: event is not in your organization's allowed list")

    event["stateName"] = next((s["name"] for s in store.list_states() if s["id"] == event["stateId"]), "Unknown")
    event["sessions"] = [
        {
            "id": s["id"],
            "name": s["name"],
            "sessionType": s["sessionType"],
            "participationMode": s["participationMode"],
            "maxTeamSize": s["maxTeamSize"],
            "status": s["status"],
            "startsAt": s["startsAt"],
            "endsAt": s["endsAt"],
            "signupClosesAt": s.get("signupClosesAt"),
            "location": s.get("location", ""),
            "slotCount": s.get("slotCount", len(s.get("timeSlots", []))),
            "signupCount": s.get("signupCount", len(s.get("signups", []))),
            "description": s.get("description", ""),
            "details": s.get("details", "")
        }
        for s in store.list_sessions(state_id=event["stateId"], event_id=event["id"])
    ]

    return event


@router.post("", status_code=201, response_model=Dict[str, Any])
async def create_event(
    request: Request,
    body: EventCreateIn,
    user: Dict[str, Any] = Depends(require_role("ADMIN"))
):
    store: JsonStore = request.app.state.store

    if is_super_admin(user):
        if body.stateId is None:
            raise HTTPException(400, "Super admin must specify stateId")
        target_state_id = body.stateId
    else:
        if body.stateId is not None and body.stateId != user["stateId"]:
            raise HTTPException(403, "Access denied: resource belongs to another state")
        target_state_id = user["stateId"]

    if not store.get_state(target_state_id):
        raise HTTPException(404, "State not found")

    event = {
        "id": store.next_id("event"),
        "stateId": target_state_id,
        "name": body.name,
        "level": body.level,
        "description": body.description,
        "details": body.details,
        "location": body.location,
        "startsAt": body.startsAt,
        "endsAt": body.endsAt,
        "category": body.category,
        "createdAt": utc_now_iso()
    }

    created_event = store.save_event(event)
    created_event["stateName"] = next((s["name"] for s in store.list_states() if s["id"] == created_event["stateId"]), "Unknown")
    created_event["sessionCount"] = 0

    return created_event


@router.patch("/{event_id}", response_model=Dict[str, Any])
async def update_event(
    request: Request,
    event_id: int,
    body: EventUpdateIn,
    user: Dict[str, Any] = Depends(require_role("ADMIN"))
):
    store: JsonStore = request.app.state.store

    event = store.get_event(event_id)
    if not event:
        raise HTTPException(404, "Event not found")
    assert_state_access(user, event["stateId"])

    update_data = body.model_dump(exclude_unset=True)
    event.update(update_data)
    updated_event = store.save_event(event)

    updated_event["stateName"] = next((s["name"] for s in store.list_states() if s["id"] == updated_event["stateId"]), "Unknown")
    updated_event["sessionCount"] = len(store.list_sessions(state_id=updated_event["stateId"], event_id=updated_event["id"]))
    updated_event["description"] = updated_event.get("description", "")
    updated_event["details"] = updated_event.get("details", "")

    return updated_event


@router.delete("/{event_id}", status_code=204)
async def delete_event(
    request: Request,
    event_id: int,
    user: Dict[str, Any] = Depends(require_role("ADMIN"))
):
    store: JsonStore = request.app.state.store

    event = store.get_event(event_id)
    if not event:
        raise HTTPException(404, "Event not found")
    assert_state_access(user, event["stateId"])

    store.delete_event(event_id)
    return None
