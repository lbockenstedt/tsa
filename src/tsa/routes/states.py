from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, constr
from typing import List, Optional

from tsa.auth import require_auth, require_super_admin, is_super_admin
from tsa.store import JsonStore, utc_now_iso

router = APIRouter(prefix="/api/states", tags=["states"])


class StateIn(BaseModel):
    name: constr(min_length=1, max_length=100)
    code: constr(min_length=2, max_length=10)


class StateUpdateIn(BaseModel):
    name: Optional[str] = None
    code: Optional[str] = None


@router.get("", response_model=List[dict])
async def list_states(request: Request, user: dict = Depends(require_auth)):
    store: JsonStore = request.app.state.store
    if is_super_admin(user) or user.get("stateId") is None:
        states = store.list_states()
        for s in states:
            s["conferenceCount"] = len(store.list_conferences(state_id=s["id"]))
        return states
    else:
        state_id = user.get("stateId")
        if state_id:
            state = store.get_state(state_id)
            if state:
                state["conferenceCount"] = len(store.list_conferences(state_id=state_id))
                return [state]
        return []


@router.post("", status_code=201, response_model=dict)
async def create_state(request: Request, body: StateIn, user: dict = Depends(require_super_admin)):
    store: JsonStore = request.app.state.store
    with store.transaction():
        existing_state = next(
            (s for s in store.list_states() if s["name"].lower() == body.name.lower() or s["code"].lower() == body.code.lower()),
            None,
        )
        if existing_state:
            raise HTTPException(409, "State already exists")
        state = {
            "id": store.next_id("state"),
            "name": body.name.strip(),
            "code": body.code.strip().upper(),
            "createdAt": utc_now_iso(),
        }
        return store.save_state(state)


@router.patch("/{state_id}", response_model=dict)
async def update_state(request: Request, state_id: int, body: StateUpdateIn, user: dict = Depends(require_super_admin)):
    store: JsonStore = request.app.state.store
    state = store.get_state(state_id)
    if not state:
        raise HTTPException(404, "State not found")
    if body.name:
        state["name"] = body.name.strip()
    if body.code:
        state["code"] = body.code.strip().upper()
    return store.save_state(state)


@router.delete("/{state_id}", status_code=204)
async def delete_state(request: Request, state_id: int, user: dict = Depends(require_super_admin)):
    store: JsonStore = request.app.state.store
    if not store.delete_state(state_id):
        raise HTTPException(404, "State not found")
    return None
