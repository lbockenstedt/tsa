from __future__ import annotations

import base64
import binascii
import mimetypes
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Literal, Optional
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from tsa.auth import (
    assert_state_access,
    get_current_user,
    is_super_admin,
    require_auth,
    require_role,
    verify_password,
)
from tsa.store import JsonStore, utc_now_iso

router = APIRouter(prefix="/api/documents", tags=["documents"])
portal_router = APIRouter(prefix="/api/portal", tags=["portal"])

MAX_DOCUMENT_BYTES = 10 * 1024 * 1024
ALLOWED_EXTENSIONS = {
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
    ".txt", ".md", ".csv", ".png", ".jpg", ".jpeg", ".gif", ".webp",
    ".zip", ".rtf", ".odt", ".ods", ".odp",
}
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


class DocumentCreateIn(BaseModel):
    kind: Literal["FILE", "LINK"]
    title: str = Field(..., min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    fileName: Optional[str] = Field(default=None, max_length=255)
    contentType: Optional[str] = Field(default=None, max_length=150)
    contentBase64: Optional[str] = None
    url: Optional[str] = Field(default=None, max_length=2000)
    visibility: Literal["PUBLIC", "JUDGE_SIGNED_UP", "COMPETITOR_SIGNED_UP"] = "PUBLIC"
    repo: Literal["GENERAL", "SEARCH_CONFERENCES", "PORTAL"] = "GENERAL"


def _sanitize_filename(raw_name: Optional[str]) -> str:
    """Return a safe basename with an allowed extension, or raise HTTP 400."""
    if not raw_name or not raw_name.strip():
        raise HTTPException(400, "File name is required")
    base = Path(raw_name.replace("\\", "/")).name.strip()
    cleaned = _SAFE_FILENAME_RE.sub("_", base).strip("._")
    if not cleaned or "." not in cleaned:
        raise HTTPException(400, "Invalid file name")
    ext = Path(cleaned).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(400, f"File type '{ext}' is not permitted")
    return cleaned


def _validate_external_url(raw_url: Optional[str]) -> str:
    """Validate that an external document link uses http:// or https:// with a host."""
    if not raw_url or not raw_url.strip():
        raise HTTPException(400, "URL is required for link documents")
    cleaned = raw_url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise HTTPException(400, "URL must start with http:// or https://")
    return cleaned


def _decode_base64_file(content_b64: Optional[str]) -> bytes:
    """Decode base64 file content (optionally data-URI prefixed) and enforce size limit."""
    if not content_b64 or not content_b64.strip():
        raise HTTPException(400, "File content is required")
    payload = content_b64.strip()
    if payload.startswith("data:") and ";base64," in payload:
        payload = payload.split(";base64,", 1)[1]
    try:
        raw = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(400, "Invalid base64 file payload")
    if not raw:
        raise HTTPException(400, "Uploaded file cannot be empty")
    if len(raw) > MAX_DOCUMENT_BYTES:
        raise HTTPException(413, "File exceeds the 10 MB maximum size limit")
    return raw


def _user_signed_up_role_ids(
    store: JsonStore, user_id: int, role: str, state_id: int | None = None
) -> tuple[set[int], set[int]]:
    """Return (conference_ids, event_ids) where user has an approved signup for role."""
    conference_ids: set[int] = set()
    event_ids: set[int] = set()
    for event in store.list_events(state_id=state_id):
        for signup in event.get("signups", []):
            if (
                signup.get("userId") == user_id
                and signup.get("role") == role
                and signup.get("approved") is True
                and str(signup.get("status", "")).upper() not in ("CANCELLED", "WITHDRAWN")
            ):
                event_ids.add(int(event["id"]))
                if event.get("conferenceId") is not None:
                    conference_ids.add(int(event["conferenceId"]))
                break
    return conference_ids, event_ids


def _user_signed_up_judge_ids(
    store: JsonStore, user_id: int, state_id: int | None = None
) -> tuple[set[int], set[int]]:
    """Return (conference_ids, event_ids) where user has an approved JUDGE signup."""
    return _user_signed_up_role_ids(store, user_id, "JUDGE", state_id=state_id)


def _can_access_conference_docs(store: JsonStore, user: dict, conference: dict) -> bool:
    assert_state_access(user, conference["stateId"])
    if user.get("role") == "ADMIN":
        return True
    signed_conference_ids, _ = _user_signed_up_judge_ids(store, user["sub"], state_id=user.get("stateId"))
    return int(conference["id"]) in signed_conference_ids


def _can_access_event_docs(store: JsonStore, user: dict, event: dict) -> bool:
    assert_state_access(user, event["stateId"])
    if user.get("role") == "ADMIN":
        return True
    _, signed_event_ids = _user_signed_up_judge_ids(store, user["sub"], state_id=user.get("stateId"))
    return int(event["id"]) in signed_event_ids


def _doc_visibility(doc: Dict[str, Any]) -> str:
    """Return the document visibility, defaulting legacy records to PUBLIC."""
    vis = doc.get("visibility")
    return vis if vis in ("PUBLIC", "JUDGE_SIGNED_UP", "COMPETITOR_SIGNED_UP") else "PUBLIC"


def _doc_public(doc: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": doc["id"],
        "scope": doc["scope"],
        "visibility": _doc_visibility(doc),
        "repo": doc.get("repo") or "GENERAL",
        "stateId": doc.get("stateId"),
        "conferenceId": doc.get("conferenceId"),
        "eventId": doc.get("eventId"),
        "kind": doc["kind"],
        "title": doc["title"],
        "description": doc.get("description", ""),
        "fileName": doc.get("fileName"),
        "contentType": doc.get("contentType"),
        "sizeBytes": doc.get("sizeBytes"),
        "url": doc.get("url"),
        "downloadPath": f"/api/documents/{doc['id']}/download" if doc["kind"] == "FILE" else None,
        "createdAt": doc.get("createdAt"),
        "uploadedBy": doc.get("uploadedBy"),
    }


def _build_document_record(
    store: JsonStore,
    body: DocumentCreateIn,
    admin: dict,
    scope: Literal["CONFERENCE", "EVENT"],
    state_id: int,
    conference_id: int,
    event_id: Optional[int] = None,
) -> tuple[Dict[str, Any], Optional[bytes]]:
    title = body.title.strip()
    if not title:
        raise HTTPException(400, "Document title is required")

    doc_id = store.next_id("document")
    doc: Dict[str, Any] = {
        "id": doc_id,
        "scope": scope,
        "stateId": state_id,
        "conferenceId": conference_id,
        "eventId": event_id,
        "kind": body.kind,
        "title": title,
        "description": (body.description or "").strip(),
        "visibility": body.visibility,
        "repo": body.repo,
        "createdAt": utc_now_iso(),
        "uploadedBy": admin.get("email") or str(admin.get("sub")),
    }

    if body.kind == "FILE":
        safe_name = _sanitize_filename(body.fileName)
        raw_bytes = _decode_base64_file(body.contentBase64)
        guessed_type, _ = mimetypes.guess_type(safe_name)
        raw_ct = (body.contentType or "").split(";", 1)[0].strip().lower()
        if not raw_ct or raw_ct in ("text/html", "application/xhtml+xml", "image/svg+xml"):
            raw_ct = guessed_type or "application/octet-stream"
        doc.update({
            "fileName": safe_name,
            "contentType": raw_ct,
            "sizeBytes": len(raw_bytes),
            "url": None,
        })
        return doc, raw_bytes

    validated_url = _validate_external_url(body.url)
    doc.update({
        "fileName": None,
        "contentType": None,
        "sizeBytes": None,
        "url": validated_url,
    })
    return doc, None


@router.get("", response_model=Dict[str, Any])
async def list_visible_documents(
    request: Request,
    user: dict = Depends(require_auth),
):
    """List every document visible to the caller.

    ADMINs see all documents; PUBLIC documents are visible to any logged-in
    user; JUDGE_SIGNED_UP documents require an approved JUDGE signup for the
    document's conference (or ADMIN).
    """
    store: JsonStore = request.app.state.store
    is_admin = user.get("role") == "ADMIN"
    signed_conference_ids: set[int] = set()
    signed_event_ids: set[int] = set()
    comp_conference_ids: set[int] = set()
    comp_event_ids: set[int] = set()
    if not is_admin:
        signed_conference_ids, signed_event_ids = _user_signed_up_judge_ids(
            store, user["sub"], state_id=user.get("stateId")
        )
        comp_conference_ids, comp_event_ids = _user_signed_up_role_ids(
            store, user["sub"], "COMPETITOR", state_id=user.get("stateId")
        )
    documents: list[Dict[str, Any]] = []
    user_state_id = user.get("stateId")
    for doc in store.list_all_documents():
        if not is_super_admin(user) and user_state_id is not None and doc.get("stateId") is not None and doc.get("stateId") != user_state_id:
            continue
        vis = _doc_visibility(doc)
        if not is_admin:
            scope = doc.get("scope")
            if scope == "CONFERENCE":
                if vis != "PUBLIC":
                    ev_ids = comp_conference_ids if vis == "COMPETITOR_SIGNED_UP" else signed_conference_ids
                    if int(doc.get("conferenceId") or 0) not in ev_ids:
                        continue
            elif scope == "EVENT":
                sess_ids = comp_event_ids if vis == "COMPETITOR_SIGNED_UP" else (signed_event_ids | comp_event_ids if vis == "PUBLIC" else signed_event_ids)
                if int(doc.get("eventId") or 0) not in sess_ids:
                    continue
            elif vis != "PUBLIC":
                continue
        elif vis != "PUBLIC" and not is_super_admin(user) and doc.get("stateId") != user.get("stateId"):
            # State admins only see private documents from their own state.
            continue
        documents.append(_doc_public(doc))
    return {"documents": documents}


@router.get("/public", response_model=Dict[str, Any])
async def list_public_documents(request: Request):
    """Return only PUBLIC documents. No authentication required."""
    store: JsonStore = request.app.state.store
    conferences_by_id = {int(e["id"]): e for e in store.list_conferences()}
    documents: list[Dict[str, Any]] = []
    for doc in store.list_all_documents():
        if _doc_visibility(doc) != "PUBLIC":
            continue
        entry = _doc_public(doc)
        conference = conferences_by_id.get(int(doc.get("conferenceId") or 0))
        entry["conferenceName"] = conference["name"] if conference else None
        documents.append(entry)
    return {"documents": documents}


@router.get("/search-conferences", response_model=Dict[str, Any])
async def list_search_conference_documents(request: Request):
    """Return every document tagged for the public Search Conferences page.

    No authentication required; admins tag documents via the Repository
    selector on the document upload form (repo == "SEARCH_CONFERENCES").
    """
    store: JsonStore = request.app.state.store
    documents: list[Dict[str, Any]] = [
        _doc_public(doc) for doc in store.list_documents_by_repo("SEARCH_CONFERENCES")
    ]
    return {"documents": documents}


@router.get("/my", response_model=Dict[str, Any])
async def get_my_judge_documents(
    request: Request,
    user: dict = Depends(require_auth),
):
    """Return conference and event document repositories ONLY for conferences the logged-in user is signed up to judge."""
    store: JsonStore = request.app.state.store
    state_filter = None if is_super_admin(user) else user.get("stateId")
    signed_conference_ids, signed_event_ids = _user_signed_up_judge_ids(store, user["sub"], state_id=state_filter)
    if not signed_conference_ids:
        return {"conferences": []}

    states_by_id = {s["id"]: s["name"] for s in store.list_states()}
    all_events = store.list_events(state_id=state_filter)

    conferences: list[dict[str, Any]] = []
    for conference in store.list_conferences(state_id=state_filter):
        eid = int(conference["id"])
        if eid not in signed_conference_ids:
            continue
        conference_docs = [_doc_public(d) for d in store.list_conference_documents(eid)]
        sess_entries: list[dict[str, Any]] = []
        for sess in all_events:
            if int(sess.get("conferenceId") or 0) == eid and int(sess["id"]) in signed_event_ids:
                sess_docs = [_doc_public(d) for d in store.list_event_documents(int(sess["id"]))]
                sess_entries.append({
                    "eventId": sess["id"],
                    "eventName": sess["name"],
                    "eventType": sess.get("eventType"),
                    "documents": sess_docs,
                })
        conferences.append({
            "conferenceId": eid,
            "conferenceName": conference["name"],
            "conferenceLevel": conference.get("level", ""),
            "stateName": states_by_id.get(conference.get("stateId"), ""),
            "documents": conference_docs,
            "events": sess_entries,
        })

    return {"conferences": conferences}


@router.get("/conferences/{conference_id}", response_model=Dict[str, Any])
async def list_conference_repository(
    request: Request,
    conference_id: int,
    user: dict = Depends(require_auth),
):
    """List documents for a conference/conference (admins or judges signed up for that conference)."""
    store: JsonStore = request.app.state.store
    conference = store.get_conference(conference_id)
    if not conference:
        raise HTTPException(404, "Conference not found")
    if not _can_access_conference_docs(store, user, conference):
        raise HTTPException(403, "Documents are only available to judges signed up for this conference")
    docs = [_doc_public(d) for d in store.list_conference_documents(conference_id)]
    return {
        "conferenceId": conference["id"],
        "conferenceName": conference["name"],
        "canManage": user.get("role") == "ADMIN",
        "documents": docs,
    }


@router.get("/events/{event_id}", response_model=Dict[str, Any])
async def list_event_repository(
    request: Request,
    event_id: int,
    includeEventDocs: bool = Query(False),
    user: dict = Depends(require_auth),
):
    """List documents for an individual conference/event (admins or judges signed up for that event)."""
    store: JsonStore = request.app.state.store
    event = store.get_event(event_id)
    if not event:
        raise HTTPException(404, "Event not found")
    if not _can_access_event_docs(store, user, event):
        raise HTTPException(403, "Documents are only available to judges signed up for this conference")
    conference = store.get_conference(event["conferenceId"])
    sess_docs = [_doc_public(d) for d in store.list_event_documents(event_id)]
    conference_docs = [_doc_public(d) for d in store.list_conference_documents(event["conferenceId"])] if includeEventDocs else []
    return {
        "eventId": event["id"],
        "eventName": event["name"],
        "conferenceId": event["conferenceId"],
        "conferenceName": conference["name"] if conference else "",
        "canManage": user.get("role") == "ADMIN",
        "eventDocuments": sess_docs,
        "conferenceDocuments": conference_docs,
    }


@router.post("/conferences/{conference_id}", status_code=201, response_model=Dict[str, Any])
async def create_conference_document(
    request: Request,
    conference_id: int,
    body: DocumentCreateIn,
    admin: dict = Depends(require_role("ADMIN")),
):
    """Upload a file or add an external link to a conference/conference repository."""
    store: JsonStore = request.app.state.store
    conference = store.get_conference(conference_id)
    if not conference:
        raise HTTPException(404, "Conference not found")
    assert_state_access(admin, conference["stateId"])
    doc, raw_bytes = _build_document_record(
        store=store,
        body=body,
        admin=admin,
        scope="CONFERENCE",
        state_id=int(conference["stateId"]),
        conference_id=int(conference["id"]),
        event_id=None,
    )
    saved = store.save_document(doc, raw_bytes=raw_bytes)
    return _doc_public(saved)


@router.post("/events/{event_id}", status_code=201, response_model=Dict[str, Any])
async def create_event_document(
    request: Request,
    event_id: int,
    body: DocumentCreateIn,
    admin: dict = Depends(require_role("ADMIN")),
):
    """Upload a file or add an external link to an individual conference/event repository."""
    store: JsonStore = request.app.state.store
    event = store.get_event(event_id)
    if not event:
        raise HTTPException(404, "Event not found")
    assert_state_access(admin, event["stateId"])
    if body.visibility == "PUBLIC":
        raise HTTPException(400, "Event documents cannot be PUBLIC; choose JUDGE_SIGNED_UP or COMPETITOR_SIGNED_UP")
    doc, raw_bytes = _build_document_record(
        store=store,
        body=body,
        admin=admin,
        scope="EVENT",
        state_id=int(event["stateId"]),
        conference_id=int(event["conferenceId"]),
        event_id=int(event["id"]),
    )
    saved = store.save_document(doc, raw_bytes=raw_bytes)
    return _doc_public(saved)


@router.get("/{doc_id}/download")
async def download_document(
    request: Request,
    doc_id: int,
):
    """Decrypt and download a file document.

    PUBLIC documents are downloadable by anyone (no login required).
    JUDGE_SIGNED_UP documents require an approved JUDGE signup for the
    document's conference/event, or ADMIN.
    """
    store: JsonStore = request.app.state.store
    user = await get_current_user(request)
    doc = store.get_document(doc_id)
    if not doc:
        raise HTTPException(404, "Document not found")
    if doc.get("kind") != "FILE":
        raise HTTPException(400, "External link documents do not have a downloadable file")

    vis = _doc_visibility(doc)
    if vis != "PUBLIC":
        if not user:
            raise HTTPException(403, "Documents are only available to signed-up participants for this conference")
        assert_state_access(user, doc.get("stateId"))
        if user.get("role") != "ADMIN":
            req_role = "COMPETITOR" if vis == "COMPETITOR_SIGNED_UP" else "JUDGE"
            signed_conference_ids, signed_event_ids = _user_signed_up_role_ids(
                store, user["sub"], req_role, state_id=user.get("stateId")
            )
            if doc.get("scope") == "CONFERENCE":
                if int(doc.get("conferenceId") or 0) not in signed_conference_ids:
                    raise HTTPException(403, "Documents are only available to signed-up participants for this conference")
            else:
                if int(doc.get("eventId") or 0) not in signed_event_ids:
                    raise HTTPException(403, "Documents are only available to signed-up participants for this conference")

    raw = store.read_document_blob(doc_id)
    if raw is None:
        raise HTTPException(404, "Document file missing")

    safe_name = doc.get("fileName") or f"document-{doc_id}.bin"
    return Response(
        content=raw,
        media_type=doc.get("contentType") or "application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_name}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.delete("/{doc_id}", status_code=204)
async def delete_document(
    request: Request,
    doc_id: int,
    admin: dict = Depends(require_role("ADMIN")),
):
    """Delete a document from an conference or event repository."""
    store: JsonStore = request.app.state.store
    doc = store.get_document(doc_id)
    if not doc:
        raise HTTPException(404, "Document not found")
    assert_state_access(admin, doc.get("stateId"))
    store.delete_document(doc_id)
    return None


# ── Public Conference Portal (timed password-protected document release) ─────────

def _parse_release_at(raw: Optional[str]) -> Optional[datetime]:
    """Parse an ISO-8601 release timestamp; naive values are treated as UTC.

    Returns None when unset or unparseable (portal then has no time gate).
    """
    if not raw or not raw.strip():
        return None
    try:
        parsed = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _portal_is_time_reached(raw_release_at: Optional[str]) -> bool:
    release_at = _parse_release_at(raw_release_at)
    if release_at is None:
        return True
    return datetime.now(timezone.utc) >= release_at


class PortalUnlockIn(BaseModel):
    password: str = Field(..., min_length=1, max_length=200)


@portal_router.get("/overview", response_model=Dict[str, Any])
async def portal_overview(request: Request):
    """Public conference portal overview: PUBLIC conferences with their event times,
    the configured document release time, and whether that time is reached."""
    store: JsonStore = request.app.state.store
    states_by_id = {s["id"]: s["name"] for s in store.list_states()}
    conferences_out: list[Dict[str, Any]] = []
    for conference in store.list_conferences():
        if (conference.get("category") or "PUBLIC") != "PUBLIC":
            continue
        events_out = [
            {
                "id": sess["id"],
                "name": sess.get("name", ""),
                "eventType": sess.get("eventType"),
                "startsAt": sess.get("startsAt"),
                "endsAt": sess.get("endsAt"),
            }
            for sess in store.list_events(state_id=conference.get("stateId"), conference_id=conference["id"])
        ]
        conferences_out.append({
            "id": conference["id"],
            "stateId": conference.get("stateId"),
            "stateName": states_by_id.get(conference.get("stateId"), "Unknown"),
            "name": conference.get("name", ""),
            "level": conference.get("level", ""),
            "location": conference.get("location", ""),
            "startsAt": conference.get("startsAt"),
            "endsAt": conference.get("endsAt"),
            "events": events_out,
        })
    cfg = store.get_portal_config()
    release_at = cfg.get("releaseAt", "")
    return {
        "conferences": conferences_out,
        "releaseAt": release_at,
        "isTimeReached": _portal_is_time_reached(release_at),
    }


@portal_router.post("/unlock", response_model=Dict[str, Any])
async def portal_unlock(request: Request, body: PortalUnlockIn):
    """Unlock the protected document repository.

    Returns 403 while the configured release time is in the future or when the
    supplied password does not match; otherwise returns the protected
    (JUDGE_SIGNED_UP) documents list.
    """
    store: JsonStore = request.app.state.store
    cfg = store.get_portal_config()
    if not _portal_is_time_reached(cfg.get("releaseAt", "")):
        raise HTTPException(403, "Protected documents are not available until the release time")
    stored_hash = cfg.get("accessPasswordHash", "")
    if not stored_hash or not verify_password(body.password, stored_hash):
        raise HTTPException(403, "Invalid portal password")
    conferences_by_id = {int(e["id"]): e for e in store.list_conferences()}
    documents: list[Dict[str, Any]] = []
    for doc in store.list_all_documents():
        if _doc_visibility(doc) != "JUDGE_SIGNED_UP":
            continue
        entry = _doc_public(doc)
        conference = conferences_by_id.get(int(doc.get("conferenceId") or 0))
        entry["conferenceName"] = conference["name"] if conference else None
        documents.append(entry)
    return {"documents": documents}
