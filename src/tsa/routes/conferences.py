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

router = APIRouter(prefix="/api/conferences", tags=["conferences"])


class ConferenceCreateIn(BaseModel):
    stateId: Optional[int] = None
    name: str = Field(..., min_length=1)
    level: Literal["STATE", "REGIONAL", "CHAPTER", "NATIONAL"] = "STATE"
    description: str = ""
    details: str = ""
    location: str = ""
    startsAt: str
    endsAt: str
    category: Literal["PUBLIC", "RESTRICTED"] = "PUBLIC"


class ConferenceUpdateIn(BaseModel):
    name: Optional[str] = None
    level: Optional[Literal["STATE", "REGIONAL", "CHAPTER", "NATIONAL"]] = None
    description: Optional[str] = None
    details: Optional[str] = None
    location: Optional[str] = None
    startsAt: Optional[str] = None
    endsAt: Optional[str] = None
    category: Optional[Literal["PUBLIC", "RESTRICTED"]] = None


def _allowed_org_conference_ids(store: JsonStore, user: Dict[str, Any]) -> Optional[set[int]]:
    if user.get("role") == "ADMIN":
        return None
    db_user = store.get_user(user["sub"])
    org_id = (db_user or {}).get("organizationId") or user.get("organizationId")
    if org_id is None:
        return None
    org = store.get_organization(org_id)
    return set(org.get("allowedEventIds", [])) if org else set()


# Columns whose non-empty value makes an import row carry event/slot data
# (participationMode is applied only when a event is created, never a trigger)
EVENT_TRIGGER_COLUMNS = (
    "eventTitle", "eventType", "room",
    "slotStartsAt", "slotEndsAt", "competitorCapacity", "judgeSlots",
)


