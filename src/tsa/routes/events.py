from __future__ import annotations
from typing import Any, Dict, List, Literal, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from tsa.auth import require_auth, require_role, is_super_admin, assert_state_access
from tsa.store import JsonStore, utc_now_iso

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
