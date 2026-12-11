# TSA Organizations Router
from __future__ import annotations

import secrets
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from tsa.auth import require_role, is_super_admin, assert_state_access
from tsa.store import JsonStore, utc_now_iso

router = APIRouter(prefix="/api/organizations", tags=["organizations"])


class OrganizationCreateIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=150)
    stateId: Optional[int] = None
    allowedEventIds: List[int] = Field(default_factory=list)
    allowedSessionIds: Optional[List[int]] = None


class OrganizationUpdateIn(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=150)
    allowedEventIds: Optional[List[int]] = None
    allowedSessionIds: Optional[List[int]] = None
    regenerateToken: bool = False


def _validate_public_event_ids(store: JsonStore, state_id: int, event_ids: List[int]) -> List[int]:
    seen = set()
    deduped: List[int] = []
    for eid in event_ids:
        if eid in seen:
            continue
        seen.add(eid)
        ev = store.get_event(eid)
        if not ev:
            raise HTTPException(status_code=400, detail=f"Event {eid} not found")
        if ev.get("stateId") != state_id:
            raise HTTPException(status_code=400, detail=f"Event {eid} does not belong to state {state_id}")
        if (ev.get("category") or "PUBLIC") != "PUBLIC":
            raise HTTPException(status_code=400, detail="Organizations may only include PUBLIC events")
        deduped.append(eid)
    return deduped


def _validate_public_session_ids(
    store: JsonStore,
    state_id: int,
    allowed_event_ids: List[int],
    session_ids: Optional[List[int]],
) -> Optional[List[int]]:
    if session_ids is None:
        return None
    allowed_event_set = set(allowed_event_ids)
    seen: set[int] = set()
    deduped: List[int] = []
    for sid in session_ids:
        if sid in seen:
            continue
        seen.add(sid)
        sess = store.get_session(sid)
        if not sess:
            raise HTTPException(status_code=400, detail=f"Individual event {sid} not found")
        if sess.get("stateId") != state_id:
            raise HTTPException(status_code=400, detail=f"Individual event {sid} does not belong to state {state_id}")
        if sess.get("eventId") not in allowed_event_set:
            raise HTTPException(status_code=400, detail="All selected events must belong to the organization's selected conferences")
        if (sess.get("category") or "PUBLIC") != "PUBLIC":
            raise HTTPException(status_code=400, detail="Organizations may only include PUBLIC events")
        deduped.append(sid)
    return deduped


def _enrich_org(store: JsonStore, org: dict) -> dict:
    state_id = org.get("stateId")
    state_name = None
    if state_id is not None:
        state = store.get_state(state_id)
        if state:
            state_name = state.get("name")
    allowed_events = []
    for eid in org.get("allowedEventIds", []):
        e = store.get_event(eid)
        if e and (e.get("category") or "PUBLIC") == "PUBLIC":
            allowed_events.append({"id": e["id"], "name": e["name"], "level": e.get("level", "")})
    allowed_event_ids = [e["id"] for e in allowed_events]
    raw_session_ids = org.get("allowedSessionIds")
    if raw_session_ids is not None:
        allowed_event_set = set(allowed_event_ids)
        allowed_sessions = []
        for sid in raw_session_ids:
            s = store.get_session(sid)
            if s and s.get("eventId") in allowed_event_set and (s.get("category") or "PUBLIC") == "PUBLIC":
                allowed_sessions.append({"id": s["id"], "name": s["name"], "eventId": s["eventId"]})
        return {
            "id": org["id"],
            "name": org.get("name"),
            "stateId": state_id,
            "stateName": state_name,
            "token": org.get("token"),
            "sharePath": f"/#/judge/org/{org['token']}",
            "allowedEventIds": allowed_event_ids,
            "allowedEvents": allowed_events,
            "allowedSessionIds": [s["id"] for s in allowed_sessions],
            "allowedSessions": allowed_sessions,
            "createdAt": org.get("createdAt"),
        }
    return {
        "id": org["id"],
        "name": org.get("name"),
        "stateId": state_id,
        "stateName": state_name,
        "token": org.get("token"),
        "sharePath": f"/#/judge/org/{org['token']}",
        "allowedEventIds": allowed_event_ids,
        "allowedEvents": allowed_events,
        "allowedSessionIds": None,
        "allowedSessions": [],
        "createdAt": org.get("createdAt"),
    }


