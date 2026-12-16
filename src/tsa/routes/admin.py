from __future__ import annotations
from typing import Any, Dict, List, Optional, Literal
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from tsa.auth import (
    require_auth,
    require_role,
    is_super_admin,
    assert_state_access,
    require_super_admin,
    hash_password,
)
from tsa.config import get_settings
from tsa.store import JsonStore, utc_now_iso
from tsa.services.notifications import (
    DEFAULT_JUDGE_SIGNUP_BODY,
    DEFAULT_JUDGE_SIGNUP_SUBJECT,
    JUDGE_EMAIL_PLACEHOLDERS,
    render_judge_signup_email,
    resolve_judge_email_template,
    send_judge_authorization_decision,
    send_mail,
)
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


class JudgeEmailTemplatePutIn(BaseModel):
    scope: Literal["global", "state"]
    stateId: Optional[int] = None
    subject: str = Field(..., min_length=1, max_length=300)
    body: str = Field(..., min_length=1, max_length=20000)


class JudgeEmailPreviewIn(BaseModel):
    subject: Optional[str] = Field(default=None, max_length=300)
    body: Optional[str] = Field(default=None, max_length=20000)
    stateId: Optional[int] = None


class JudgeEmailTestIn(BaseModel):
    toEmail: Optional[str] = None
    subject: Optional[str] = Field(default=None, max_length=300)
    body: Optional[str] = Field(default=None, max_length=20000)
    stateId: Optional[int] = None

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
    if not is_super_admin(admin) and (target["role"] == "ADMIN" or body.role == "ADMIN"):
        raise HTTPException(403, "Only super admins can grant or modify admin roles")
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


def _sample_judge_slots(store: JsonStore, state_id: Optional[int]) -> list[dict[str, Any]]:
    state_obj = store.get_state(state_id) if state_id is not None else None
    state_name = state_obj["name"] if state_obj else "Sample State"
    return [
        {
            "stateId": state_id,
            "stateName": state_name,
            "eventName": f"{state_name} State Conference",
            "sessionName": "Software Development",
            "startsAt": "2027-04-10T09:00:00Z",
            "endsAt": "2027-04-10T11:30:00Z",
            "room": "Room 204",
            "location": "Main Convention Center",
        },
        {
            "stateId": state_id,
            "stateName": state_name,
            "eventName": f"{state_name} State Conference",
            "sessionName": "Robotics & Automation",
            "startsAt": "2027-04-10T13:00:00Z",
            "endsAt": "2027-04-10T15:00:00Z",
            "room": "Hall B",
            "location": "Main Convention Center",
        },
    ]


@router.get("/email-templates/judge-signup", response_model=Dict[str, Any])
async def get_judge_signup_email_templates(
    request: Request,
    stateId: Optional[int] = Query(None),
    admin: dict = Depends(require_role("ADMIN")),
):
    """Return global and state-scoped judge signup email template configuration."""
    store: JsonStore = request.app.state.store
    if not is_super_admin(admin):
        if stateId is not None and stateId != admin.get("stateId"):
            raise HTTPException(403, "Access denied: resource belongs to another state")
        target_state_id = admin.get("stateId")
    else:
        target_state_id = stateId

    if target_state_id is not None and not store.get_state(target_state_id):
        raise HTTPException(404, "State not found")

    all_templates = store.get_email_templates()
    global_cfg = all_templates.get("global", {}) or {}
    states_cfg = all_templates.get("states", {}) or {}
    effective = resolve_judge_email_template(store, state_id=target_state_id)

    state_overrides: dict[str, dict[str, Any]] = {}
    if is_super_admin(admin):
        for sid_str, cfg in states_cfg.items():
            state_overrides[sid_str] = {
                "subject": cfg.get("judgeSignupSubject", ""),
                "body": cfg.get("judgeSignupBody", ""),
                "updatedAt": cfg.get("updatedAt"),
                "updatedBy": cfg.get("updatedBy"),
            }
    elif target_state_id is not None and str(target_state_id) in states_cfg:
        cfg = states_cfg[str(target_state_id)]
        state_overrides[str(target_state_id)] = {
            "subject": cfg.get("judgeSignupSubject", ""),
            "body": cfg.get("judgeSignupBody", ""),
            "updatedAt": cfg.get("updatedAt"),
            "updatedBy": cfg.get("updatedBy"),
        }

    return {
        "isSuperAdmin": is_super_admin(admin),
        "stateId": target_state_id,
        "smtpConfigured": bool(get_settings().smtp_host),
        "defaults": {
            "subject": DEFAULT_JUDGE_SIGNUP_SUBJECT,
            "body": DEFAULT_JUDGE_SIGNUP_BODY,
        },
        "global": {
            "subject": global_cfg.get("judgeSignupSubject") or DEFAULT_JUDGE_SIGNUP_SUBJECT,
            "body": global_cfg.get("judgeSignupBody") or DEFAULT_JUDGE_SIGNUP_BODY,
            "isCustomized": bool(global_cfg.get("judgeSignupSubject") or global_cfg.get("judgeSignupBody")),
            "updatedAt": global_cfg.get("updatedAt"),
            "updatedBy": global_cfg.get("updatedBy"),
        },
        "stateOverrides": state_overrides,
        "effective": effective,
        "placeholders": JUDGE_EMAIL_PLACEHOLDERS,
    }


