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
import httpx
from tsa.store import JsonStore, utc_now_iso
from tsa.services.notifications import send_judge_approval_request
from tsa.config import get_settings
from fastapi.responses import RedirectResponse
from urllib.parse import quote, urlencode
import hmac
import re
import secrets
from typing import Optional

router = APIRouter(prefix="/api/auth", tags=["auth"])

PHONE_RE = re.compile(r"^\d{3}-\d{3}-\d{4}$")

ENTRA_AUTHORIZE_URL = "https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/authorize"
ENTRA_TOKEN_URL = "https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token"
ENTRA_SCOPE = "openid profile email User.Read"
ENTRA_STATE_COOKIE = "tsa_entra_state"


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
        "chapter": u.get("chapter"),
        "phone": u.get("phone"),
        "organizationId": u.get("organizationId"),
        "organizationName": u.get("organizationName"),
        "mustChangePassword": bool(u.get("mustChangePassword", False)),
    }


class RegisterIn(BaseModel):
    email: str
    password: str = Field(..., min_length=8)
    name: str = Field(..., min_length=1)
    requestJudge: bool = False
    chapter: str | None = None
    stateId: int | None = None
    role: str | None = None
    phone: str | None = None
    orgToken: str | None = None
    organizationId: int | None = None
    heardFrom: str | None = None
    returningJudge: bool = False
    hasLaptop: bool = False

    @field_validator('email')
    @classmethod
    def email_must_contain_at_and_dot(cls, v: str) -> str:
        if "@" not in v or "." not in v.split("@")[1]:
            raise ValueError("Invalid email format")
        return v

    @field_validator("phone")
    @classmethod
    def phone_must_match_pattern(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        if not PHONE_RE.match(cleaned):
            raise ValueError("Phone number must be formatted as 555-444-1234")
        return cleaned


class LoginIn(BaseModel):
    email: str
    password: str


class ChangePasswordIn(BaseModel):
    currentPassword: str
    newPassword: str = Field(..., min_length=6)


class ChangePasswordIn(BaseModel):
    currentPassword: str = Field(..., min_length=1)
    newPassword: str = Field(..., min_length=8, max_length=128)


@router.post("/change-password")
async def change_password(request: Request, body: ChangePasswordIn, user: dict = Depends(require_auth)):
    store: JsonStore = request.app.state.store
    db_user = store.get_user(user["sub"])
    if not db_user:
        raise HTTPException(404, "User not found")
    if not verify_password(body.currentPassword, db_user.get("passwordHash", "")):
        raise HTTPException(401, "Current password is incorrect")
    db_user["passwordHash"] = hash_password(body.newPassword)
    db_user["mustChangePassword"] = False
    store.save_user(db_user)
    return {"ok": True}


@router.get("/organizations")
async def list_public_organizations(request: Request):
    """Return public list of companies/organizations for registration dropdown."""
    store: JsonStore = request.app.state.store
    return [{"id": o["id"], "name": o["name"]} for o in store.list_organizations()]


def _create_entra_user(cfg: dict, email: str, name: str, password: str) -> str:
    """Create a user in Microsoft Entra ID via Graph API and return its object ID."""
    import urllib.request
    import urllib.parse

    tenant_id = (cfg.get("tenantId") or "").strip()
    client_id = (cfg.get("clientId") or "").strip()
    client_secret = (cfg.get("clientSecret") or "").strip()
    if not tenant_id or not client_id or not client_secret:
        raise HTTPException(500, "Entra ID is enabled but tenantId/clientId/clientSecret are not configured.")

    token_url = f"https://login.microsoftonline.com/{urllib.parse.quote(tenant_id)}/oauth2/v2.0/token"
    token_data = urllib.parse.urlencode({
        "client_id": client_id,
        "client_secret": client_secret,
        "scope": "https://graph.microsoft.com/.default",
        "grant_type": "client_credentials",
    }).encode("utf-8")
    req = urllib.request.Request(token_url, data=token_data, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            tok = json.loads(resp.read().decode("utf-8")).get("access_token")
    except Exception as exc:
        raise HTTPException(502, f"Failed to acquire Microsoft Graph token: {exc}") from exc
    if not tok:
        raise HTTPException(502, "Microsoft Graph token response missing access_token")

    nick = "".join(ch for ch in email.split("@")[0] if ch.isalnum())[:32] or "tsauser"
    payload = json.dumps({
        "accountEnabled": True,
        "displayName": name,
        "mailNickname": nick,
        "userPrincipalName": email,
        "mail": email,
        "passwordProfile": {
            "forceChangePasswordNextSignIn": False,
            "password": password,
        },
    }).encode("utf-8")
    g_req = urllib.request.Request(
        "https://graph.microsoft.com/v1.0/users",
        data=payload,
        method="POST",
        headers={
            "Authorization": f"Bearer {tok}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(g_req, timeout=15) as resp:
            created = json.loads(resp.read().decode("utf-8"))
            return str(created.get("id") or "")
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise HTTPException(502, f"Entra user creation failed (HTTP {exc.code}): {err_body}") from exc
    except Exception as exc:
        raise HTTPException(502, f"Entra user creation failed: {exc}") from exc


@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register(request: Request, response: Response, body: RegisterIn):
    store: JsonStore = request.app.state.store
    email = body.email.strip().lower()
    with store.transaction():
        existing_user = store.find_user_by_email(email)
        if existing_user:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="User already exists")
        org = None
        if body.orgToken and body.orgToken.strip():
            org = store.find_organization_by_token(body.orgToken.strip())
        elif body.organizationId is not None:
            org = next((o for o in store.list_organizations() if int(o["id"]) == int(body.organizationId)), None)
            if not org:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid organization link")
        if body.stateId is not None:
            state = store.get_state(body.stateId)
            if not state:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid state")
        judge_requested = bool(body.requestJudge or body.role == "JUDGE")
        name_parts = body.name.strip().split(None, 1)
        first_name = name_parts[0] if name_parts else ""
        last_name = name_parts[1] if len(name_parts) > 1 else ""
        user_id = store.next_id("user")
        vault_ref = None
        vault = getattr(store, "vault", None)
        if vault is not None and vault.active_provider() != "none":
            try:
                secret_name = f"tsa-user-{user_id}-pw"
                vault.set_secret(secret_name, body.password)
                vault_ref = f"kv:{secret_name}"
            except Exception:
                vault_ref = None
        user = {
            "id": user_id,
            "email": email,
            "passwordHash": None if vault_ref else hash_password(body.password),
            **({"vaultPasswordSecret": vault_ref} if vault_ref else {}),
            "name": body.name.strip(),
            "firstName": first_name,
            "lastName": last_name,
            "role": "JUDGE" if judge_requested else "COMPETITOR",
            "stateId": org["stateId"] if org else body.stateId,
            "judgeRequested": False,
            "chapter": org["name"] if org else ((body.chapter or "").strip() or None),
            "organizationId": org["id"] if org else None,
            "organizationName": org["name"] if org else None,
            "phone": body.phone,
            "heardFrom": (body.heardFrom or "").strip(),
            "returningJudge": bool(body.returningJudge),
            "initialEmailConfirmation": False,
            "hasLaptop": bool(body.hasLaptop),
            "finalConfirmation": False,
            "judgingComplete": False,
            "generalNotes": "",
            "createdAt": utc_now_iso()
        }
        store.save_user(user)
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


@router.post("/change-password")
async def change_password(request: Request, body: ChangePasswordIn, user: dict = Depends(require_auth)):
    store: JsonStore = request.app.state.store
    db_user = store.get_user(user["sub"])
    if not db_user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    if db_user.get("vaultPasswordSecret") and store.vault.active_provider() != "none":
        # Vault-managed accounts authenticate against the vault value, not the hash.
        vault_pw = store.vault.resolve_ref(db_user["vaultPasswordSecret"])
        if not hmac.compare_digest(body.currentPassword, vault_pw):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect")
        db_user.pop("vaultPasswordSecret", None)
    elif not verify_password(body.currentPassword, db_user.get("passwordHash", "")):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect")
    db_user["passwordHash"] = hash_password(body.newPassword)
    store.save_user(db_user)
    return {"ok": True, "message": "Password updated."}


@router.get("/me")
async def get_me(request: Request, response: Response, user: dict = Depends(require_auth)):
    store: JsonStore = request.app.state.store
    db_user = store.get_user(user["sub"])
    if not db_user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    if db_user["role"] != user["role"] or db_user.get("stateId") != user.get("stateId") or db_user.get("organizationId") != user.get("organizationId"):
        set_session_cookie(response, db_user)
    state_name = store.get_state(db_user["stateId"])["name"] if db_user.get("stateId") else None
    return _public_user(db_user, state_name)


# ── Microsoft Entra ID (Azure AD) OIDC SSO ─────────────────────────────────


def _require_entra_enabled(store: JsonStore) -> dict:
    cfg = store.get_entra_config()
    if not cfg.get("enabled"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Entra SSO is not enabled")
    tenant_id = str(cfg.get("tenantId") or "").strip()
    client_id = str(cfg.get("clientId") or "").strip()
    if not tenant_id or not client_id:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Entra SSO is enabled but tenantId/clientId are not configured",
        )
    return cfg


@router.get("/entra/status")
async def entra_status(request: Request):
    """Public endpoint reporting whether Microsoft SSO login is enabled."""
    store: JsonStore = request.app.state.store
    return {"enabled": bool(store.get_entra_config().get("enabled"))}


@router.get("/entra/login")
async def entra_login(request: Request, response: Response):
    """Redirect the browser to the Microsoft Entra ID authorize endpoint."""
    store: JsonStore = request.app.state.store
    cfg = _require_entra_enabled(store)
    tenant_id = str(cfg["tenantId"]).strip()
    state = secrets.token_urlsafe(24)
    params = urlencode({
        "client_id": str(cfg["clientId"]).strip(),
        "response_type": "code",
        "scope": ENTRA_SCOPE,
        "redirect_uri": str(request.url_for("entra_callback")),
        "state": state,
    })
    authorize_url = f"{ENTRA_AUTHORIZE_URL.format(tenant_id=quote(tenant_id, safe=''))}?{params}"
    redirect = RedirectResponse(authorize_url, status_code=status.HTTP_307_TEMPORARY_REDIRECT)
    redirect.set_cookie(ENTRA_STATE_COOKIE, state, httponly=True, samesite="lax",
                        secure=get_settings().cookie_secure, max_age=600, path="/")
    return redirect


@router.get("/entra/callback", name="entra_callback")
async def entra_callback(request: Request, code: str = "", state: str = ""):
    """Exchange the authorization code for a Graph profile and start a TSA session."""
    store: JsonStore = request.app.state.store
    cfg = _require_entra_enabled(store)
    if not code:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Missing authorization code")
    expected_state = request.cookies.get(ENTRA_STATE_COOKIE)
    if not state or not expected_state or not hmac.compare_digest(state, expected_state):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid OAuth state")

    tenant_id = str(cfg["tenantId"]).strip()
    client_id = str(cfg["clientId"]).strip()
    client_secret = str(cfg.get("clientSecret") or "").strip()
    if client_secret.startswith(("kv:", "https://")) and getattr(store, "vault", None) is not None:
        client_secret = str(store.vault.resolve_ref(client_secret) or "").strip()
    redirect_uri = str(request.url_for("entra_callback"))
    token_url = ENTRA_TOKEN_URL.format(tenant_id=quote(tenant_id, safe=""))
    try:
        token_resp = httpx.post(
            token_url,
            data={
                "grant_type": "authorization_code",
                "client_id": client_id,
                "client_secret": client_secret,
                "scope": ENTRA_SCOPE,
                "code": code,
                "redirect_uri": redirect_uri,
            },
            timeout=15,
        )
        if token_resp.status_code != 200:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Entra token exchange failed (HTTP {token_resp.status_code})",
            )
        access_token = str(token_resp.json().get("access_token") or "").strip()
        if not access_token:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Entra token response had no access_token")

        profile_resp = httpx.get(
            "https://graph.microsoft.com/v1.0/me",
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=15,
        )
        if profile_resp.status_code != 200:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Microsoft Graph profile fetch failed (HTTP {profile_resp.status_code})",
            )

        admin_group_id = str(cfg.get("adminGroupId") or "").strip()
        judge_group_id = str(cfg.get("judgeGroupId") or "").strip()
        student_group_id = str(cfg.get("studentGroupId") or "").strip()
        groups_configured = bool(admin_group_id or judge_group_id or student_group_id)
        member_resp = None
        if groups_configured:
            member_resp = httpx.get(
                "https://graph.microsoft.com/v1.0/me/memberOf?$select=id",
                headers={"Authorization": f"Bearer {access_token}"},
                timeout=15,
            )
            if member_resp.status_code != 200:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail=f"Microsoft Graph group membership fetch failed (HTTP {member_resp.status_code})",
                )
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"Entra SSO request failed: {exc}")

    profile = profile_resp.json()
    email = str(profile.get("mail") or profile.get("userPrincipalName") or "").strip().lower()
    if not email:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Entra profile had no email address")
    name = str(profile.get("displayName") or email).strip()

    # Map the user's Entra ID group memberships to a TSA role (admin wins ties).
    mapped_role: Optional[str] = None
    if groups_configured:
        member_ids = {
            str(group.get("id") or "")
            for group in (member_resp.json().get("value") or [])
            if isinstance(group, dict)
        }
        if admin_group_id and admin_group_id in member_ids:
            mapped_role = "ADMIN"
        elif judge_group_id and judge_group_id in member_ids:
            mapped_role = "JUDGE"
        elif student_group_id and student_group_id in member_ids:
            mapped_role = "COMPETITOR"
        elif cfg.get("requireGroupMembership"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your account is not a member of any configured group for this application",
            )

    with store.transaction():
        user = store.find_user_by_email(email)
        if not user:
            user = {
                "id": store.next_id("user"),
                "email": email,
                # Unusable random hash — SSO accounts cannot password-log-in.
                "passwordHash": hash_password(secrets.token_urlsafe(32)),
                "name": name,
                "role": mapped_role or "COMPETITOR",
                "stateId": None,
                "judgeRequested": False,
                "chapter": None,
                "createdAt": utc_now_iso(),
            }
            store.save_user(user)
        elif mapped_role and user.get("role") != mapped_role:
            # Link the SSO identity to the existing local account and sync its role.
            user["role"] = mapped_role
            store.save_user(user)

    redirect = RedirectResponse("/", status_code=status.HTTP_307_TEMPORARY_REDIRECT)
    set_session_cookie(redirect, user)
    redirect.delete_cookie(ENTRA_STATE_COOKIE, path="/")
    return redirect
