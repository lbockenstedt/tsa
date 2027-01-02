# TSA Membership & Conference Registration Router (Phase 1 feature modules)
from __future__ import annotations

import csv
import io
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from tsa.auth import assert_state_access, is_super_admin, require_auth
from tsa.store import JsonStore, utc_now_iso

chapters_router = APIRouter(prefix="/api/chapters", tags=["membership"])
members_router = APIRouter(prefix="/api/members", tags=["membership"])
registrations_router = APIRouter(prefix="/api/registrations", tags=["registration"])

# Fee model for conference registration: a flat base fee (overridable per conference
# via the conference's `registrationFee`), with a chapter-member discount when the
# registrant email matches a stored member.
DEFAULT_REGISTRATION_FEE = 50.00
CHAPTER_MEMBER_DISCOUNT_RATE = 0.10


def _module_dependency(flag: str, admin_only: bool):
    """Build a dependency that requires auth, optionally ADMIN role, and the module flag."""

    async def dependency(request: Request) -> Dict[str, Any]:
        user = await require_auth(request)
        if admin_only and user.get("role") != "ADMIN":
            raise HTTPException(403, "Admin access required")
        store: JsonStore = request.app.state.store
        if not store.get_modules_config().get(flag, False):
            raise HTTPException(403, f"The '{flag}' module is disabled")
        return user

    return dependency


require_membership_admin = _module_dependency("membership", admin_only=True)
require_registration_admin = _module_dependency("registration", admin_only=True)
require_registration_user = _module_dependency("registration", admin_only=False)


def _resolve_state_id(user: Dict[str, Any], requested: Optional[int]) -> Optional[int]:
    """Resolve the owning state for a write, enforcing state-admin boundaries."""
    if is_super_admin(user):
        return requested
    if requested is not None:
        assert_state_access(user, requested)
        return requested
    return user.get("stateId")


# ── Chapters ─────────────────────────────────────────────────────────────────

class ChapterIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=150)
    stateId: Optional[int] = None
    presidentName: str = ""
    email: str = ""


class ChapterUpdateIn(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=150)
    stateId: Optional[int] = None
    presidentName: Optional[str] = None
    email: Optional[str] = None


@chapters_router.get("", response_model=List[Dict[str, Any]])
async def list_chapters(
    request: Request,
    stateId: Optional[int] = None,
    admin: Dict[str, Any] = Depends(require_membership_admin),
):
    store: JsonStore = request.app.state.store
    if not is_super_admin(admin):
        stateId = admin.get("stateId")
    return store.list_chapters(state_id=stateId)


@chapters_router.post("", status_code=201, response_model=Dict[str, Any])
async def create_chapter(
    request: Request,
    body: ChapterIn,
    admin: Dict[str, Any] = Depends(require_membership_admin),
):
    store: JsonStore = request.app.state.store
    state_id = _resolve_state_id(admin, body.stateId)
    chapter = store.save_chapter({
        "name": body.name.strip(),
        "stateId": state_id,
        "presidentName": body.presidentName.strip(),
        "email": body.email.strip(),
        "createdAt": utc_now_iso(),
    })
    return chapter


@chapters_router.patch("/{chapter_id}", response_model=Dict[str, Any])
async def update_chapter(
    request: Request,
    chapter_id: int,
    body: ChapterUpdateIn,
    admin: Dict[str, Any] = Depends(require_membership_admin),
):
    store: JsonStore = request.app.state.store
    chapter = store.get_chapter(chapter_id)
    if not chapter:
        raise HTTPException(404, "Chapter not found")
    assert_state_access(admin, chapter.get("stateId"))
    updates = body.model_dump(exclude_unset=True)
    if "stateId" in updates:
        updates["stateId"] = _resolve_state_id(admin, updates["stateId"])
    for key in ("name", "presidentName", "email"):
        if key in updates and isinstance(updates[key], str):
            updates[key] = updates[key].strip()
    chapter.update(updates)
    return store.save_chapter(chapter)


@chapters_router.delete("/{chapter_id}", status_code=204)
async def delete_chapter(
    request: Request,
    chapter_id: int,
    admin: Dict[str, Any] = Depends(require_membership_admin),
):
    store: JsonStore = request.app.state.store
    chapter = store.get_chapter(chapter_id)
    if not chapter:
        raise HTTPException(404, "Chapter not found")
    assert_state_access(admin, chapter.get("stateId"))
    store.delete_chapter(chapter_id)


# ── Members ──────────────────────────────────────────────────────────────────

class MemberIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=150)
    email: str = Field(..., min_length=3, max_length=254)
    chapterId: Optional[int] = None
    stateId: Optional[int] = None
    membershipType: Literal["STUDENT", "ADVISOR", "HONORARY"] = "STUDENT"


class MemberUpdateIn(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=150)
    email: Optional[str] = Field(None, min_length=3, max_length=254)
    chapterId: Optional[int] = None
    stateId: Optional[int] = None
    membershipType: Optional[Literal["STUDENT", "ADVISOR", "HONORARY"]] = None
    status: Optional[Literal["ACTIVE", "LAPSED", "PENDING"]] = None


@members_router.get("", response_model=List[Dict[str, Any]])
async def list_members(
    request: Request,
    stateId: Optional[int] = None,
    chapterId: Optional[int] = None,
    admin: Dict[str, Any] = Depends(require_membership_admin),
):
    store: JsonStore = request.app.state.store
    if not is_super_admin(admin):
        stateId = admin.get("stateId")
    return store.list_members(state_id=stateId, chapter_id=chapterId)


@members_router.post("", status_code=201, response_model=Dict[str, Any])
async def create_member(
    request: Request,
    body: MemberIn,
    admin: Dict[str, Any] = Depends(require_membership_admin),
):
    store: JsonStore = request.app.state.store
    state_id = _resolve_state_id(admin, body.stateId)
    if body.chapterId is not None and not store.get_chapter(body.chapterId):
        raise HTTPException(400, f"Chapter {body.chapterId} not found")
    member = store.save_member({
        "name": body.name.strip(),
        "email": body.email.strip().lower(),
        "chapterId": body.chapterId,
        "stateId": state_id,
        "membershipType": body.membershipType,
        "status": "ACTIVE",
        "createdAt": utc_now_iso(),
    })
    return member


@members_router.patch("/{member_id}", response_model=Dict[str, Any])
async def update_member(
    request: Request,
    member_id: int,
    body: MemberUpdateIn,
    admin: Dict[str, Any] = Depends(require_membership_admin),
):
    store: JsonStore = request.app.state.store
    member = store.get_member(member_id)
    if not member:
        raise HTTPException(404, "Member not found")
    assert_state_access(admin, member.get("stateId"))
    updates = body.model_dump(exclude_unset=True)
    if "stateId" in updates:
        updates["stateId"] = _resolve_state_id(admin, updates["stateId"])
    if "email" in updates and updates["email"]:
        updates["email"] = updates["email"].strip().lower()
    if "name" in updates and isinstance(updates["name"], str):
        updates["name"] = updates["name"].strip()
    member.update(updates)
    return store.save_member(member)


@members_router.delete("/{member_id}", status_code=204)
async def delete_member(
    request: Request,
    member_id: int,
    admin: Dict[str, Any] = Depends(require_membership_admin),
):
    store: JsonStore = request.app.state.store
    member = store.get_member(member_id)
    if not member:
        raise HTTPException(404, "Member not found")
    assert_state_access(admin, member.get("stateId"))
    store.delete_member(member_id)


MEMBER_CSV_COLUMNS = ("name", "email", "chapter", "stateId")