def _apply_imported_event(store: JsonStore, conference: Dict[str, Any], parsed: Dict[str, Any]) -> None:
    """Apply an import row's event/slot columns to a just-saved conference.

    With no events on the conference, create one event carrying a single time
    slot built from the row, falling back to the conference's startsAt/endsAt for
    the slot times, competitorCapacity 10, judgeSlots 2, eventType
    "COMPETITION" and participationMode "INDIVIDUAL". With existing events,
    overwrite the time slots of the event matching `eventTitle` (or the
    first event) with the row's judgeSlots/competitorCapacity/room values.
    """
    events = store.list_events(state_id=conference["stateId"], conference_id=conference["id"])
    if not events:
        slot_starts = parsed["slotStarts"] or conference.get("startsAt") or ""
        slot_ends = parsed["slotEnds"] or conference.get("endsAt") or ""
        event = {
            "id": store.next_id("event"),
            "conferenceId": conference["id"],
            "stateId": conference["stateId"],
            "name": parsed["eventTitle"] or f"{conference.get('name', '')} Event",
            "description": "",
            "details": "",
            "location": "",
            "startsAt": slot_starts,
            "endsAt": slot_ends,
            "signupClosesAt": slot_starts,
            "eventType": parsed["eventType"] or "COMPETITION",
            "participationMode": parsed["participationMode"] or "INDIVIDUAL",
            "maxTeamSize": 4,
            "category": conference.get("category") or "PUBLIC",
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
        store.save_event(event)
        return

    target = events[0]
    if parsed["eventTitle"]:
        target = next((s for s in events if s.get("name") == parsed["eventTitle"]), target)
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
        store.save_event(target)


@router.get("", response_model=List[Dict[str, Any]])
async def list_conferences(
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

    conferences = store.list_conferences(state_id=effective_state_id)
    if level:
        conferences = [e for e in conferences if e.get("level") == level]

    if user.get("role") != "ADMIN":
        conferences = [e for e in conferences if (e.get("category") or "PUBLIC") == "PUBLIC"]
    allowed_ids = _allowed_org_conference_ids(store, user)
    if allowed_ids is not None:
        conferences = [e for e in conferences if e["id"] in allowed_ids]
    for conference in conferences:
        conference["category"] = conference.get("category") or "PUBLIC"
        conference["description"] = conference.get("description", "")
        conference["details"] = conference.get("details", "")

    states = {s["id"]: s["name"] for s in store.list_states()}
    for conference in conferences:
        conference["stateName"] = states.get(conference["stateId"], "Unknown")
        conference["eventCount"] = len(store.list_events(state_id=conference["stateId"], conference_id=conference["id"]))

    return conferences


@router.get("/public", response_model=List[Dict[str, Any]])
async def list_public_conferences(
    request: Request,
    stateId: Optional[int] = Query(None),
    level: Optional[str] = Query(None),
    orgToken: Optional[str] = Query(None)
):
    store: JsonStore = request.app.state.store

    conferences = store.list_conferences(state_id=stateId)
    if level:
        conferences = [e for e in conferences if e.get("level") == level]

    conferences = [e for e in conferences if (e.get("category") or "PUBLIC") == "PUBLIC"]

    if orgToken and orgToken.strip():
        org = store.find_organization_by_token(orgToken.strip())
        if not org:
            raise HTTPException(404, "Invalid organization link")
        allowed_ids = set(org.get("allowedEventIds", []))
        conferences = [e for e in conferences if e.get("stateId") == org["stateId"] and e["id"] in allowed_ids]

    states = {s["id"]: s["name"] for s in store.list_states()}
    public_conferences = []
    for conference in conferences:
        public_conferences.append({
            "id": conference["id"],
            "stateId": conference.get("stateId"),
            "stateName": states.get(conference.get("stateId"), "Unknown"),
            "name": conference.get("name", ""),
            "level": conference.get("level", ""),
            "description": conference.get("description", ""),
            "details": conference.get("details", ""),
            "location": conference.get("location", ""),
            "startsAt": conference.get("startsAt"),
            "endsAt": conference.get("endsAt"),
            "category": conference.get("category") or "PUBLIC",
            "eventCount": len(store.list_events(state_id=conference.get("stateId"), conference_id=conference["id"])),
        })

    return public_conferences


@router.get("/export.csv")
async def export_conferences_csv(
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

    conferences = store.list_conferences(state_id=effective_state_id)
    headers = [
        "name", "level", "description", "details", "location",
        "startsAt", "endsAt", "category", "stateId", "judgeSlots",
        "eventTitle", "eventLevel", "eventType", "participationMode",
        "part", "room", "slotStartsAt", "slotEndsAt", "competitorCapacity",
    ]
    rows = []
    for conference in conferences:
        events = store.list_events(state_id=conference["stateId"], conference_id=conference["id"])
        if not events:
            rows.append([
                conference.get("name", ""),
                conference.get("level", ""),
                conference.get("description", ""),
                conference.get("details", ""),
                conference.get("location", ""),
                format_csv_dt(conference.get("startsAt", "")),
                format_csv_dt(conference.get("endsAt", "")),
                conference.get("category") or "PUBLIC",
                conference.get("stateId"),
                0,
                "", "", "", "", "", "", "", "", "",
            ])
            continue
        for event in events:
            slots = event.get("timeSlots") or [{}]
            for slot in slots:
                rows.append([
                    conference.get("name", ""),
                    conference.get("level", ""),
                    conference.get("description", ""),
                    conference.get("details", ""),
                    conference.get("location", ""),
                    format_csv_dt(conference.get("startsAt", "")),
                    format_csv_dt(conference.get("endsAt", "")),
                    conference.get("category") or "PUBLIC",
                    conference.get("stateId"),
                    int(slot.get("judgeCapacity", 2)) if slot else 0,
                    event.get("name", ""),
                    event.get("level", "HS"),
                    event.get("eventType", ""),
                    event.get("participationMode", ""),
                    slot.get("part", "COMPETITION") if slot else "",
                    slot.get("room", ""),
                    format_csv_dt(slot.get("startsAt", "")),
                    format_csv_dt(slot.get("endsAt", "")),
                    slot.get("capacity", ""),
                ])

    return Response(
        content=to_csv(headers, rows),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="conferences.csv"'}
    )


@router.post("/import", response_model=Dict[str, Any])
async def import_conferences_csv(
    request: Request,
    file: UploadFile = File(...),
    stateId: Optional[int] = Query(None),
    user: Dict[str, Any] = Depends(require_role("ADMIN"))
) -> Dict[str, Any]:
    """Import conferences from an uploaded CSV file (UTF-8, BOM tolerated).

    Rows are matched against existing conferences by `name` + `stateId`: a match
    updates the conference's fields (non-blank cells only). Unmatched rows are
    created. Blank `level` defaults to "STATE" and blank `category` to
    "PUBLIC". `stateId` comes from the row if present, else the query param,
    else the caller's state. Row numbers in `errors` are 1-based CSV line
    numbers (the header line is row 1). Datetime cells (`startsAt`, `endsAt`,
    `slotStartsAt`, `slotEndsAt`) accept ISO-8601 or human-readable formats
    (e.g. "2027-04-15 09:00", "Apr 15, 2027 9:00 AM") and are normalized to
    ISO-8601 on save; a non-blank unparseable value rejects the row.

    The optional event/slot columns (`eventTitle`, `eventType`,
    `participationMode`, `room`, `slotStartsAt`, `slotEndsAt`,
    `competitorCapacity`, `judgeSlots`) are applied after the conference is created
    or updated: when any of them except `participationMode` is non-empty and
    the conference has no events, one event with a single time slot is created
    (blank cells fall back to the conference's times, competitorCapacity 10,
    judgeSlots 2, eventType "COMPETITION", participationMode "INDIVIDUAL",
    event title "<conference name> Event"). When the conference already has
    events, the event matching `eventTitle` (or the first event) gets
    its time slots' `judgeCapacity` overwritten from `judgeSlots`, and
    `capacity`/`room` overwritten when those cells are provided.
    """
    store: JsonStore = request.app.state.store

    try:
        text = (await file.read()).decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(400, "CSV file must be UTF-8 encoded")

    created_conferences: List[Dict[str, Any]] = []
    updated_conferences: List[Dict[str, Any]] = []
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

        event_title = (row.get("eventTitle") or "").strip()
        event_type = (row.get("eventType") or "").strip()
        participation_mode = (row.get("participationMode") or "").strip()
        room = (row.get("room") or "").strip()
        slot_starts_at = normalized_dts["slotStartsAt"]
        slot_ends_at = normalized_dts["slotEndsAt"]
        competitor_capacity_raw = (row.get("competitorCapacity") or "").strip()

        if event_type and event_type not in ("COMPETITION", "INTERVIEW"):
            errors.append({"row": line_no, "error": "eventType must be COMPETITION or INTERVIEW"})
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

        event_columns_present = any(
            (row.get(column) or "").strip() for column in EVENT_TRIGGER_COLUMNS
        )
        parsed_event: Dict[str, Any] = {
            "eventTitle": event_title,
            "eventType": event_type,
            "participationMode": participation_mode,
            "room": room,
            "slotStarts": slot_starts_at,
            "slotEnds": slot_ends_at,
            "competitorCapacity": competitor_capacity,
            "judgeSlots": judge_slots,
        }

        existing_conference = next(
            (e for e in store.list_conferences(state_id=target_state_id) if e.get("name") == name),
            None,
        )
        if existing_conference is not None:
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
                update_body = ConferenceUpdateIn(**updates)
            except ValidationError as exc:
                detail = "; ".join(
                    f"{'.'.join(str(part) for part in err['loc'])}: {err['msg']}"
                    for err in exc.errors()
                )
                errors.append({"row": line_no, "error": detail})
                continue

            existing_conference.update(update_body.model_dump(exclude_none=True))
            updated_conference = store.save_conference(existing_conference)

            if event_columns_present:
                _apply_imported_event(store, updated_conference, parsed_event)

            updated_conference["stateName"] = states.get(updated_conference["stateId"], "Unknown")
            updated_conference["eventCount"] = len(store.list_events(state_id=updated_conference["stateId"], conference_id=updated_conference["id"]))
            updated_conference["description"] = updated_conference.get("description", "")
            updated_conference["details"] = updated_conference.get("details", "")
            updated_conferences.append(updated_conference)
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
            body = ConferenceCreateIn(**payload)
        except ValidationError as exc:
            detail = "; ".join(
                f"{'.'.join(str(part) for part in err['loc'])}: {err['msg']}"
                for err in exc.errors()
            )
            errors.append({"row": line_no, "error": detail})
            continue

        conference = {
            "id": store.next_id("conference"),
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

        created_conference = store.save_conference(conference)
        if event_columns_present:
            _apply_imported_event(store, conference, parsed_event)
        created_conference["stateName"] = states.get(created_conference["stateId"], "Unknown")
        created_conference["eventCount"] = len(store.list_events(state_id=target_state_id, conference_id=conference["id"]))
        created_conferences.append(created_conference)

    return {
        "created": len(created_conferences),
        "updated": len(updated_conferences),
        "errors": errors,
        "conferences": created_conferences,
        "updatedEvents": updated_conferences,
    }


@router.get("/{conference_id}", response_model=Dict[str, Any])
async def get_conference(
    request: Request,
    conference_id: int,
    user: Dict[str, Any] = Depends(require_auth)
):
    store: JsonStore = request.app.state.store

    conference = store.get_conference(conference_id)
    if not conference:
        raise HTTPException(404, "Conference not found")
    assert_state_access(user, conference["stateId"])

    conference["category"] = conference.get("category") or "PUBLIC"
    conference["description"] = conference.get("description", "")
    conference["details"] = conference.get("details", "")
    if user.get("role") != "ADMIN":
        if conference["category"] != "PUBLIC":
            raise HTTPException(403, "This conference is restricted to administrators")
        allowed_ids = _allowed_org_conference_ids(store, user)
        if allowed_ids is not None and conference["id"] not in allowed_ids:
            raise HTTPException(403, "Access denied: conference is not in your organization's allowed list")

    conference["stateName"] = next((s["name"] for s in store.list_states() if s["id"] == conference["stateId"]), "Unknown")
    conference["events"] = [
        {
            "id": s["id"],
            "name": s["name"],
            "eventType": s["eventType"],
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
        for s in store.list_events(state_id=conference["stateId"], conference_id=conference["id"])
    ]

    return conference


@router.post("", status_code=201, response_model=Dict[str, Any])
async def create_conference(
    request: Request,
    body: ConferenceCreateIn,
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

    conference = {
        "id": store.next_id("conference"),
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

    created_conference = store.save_conference(conference)
    created_conference["stateName"] = next((s["name"] for s in store.list_states() if s["id"] == created_conference["stateId"]), "Unknown")
    created_conference["eventCount"] = 0

    return created_conference


@router.patch("/{conference_id}", response_model=Dict[str, Any])
async def update_conference(
    request: Request,
    conference_id: int,
    body: ConferenceUpdateIn,
    user: Dict[str, Any] = Depends(require_role("ADMIN"))
):
    store: JsonStore = request.app.state.store

    conference = store.get_conference(conference_id)
    if not conference:
        raise HTTPException(404, "Conference not found")
    assert_state_access(user, conference["stateId"])

    update_data = body.model_dump(exclude_unset=True)
    conference.update(update_data)
    updated_conference = store.save_conference(conference)

    updated_conference["stateName"] = next((s["name"] for s in store.list_states() if s["id"] == updated_conference["stateId"]), "Unknown")
    updated_conference["eventCount"] = len(store.list_events(state_id=updated_conference["stateId"], conference_id=updated_conference["id"]))
    updated_conference["description"] = updated_conference.get("description", "")
    updated_conference["details"] = updated_conference.get("details", "")

    return updated_conference


@router.delete("/{conference_id}", status_code=204)
async def delete_conference(
    request: Request,
    conference_id: int,
    user: Dict[str, Any] = Depends(require_role("ADMIN"))
):
    store: JsonStore = request.app.state.store

    conference = store.get_conference(conference_id)
    if not conference:
        raise HTTPException(404, "Conference not found")
    assert_state_access(user, conference["stateId"])

    store.delete_conference(conference_id)
    return None