@router.put("/email-templates/judge-signup", response_model=Dict[str, Any])
async def update_judge_signup_email_template(
    request: Request,
    body: JudgeEmailTemplatePutIn,
    admin: dict = Depends(require_role("ADMIN")),
):
    """Save the global or state-level judge signup confirmation email template."""
    store: JsonStore = request.app.state.store
    subject = body.subject.strip()
    body_text = body.body.strip()
    if not subject or not body_text:
        raise HTTPException(400, "Subject and body must not be blank")

    if body.scope == "global":
        if not is_super_admin(admin):
            raise HTTPException(403, "Only super admins can update the global email template")
        store.save_global_email_template(subject, body_text, updated_by=admin.get("email", "admin"))
        return await get_judge_signup_email_templates(request=request, stateId=None, admin=admin)

    target_state_id = body.stateId if is_super_admin(admin) else admin.get("stateId")
    if body.stateId is not None:
        assert_state_access(admin, body.stateId)
        target_state_id = body.stateId
    if target_state_id is None:
        raise HTTPException(400, "stateId is required for state-scoped email templates")
    if not store.get_state(target_state_id):
        raise HTTPException(404, "State not found")

    store.save_state_email_template(target_state_id, subject, body_text, updated_by=admin.get("email", "admin"))
    return await get_judge_signup_email_templates(request=request, stateId=target_state_id, admin=admin)


@router.delete("/email-templates/judge-signup/state/{state_id}", status_code=204)
async def reset_state_judge_signup_email_template(
    request: Request,
    state_id: int,
    admin: dict = Depends(require_role("ADMIN")),
):
    """Delete a state-specific email template override so it inherits the global template."""
    store: JsonStore = request.app.state.store
    assert_state_access(admin, state_id)
    if not store.get_state(state_id):
        raise HTTPException(404, "State not found")
    store.delete_state_email_template(state_id)
    return None


@router.post("/email-templates/judge-signup/preview", response_model=Dict[str, Any])
async def preview_judge_signup_email_template(
    request: Request,
    body: JudgeEmailPreviewIn,
    admin: dict = Depends(require_role("ADMIN")),
):
    """Render a sample preview of a judge signup confirmation email."""
    store: JsonStore = request.app.state.store
    target_state_id = body.stateId if body.stateId is not None else admin.get("stateId")
    if body.stateId is not None:
        assert_state_access(admin, body.stateId)

    effective = resolve_judge_email_template(store, state_id=target_state_id)
    subj_tpl = body.subject if (body.subject is not None and body.subject.strip()) else effective["subject"]
    body_tpl = body.body if (body.body is not None and body.body.strip()) else effective["body"]

    rendered_subject, rendered_body = render_judge_signup_email(
        template_subject=subj_tpl,
        template_body=body_tpl,
        judge_name=admin.get("name") or "Alex Judge",
        judge_email=admin.get("email") or "judge@example.org",
        slots=_sample_judge_slots(store, target_state_id),
    )
    return {"subject": rendered_subject, "body": rendered_body}


@router.post("/email-templates/judge-signup/test", response_model=Dict[str, Any])
async def send_test_judge_signup_email(
    request: Request,
    body: JudgeEmailTestIn,
    admin: dict = Depends(require_role("ADMIN")),
):
    """Send a test judge signup confirmation email using the supplied or saved template."""
    store: JsonStore = request.app.state.store
    target_state_id = body.stateId if body.stateId is not None else admin.get("stateId")
    if body.stateId is not None:
        assert_state_access(admin, body.stateId)

    recipient = (body.toEmail or admin.get("email") or "").strip()
    if "@" not in recipient or "." not in recipient.split("@")[-1]:
        raise HTTPException(400, "Invalid recipient email address")

    effective = resolve_judge_email_template(store, state_id=target_state_id)
    subj_tpl = body.subject if (body.subject is not None and body.subject.strip()) else effective["subject"]
    body_tpl = body.body if (body.body is not None and body.body.strip()) else effective["body"]

    rendered_subject, rendered_body = render_judge_signup_email(
        template_subject=subj_tpl,
        template_body=body_tpl,
        judge_name=admin.get("name") or "Alex Judge",
        judge_email=recipient,
        slots=_sample_judge_slots(store, target_state_id),
    )
    delivered = send_mail(recipient, rendered_subject, rendered_body)
    return {
        "ok": True,
        "to": recipient,
        "smtpConfigured": bool(get_settings().smtp_host),
        "delivered": delivered,
        "subject": rendered_subject,
        "body": rendered_body,
    }