@router.get("/by-token/{token}")
async def get_org_by_token(token: str, request: Request):
    store: JsonStore = request.app.state.store
    org = store.find_organization_by_token(token)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    state_id = org.get("stateId")
    state_name = None
    if state_id is not None:
        state = store.get_state(state_id)
        if state:
            state_name = state.get("name")
    return {
        "id": org["id"],
        "name": org.get("name"),
        "stateId": state_id,
        "stateName": state_name,
        "token": org.get("token"),
        "sharePath": f"/#/judge/org/{org['token']}",
        "allowedEventIds": org.get("allowedEventIds", []),
        "allowedSessionIds": org.get("allowedSessionIds"),
    }


@router.get("")
async def list_organizations(request: Request, user: dict = Depends(require_role("ADMIN"))):
    store: JsonStore = request.app.state.store
    state_id = None if is_super_admin(user) else user.get("stateId")
    orgs = store.list_organizations(state_id)
    return [_enrich_org(store, o) for o in orgs]


@router.post("", status_code=201)
async def create_organization(request: Request, body: OrganizationCreateIn, user: dict = Depends(require_role("ADMIN"))):
    store: JsonStore = request.app.state.store
    if is_super_admin(user):
        if body.stateId is None:
            raise HTTPException(status_code=400, detail="Super admin must specify stateId")
        target_state_id = body.stateId
    else:
        target_state_id = user.get("stateId")

    state = store.get_state(target_state_id)
    if not state:
        raise HTTPException(status_code=404, detail="State not found")

    with store.transaction():
        allowed_ids = _validate_public_event_ids(store, target_state_id, body.allowedEventIds)
        allowed_session_ids = _validate_public_session_ids(store, target_state_id, allowed_ids, body.allowedSessionIds)
        token = secrets.token_urlsafe(16)
        org = {
            "id": store.next_id("organization"),
            "name": body.name.strip(),
            "stateId": target_state_id,
            "token": token,
            "allowedEventIds": allowed_ids,
            "allowedSessionIds": allowed_session_ids,
            "createdAt": utc_now_iso(),
        }
        store.save_organization(org)
    return _enrich_org(store, org)


@router.patch("/{org_id}")
async def update_organization(org_id: int, request: Request, body: OrganizationUpdateIn, user: dict = Depends(require_role("ADMIN"))):
    store: JsonStore = request.app.state.store
    with store.transaction():
        org = store.get_organization(org_id)
        if not org:
            raise HTTPException(status_code=404, detail="Organization not found")
        assert_state_access(user, org["stateId"])

        if body.name is not None:
            org["name"] = body.name.strip()
        if body.allowedEventIds is not None:
            org["allowedEventIds"] = _validate_public_event_ids(store, org["stateId"], body.allowedEventIds)
        if body.allowedSessionIds is not None:
            org["allowedSessionIds"] = _validate_public_session_ids(store, org["stateId"], org.get("allowedEventIds", []), body.allowedSessionIds)
        elif body.allowedEventIds is not None and org.get("allowedSessionIds") is not None:
            allowed_ev_set = set(org["allowedEventIds"])
            org["allowedSessionIds"] = [sid for sid in org["allowedSessionIds"] if (store.get_session(sid) or {}).get("eventId") in allowed_ev_set]
        if body.regenerateToken:
            org["token"] = secrets.token_urlsafe(16)

        store.save_organization(org)
    return _enrich_org(store, org)


@router.delete("/{org_id}", status_code=204)
async def delete_organization(org_id: int, request: Request, user: dict = Depends(require_role("ADMIN"))):
    store: JsonStore = request.app.state.store
    org = store.get_organization(org_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    assert_state_access(user, org["stateId"])
    with store.transaction():
        store.delete_organization(org_id)