@members_router.post("/import", response_model=Dict[str, Any])
async def import_members_csv(
    request: Request,
    file: UploadFile = File(...),
    admin: Dict[str, Any] = Depends(require_membership_admin),
):
    """Import members from a CSV file with columns name,email,chapter,stateId."""
    store: JsonStore = request.app.state.store
    raw = await file.read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(400, "CSV file must be UTF-8 encoded") from exc
    reader = csv.DictReader(io.StringIO(text))
    header = [str(h or "").strip().lower() for h in (reader.fieldnames or [])]
    missing = [col for col in ("name", "email") if col not in header]
    if missing:
        raise HTTPException(400, f"CSV is missing required columns: {', '.join(missing)}")

    chapters_by_name = {str(c.get("name") or "").strip().lower(): c for c in store.list_chapters()}
    imported = 0
    skipped = 0
    errors: List[str] = []
    for line_no, row in enumerate(reader, start=2):
        normalized = {str(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
        name = normalized.get("name", "")
        email = normalized.get("email", "").lower()
        if not name or not email or "@" not in email:
            skipped += 1
            errors.append(f"Row {line_no}: missing or invalid name/email")
            continue
        state_id: Optional[int] = None
        if normalized.get("stateId"):
            try:
                state_id = int(normalized["stateId"])
            except ValueError:
                skipped += 1
                errors.append(f"Row {line_no}: invalid stateId '{normalized['stateId']}'")
                continue
        try:
            state_id = _resolve_state_id(admin, state_id)
        except HTTPException as exc:
            skipped += 1
            errors.append(f"Row {line_no}: {exc.detail}")
            continue
        chapter_id = None
        chapter_name = normalized.get("chapter", "")
        if chapter_name:
            chapter = chapters_by_name.get(chapter_name.lower())
            if chapter:
                chapter_id = chapter["id"]
            else:
                chapter = store.save_chapter({"name": chapter_name, "stateId": state_id})
                chapters_by_name[chapter_name.lower()] = chapter
                chapter_id = chapter["id"]
        existing = store.find_member_by_email(email)
        if existing:
            existing.update({"name": name, "chapterId": chapter_id if chapter_id is not None else existing.get("chapterId"), "stateId": state_id if state_id is not None else existing.get("stateId")})
            store.save_member(existing)
        else:
            store.save_member({
                "name": name,
                "email": email,
                "chapterId": chapter_id,
                "stateId": state_id,
                "membershipType": "STUDENT",
                "status": "ACTIVE",
            })
        imported += 1
    return {"imported": imported, "skipped": skipped, "errors": errors[:20]}


# ── Conference Registrations ────────────────────────────────────────────────

class RegistrationIn(BaseModel):
    conferenceId: int
    name: str = Field(..., min_length=1, max_length=150)
    email: str = Field(..., min_length=3, max_length=254)
    chapterId: Optional[int] = None


def _compute_registration_fee(store: JsonStore, conference: Dict[str, Any], email: str, chapter_id: Optional[int]) -> Dict[str, Any]:
    """Compute base fee, chapter-member discount, and total for a registration."""
    try:
        base_fee = round(float(conference.get("registrationFee") or DEFAULT_REGISTRATION_FEE), 2)
    except (TypeError, ValueError):
        base_fee = DEFAULT_REGISTRATION_FEE
    member = store.find_member_by_email(email)
    is_chapter_member = member is not None or chapter_id is not None
    discount = round(base_fee * CHAPTER_MEMBER_DISCOUNT_RATE, 2) if is_chapter_member else 0.0
    return {
        "baseFee": base_fee,
        "discountAmount": discount,
        "feeTotal": round(base_fee - discount, 2),
        "currency": "USD",
        "chapterMemberDiscount": is_chapter_member,
    }


@registrations_router.post("", status_code=201, response_model=Dict[str, Any])
async def create_registration(
    request: Request,
    body: RegistrationIn,
    user: Dict[str, Any] = Depends(require_registration_user),
):
    store: JsonStore = request.app.state.store
    conference = store.get_conference(body.conferenceId)
    if not conference:
        raise HTTPException(404, "Conference/conference not found")
    if body.chapterId is not None and not store.get_chapter(body.chapterId):
        raise HTTPException(400, f"Chapter {body.chapterId} not found")
    fees = _compute_registration_fee(store, conference, body.email, body.chapterId)
    registration = store.save_registration({
        "conferenceId": conference["id"],
        "conferenceName": conference.get("name"),
        "stateId": conference.get("stateId"),
        "name": body.name.strip(),
        "email": body.email.strip().lower(),
        "chapterId": body.chapterId,
        "status": "CONFIRMED",
        **fees,
    })
    return registration


@registrations_router.get("", response_model=List[Dict[str, Any]])
async def list_registrations(
    request: Request,
    admin: Dict[str, Any] = Depends(require_registration_admin),
):
    store: JsonStore = request.app.state.store
    if not is_super_admin(admin):
        state_id = admin.get("stateId")
        return [r for r in store.list_registrations() if r.get("stateId") == state_id]
    return store.list_registrations()


@registrations_router.get("/{registration_id}", response_model=Dict[str, Any])
async def get_registration(
    request: Request,
    registration_id: int,
    user: Dict[str, Any] = Depends(require_registration_user),
):
    store: JsonStore = request.app.state.store
    registration = store.get_registration(registration_id)
    if not registration:
        raise HTTPException(404, "Registration not found")
    if user.get("role") != "ADMIN" and registration.get("email", "").lower() != user.get("email", "").lower():
        raise HTTPException(403, "Access denied: registration belongs to another registrant")
    return registration


@registrations_router.delete("/{registration_id}", status_code=204)
async def delete_registration(
    request: Request,
    registration_id: int,
    admin: Dict[str, Any] = Depends(require_registration_admin),
):
    store: JsonStore = request.app.state.store
    registration = store.get_registration(registration_id)
    if not registration:
        raise HTTPException(404, "Registration not found")
    if not is_super_admin(admin):
        assert_state_access(admin, registration.get("stateId"))
    store.delete_registration(registration_id)