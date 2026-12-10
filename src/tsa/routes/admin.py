from __future__ import annotations
from typing import Any, Dict, List, Optional, Literal
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from tsa.auth import (
    require_auth,
    require_role,
    is_super_admin,
    assert_state_access,
    require_super_admin,
    hash_password,
)
from tsa.store import JsonStore, utc_now_iso
from tsa.services.notifications import send_judge_authorization_decision
from tsa.services.updater import get_update_status as fetch_update_status, trigger_update as run_trigger_update
from tsa.services.sample_data import get_sample_data_status, load_sample_data, purge_sample_data
import copy

router = APIRouter(prefix="/api/admin", tags=["admin"])

def _user_summary(u: dict, state_map: dict[int, str]) -> dict:
    return {
        "id": u["id"],
        "email": u["email"],
        "name": u["name"],
        "role": u["role"],
        "stateId": u.get("stateId"),
        "stateName": state_map.get(u.get("stateId")),
        "judgeRequested": u.get("judgeRequested", False),
        "chapter": u.get("chapter"),
        "createdAt": u["createdAt"],
        "hasVaultPassword": bool(u.get("vaultPasswordSecret")),
    }

class AdminCreateUserIn(BaseModel):
    email: str
    name: str
    password: Optional[str] = None
    vaultPasswordSecret: Optional[str] = None
    vaultSecretRef: Optional[str] = None
    role: Literal["ADMIN", "JUDGE", "COMPETITOR", "CHECKIN"] = "COMPETITOR"
    stateId: Optional[int] = None
    chapter: Optional[str] = None

class RoleIn(BaseModel):
    role: Literal["ADMIN", "JUDGE", "COMPETITOR", "CHECKIN"]

class VaultConfigIn(BaseModel):
    provider: Literal["none", "azure", "oci"]
    azure: dict = {}
    oci: dict = {}

class UpdateApplyIn(BaseModel):
    force: bool = False

@router.get("/users", response_model=List[Dict[str, Any]])
async def list_users(
    request: Request,
    stateId: Optional[int] = Query(None),
    pendingJudges: bool = Query(False),
    admin: dict = Depends(require_role("ADMIN")),
):
    store: JsonStore = request.app.state.store
    if not is_super_admin(admin):
        if stateId is not None and stateId != admin["stateId"]:
            raise HTTPException(403, "State access denied")
        effective_state_id = admin["stateId"]
    else:
        effective_state_id = stateId

    users = store.list_users(state_id=effective_state_id, include_super_admins=is_super_admin(admin))
    if pendingJudges:
        users = [u for u in users if u.get("judgeRequested")]
    else:
        users = [u for u in users if not u.get("judgeRequested")]
    users.sort(key=lambda u: (not u.get("judgeRequested"), u["createdAt"]), reverse=True)
    state_map = {s["id"]: s["name"] for s in store.list_states()}
    return [_user_summary(u, state_map) for u in users]

@router.post("/users", status_code=201, response_model=Dict[str, Any])
async def create_user(
    request: Request,
    body: AdminCreateUserIn,
    admin: dict = Depends(require_role("ADMIN")),
):
    store: JsonStore = request.app.state.store
    if not body.password and not (body.vaultPasswordSecret and body.vaultPasswordSecret.startswith("kv:")):
        raise HTTPException(400, "Either password or vaultPasswordSecret must be provided")
    if body.password and len(body.password) < 8:
        raise HTTPException(400, "Password must be at least 8 characters long")
    if store.find_user_by_email(body.email):
        raise HTTPException(409, "Email already registered")
    password_hash = hash_password(body.password) if body.password else ""
    user = {
        "id": store.next_id("user"),
        "email": body.email.strip().lower(),
        "passwordHash": password_hash,
        "name": body.name,
        "role": body.role,
        "stateId": body.stateId,
        "judgeRequested": False,
        "chapter": body.chapter,
        "createdAt": utc_now_iso(),
    }
    vault_ref = body.vaultPasswordSecret or body.vaultSecretRef
    if vault_ref:
        user["vaultPasswordSecret"] = vault_ref
    if not is_super_admin(admin):
        if body.role == "ADMIN":
            raise HTTPException(403, "Only super admins can create admin accounts")
        if body.stateId is not None and body.stateId != admin["stateId"]:
            raise HTTPException(403, "State admins can only create users in their assigned state")
        user["stateId"] = admin["stateId"]
    else:
        if body.stateId is not None:
            state = store.get_state(body.stateId)
            if not state:
                raise HTTPException(400, "State does not exist")
    store.save_user(user)
    state_map = {s["id"]: s["name"] for s in store.list_states()}
    return _user_summary(user, state_map)

@router.post("/users/{user_id}/approve-judge", response_model=Dict[str, Any])
async def approve_judge(
    request: Request,
    user_id: int,
    admin: dict = Depends(require_role("ADMIN")),
):
    store: JsonStore = request.app.state.store
    target = store.get_user(user_id)
    if not target:
        raise HTTPException(404, "User not found")
    assert_state_access(admin, target.get("stateId"))
    if target["role"] == "ADMIN":
        raise HTTPException(403, "Cannot promote an admin to judge")
    target["role"] = "JUDGE"
    target["judgeRequested"] = False
    store.save_user(target)
    send_judge_authorization_decision(target["email"], target["name"], approved=True)
    state_map = {s["id"]: s["name"] for s in store.list_states()}
    return _user_summary(target, state_map)

