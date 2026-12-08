from __future__ import annotations
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, Field, field_validator
from tsa.auth import (
    get_current_user,
    require_auth,
    require_role,
    set_session_cookie,
    verify_password,
    hash_password,
    is_super_admin,
    require_super_admin,
    assert_state_access,
    SESSION_COOKIE
)
from tsa.store import JsonStore, utc_now_iso
from tsa.services.notifications import send_judge_approval_request
from tsa.config import get_settings
import hmac

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _public_user(u: dict, state_name: str | None = None) -> dict:
    return {
        "id": u["id"],
        "sub": u["id"],
        "email": u["email"],
        "name": u["name"],
        "role": u["role"],
        "stateId": u.get("stateId"),
        "stateName": state_name,
        "isSuperAdmin": u["role"] == "ADMIN" and u.get("stateId") is None,
        "judgeRequested": bool(u.get("judgeRequested", False)),
        "chapter": u.get("chapter")
    }


class RegisterIn(BaseModel):
    email: str
    password: str = Field(..., min_length=8)
    name: str = Field(..., min_length=1)
    requestJudge: bool = False
    chapter: str | None = None
    stateId: int | None = None
    role: str | None = None

    @field_validator('email')
    @classmethod
    def email_must_contain_at_and_dot(cls, v: str) -> str:
        if "@" not in v or "." not in v.split("@")[1]:
            raise ValueError("Invalid email format")
        return v


class LoginIn(BaseModel):
    email: str
    password: str


@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register(request: Request, response: Response, body: RegisterIn):
    store: JsonStore = request.app.state.store
    email = body.email.strip().lower()
    with store.transaction():
        existing_user = store.find_user_by_email(email)
        if existing_user:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="User already exists")
        if body.stateId is not None:
            state = store.get_state(body.stateId)
            if not state:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid state")
        judge_requested = bool(body.requestJudge or body.role == "JUDGE")
        user = {
            "id": store.next_id("user"),
            "email": email,
            "passwordHash": hash_password(body.password),
            "name": body.name,
            "role": "COMPETITOR",
            "stateId": body.stateId,
            "judgeRequested": judge_requested,
            "chapter": (body.chapter or "").strip() or None,
            "createdAt": utc_now_iso()
        }
        store.save_user(user)
        if judge_requested:
            admin_emails = store.get_admin_emails(body.stateId)
            send_judge_approval_request(admin_emails, user["name"], user["email"])
    set_session_cookie(response, user)
    state_name = store.get_state(user["stateId"])["name"] if user.get("stateId") else None
    return _public_user(user, state_name)


@router.post("/login")
async def login(request: Request, response: Response, body: LoginIn):
    store: JsonStore = request.app.state.store
    email = body.email.strip().lower()
    user = store.find_user_by_email(email)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")
    if user.get("vaultPasswordSecret") and store.vault.active_provider() != "none":
        vault_pw = store.vault.resolve_ref(user["vaultPasswordSecret"])
        if not hmac.compare_digest(body.password, vault_pw):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")
    elif not verify_password(body.password, user.get("passwordHash", "")):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")
    set_session_cookie(response, user)
    state_name = store.get_state(user["stateId"])["name"] if user.get("stateId") else None
    return _public_user(user, state_name)


@router.post("/logout")
async def logout(response: Response):
    response.delete_cookie(SESSION_COOKIE, path="/")
    return {"ok": True}


@router.get("/me")
async def get_me(request: Request, response: Response, user: dict = Depends(require_auth)):
    store: JsonStore = request.app.state.store
    db_user = store.get_user(user["sub"])
    if not db_user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    if db_user["role"] != user["role"] or db_user.get("stateId") != user.get("stateId"):
        set_session_cookie(response, db_user)
    state_name = store.get_state(db_user["stateId"])["name"] if db_user.get("stateId") else None
    return _public_user(db_user, state_name)
