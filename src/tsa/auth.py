from __future__ import annotations
import hashlib
import hmac
import json
import os
import time
import base64
from typing import Any, Dict, Optional
from fastapi import Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from tsa.config import get_settings, Settings

SESSION_COOKIE = "tsa_session"


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 260_000)
    return f"pbkdf2_sha256$260000${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        parts = stored.split("$")
        if len(parts) == 4 and parts[0] == "pbkdf2_sha256":
            _, iters_str, salt_hex, dk_hex = parts
            iters = int(iters_str)
            salt = bytes.fromhex(salt_hex)
            expected_dk = bytes.fromhex(dk_hex)
            new_dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iters)
            return hmac.compare_digest(expected_dk, new_dk)
        elif len(parts) == 3 and parts[0] == "scrypt":
            if not hasattr(hashlib, "scrypt"):
                return False
            _, salt_hex, dk_hex = parts
            salt = bytes.fromhex(salt_hex)
            expected_dk = bytes.fromhex(dk_hex)
            new_dk = hashlib.scrypt(
                password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32
            )
            return hmac.compare_digest(expected_dk, new_dk)
        else:
            return False
    except (ValueError, TypeError):
        return False


def sign_session(payload: dict, secret: Optional[str] = None, ttl_seconds: Optional[int] = None) -> str:
    settings = get_settings()
    if secret is None:
        secret = settings.session_secret
    if ttl_seconds is None:
        ttl_seconds = settings.session_ttl_seconds
    payload = {**payload, "exp": int(time.time()) + ttl_seconds}
    b64_payload = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).rstrip(b"=").decode("ascii")
    b64_sig = base64.urlsafe_b64encode(
        hmac.new(secret.encode("utf-8"), b64_payload.encode("ascii"), hashlib.sha256).digest()
    ).rstrip(b"=").decode("ascii")
    return f"{b64_payload}.{b64_sig}"


def verify_session(token: str, secret: Optional[str] = None) -> Optional[Dict[str, Any]]:
    settings = get_settings()
    if secret is None:
        secret = settings.session_secret
    try:
        b64_payload, b64_sig = token.split(".", 1)
        pad_p = b64_payload + "=" * (-len(b64_payload) % 4)
        pad_s = b64_sig + "=" * (-len(b64_sig) % 4)
        expected_sig = hmac.new(secret.encode("utf-8"), b64_payload.encode("ascii"), hashlib.sha256).digest()
        sig = base64.urlsafe_b64decode(pad_s.encode("ascii"))
        if not hmac.compare_digest(sig, expected_sig):
            return None
        payload = json.loads(base64.urlsafe_b64decode(pad_p.encode("ascii")).decode("utf-8"))
        if payload.get("exp", 0) <= time.time():
            return None
        return payload
    except (ValueError, TypeError, json.JSONDecodeError):
        pass
    return None


def set_session_cookie(response: Response, user: dict) -> str:
    settings = get_settings()
    payload = {
        "sub": user["id"],
        "id": user["id"],
        "email": user["email"],
        "name": user["name"],
        "role": user["role"],
        "stateId": user.get("stateId"),
        "organizationId": user.get("organizationId"),
        "organizationName": user.get("organizationName")
    }
    token = sign_session(payload)
    response.set_cookie(
        SESSION_COOKIE,
        token,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        max_age=settings.session_ttl_seconds,
        path="/"
    )
    return token


async def get_current_user(request: Request) -> Optional[Dict[str, Any]]:
    settings = get_settings()
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        return verify_session(token, settings.session_secret)
    return None


async def require_auth(request: Request) -> Dict[str, Any]:
    user = await get_current_user(request)
    if not user:
        raise HTTPException(401, "Authentication required")
    request.state.user = user
    return user


def require_role(*roles: str):
    async def dependency(request: Request) -> Dict[str, Any]:
        user = await require_auth(request)
        if user["role"] not in roles:
            raise HTTPException(403, "Forbidden")
        return user
    return dependency


def is_super_admin(user: dict) -> bool:
    return user.get("role") == "ADMIN" and user.get("stateId") is None


async def require_super_admin(user: dict = Depends(require_auth)) -> dict:
    if not is_super_admin(user):
        raise HTTPException(403, "Super admin access required")
    return user


def assert_state_access(user: dict, target_state_id: int | None) -> None:
    if is_super_admin(user):
        return
    if user.get("stateId") is not None and target_state_id != user.get("stateId"):
        raise HTTPException(403, "Access denied: resource belongs to another state")
    if user.get("role") == "ADMIN" and user.get("stateId") is not None and target_state_id is None:
        raise HTTPException(403, "State admins can only manage resources in their assigned state")