@router.post("/users/{user_id}/reject-judge", response_model=Dict[str, Any])
async def reject_judge(
    request: Request,
    user_id: int,
    admin: dict = Depends(require_role("ADMIN")),
):
    store: JsonStore = request.app.state.store
    target = store.get_user(user_id)
    if not target:
        raise HTTPException(404, "User not found")
    assert_state_access(admin, target.get("stateId"))
    target["judgeRequested"] = False
    store.save_user(target)
    send_judge_authorization_decision(target["email"], target["name"], approved=False)
    state_map = {s["id"]: s["name"] for s in store.list_states()}
    return _user_summary(target, state_map)

@router.patch("/users/{user_id}/role", response_model=Dict[str, Any])
async def update_user_role(
    request: Request,
    user_id: int,
    body: RoleIn,
    admin: dict = Depends(require_role("ADMIN")),
):
    store: JsonStore = request.app.state.store
    target = store.get_user(user_id)
    if not target:
        raise HTTPException(404, "User not found")
    assert_state_access(admin, target.get("stateId"))
    if target["id"] == admin["id"]:
        raise HTTPException(400, "Cannot modify own role")
    if target["role"] == "ADMIN" and (body.role != "ADMIN" or not is_super_admin(admin)):
        raise HTTPException(403, "State admins cannot modify other admins")
    target["role"] = body.role
    store.save_user(target)
    state_map = {s["id"]: s["name"] for s in store.list_states()}
    return _user_summary(target, state_map)

@router.delete("/users/{user_id}", status_code=204)
async def delete_user(
    request: Request,
    user_id: int,
    admin: dict = Depends(require_role("ADMIN")),
):
    store: JsonStore = request.app.state.store
    target = store.get_user(user_id)
    if not target:
        raise HTTPException(404, "User not found")
    assert_state_access(admin, target.get("stateId"))
    if target["id"] == admin["id"]:
        raise HTTPException(400, "Cannot delete own account")
    if target["role"] == "ADMIN" and not is_super_admin(admin):
        raise HTTPException(403, "State admins cannot delete other admins")
    store.delete_user(user_id)

@router.get("/vault", response_model=Dict[str, Any])
async def get_vault_config(
    request: Request,
    admin: dict = Depends(require_super_admin),
):
    store: JsonStore = request.app.state.store
    config = copy.deepcopy(store.get_vault_config())
    if config.get("azure", {}).get("client_secret"):
        config["azure"]["client_secret"] = "***"
    if config.get("oci", {}).get("private_key_pem"):
        config["oci"]["private_key_pem"] = "***"
    config["activeProvider"] = store.vault.active_provider()
    config["encryptionActive"] = True
    return config

@router.put("/vault", response_model=Dict[str, Any])
async def update_vault_config(
    request: Request,
    body: VaultConfigIn,
    admin: dict = Depends(require_super_admin),
):
    store: JsonStore = request.app.state.store
    current_config = store.get_vault_config()
    if body.provider == "azure":
        if body.azure.get("client_secret") == "***":
            body.azure["client_secret"] = current_config["azure"].get("client_secret")
    if body.provider == "oci":
        if body.oci.get("private_key_pem") == "***":
            body.oci["private_key_pem"] = current_config["oci"].get("private_key_pem")
    store.save_vault_config(body.model_dump())
    return await get_vault_config(request=request, admin=admin)

@router.post("/vault/test", response_model=Dict[str, Any])
async def test_vault_connection(
    request: Request,
    admin: dict = Depends(require_super_admin),
):
    store: JsonStore = request.app.state.store
    return store.vault.test_connection()

@router.get("/update/status", response_model=Dict[str, Any])
async def get_update_status(
    request: Request,
    fetch: bool = False,
    admin: dict = Depends(require_super_admin),
):
    return fetch_update_status(fetch=fetch)

@router.post("/update/apply", response_model=Dict[str, Any])
async def apply_update(
    request: Request,
    body: UpdateApplyIn = UpdateApplyIn(),
    admin: dict = Depends(require_super_admin),
):
    result = run_trigger_update(body.force)
    if not result["ok"]:
        raise HTTPException(500, result["message"])
    return result

@router.post("/update/check", response_model=Dict[str, Any])
async def check_update(
    request: Request,
    admin: dict = Depends(require_super_admin),
):
    return fetch_update_status(fetch=True)

@router.get("/sample-data", response_model=Dict[str, Any])
async def get_sample_data_status_endpoint(
    request: Request,
    admin: dict = Depends(require_super_admin),
):
    store: JsonStore = request.app.state.store
    return get_sample_data_status(store)

@router.post("/sample-data/load", response_model=Dict[str, Any])
async def load_sample_data_endpoint(
    request: Request,
    admin: dict = Depends(require_super_admin),
):
    store: JsonStore = request.app.state.store
    return load_sample_data(store)

@router.post("/sample-data/purge", response_model=Dict[str, Any])
async def purge_sample_data_endpoint(
    request: Request,
    admin: dict = Depends(require_super_admin),
):
    store: JsonStore = request.app.state.store
    return purge_sample_data(store)
