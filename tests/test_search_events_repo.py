from __future__ import annotations

import base64
import datetime
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from tests.conftest import login_as


def _future_window(days: int = 7) -> tuple[str, str]:
    now = datetime.datetime.now(datetime.timezone.utc)
    start_iso = (now + datetime.timedelta(days=days)).isoformat()
    end_iso = (now + datetime.timedelta(days=days, hours=3)).isoformat()
    return start_iso, end_iso


def _setup_conference_with_search_conferences_docs(client: TestClient) -> dict[str, Any]:
    """Create a state + conference, then seed sample documents: two tagged for the
    Search Conferences page (one FILE, one LINK) plus one GENERAL control doc."""
    login_as(client, "admin@tsa.local", "password")
    start_iso, end_iso = _future_window()
    ks_id = client.post("/api/states", json={"name": "Kansas", "code": "KS"}).json()["id"]
    ev = client.post(
        "/api/conferences",
        json={
            "stateId": ks_id,
            "name": "Search Conferences Conference",
            "level": "STATE",
            "location": "Wichita",
            "startsAt": start_iso,
            "endsAt": end_iso,
        },
    ).json()

    guide_bytes = b"SEARCH CONFERENCES PAGE GUIDE CONTENT"
    r_file = client.post(
        f"/api/documents/conferences/{ev['id']}",
        json={
            "kind": "FILE",
            "title": "Search Conferences Guide",
            "repo": "SEARCH_CONFERENCES",
            "fileName": "search_conferences_guide.txt",
            "contentType": "text/plain",
            "contentBase64": base64.b64encode(guide_bytes).decode("ascii"),
        },
    )
    assert r_file.status_code == 201, r_file.text
    r_link = client.post(
        f"/api/documents/conferences/{ev['id']}",
        json={
            "kind": "LINK",
            "title": "Conference Schedule Sheet",
            "repo": "SEARCH_CONFERENCES",
            "url": "https://example.org/schedule",
        },
    )
    assert r_link.status_code == 201, r_link.text
    # No repo field sent -> must default to GENERAL
    r_general = client.post(
        f"/api/documents/conferences/{ev['id']}",
        json={
            "kind": "FILE",
            "title": "Judge Handbook",
            "fileName": "judge_handbook.txt",
            "contentType": "text/plain",
            "contentBase64": base64.b64encode(b"GENERAL JUDGE HANDBOOK").decode("ascii"),
        },
    )
    assert r_general.status_code == 201, r_general.text

    return {
        "ks_id": ks_id,
        "ev": ev,
        "file_doc": r_file.json(),
        "link_doc": r_link.json(),
        "general_doc": r_general.json(),
        "guide_bytes": guide_bytes,
    }


def test_search_conferences_endpoint_is_public_and_filters_by_repo(client: TestClient) -> None:
    env = _setup_conference_with_search_conferences_docs(client)
    client.post("/api/auth/logout")

    r = client.get("/api/documents/search-conferences")
    assert r.status_code == 200, r.text
    docs = r.json()["documents"]
    assert {d["title"] for d in docs} == {"Search Conferences Guide", "Conference Schedule Sheet"}
    assert all(d["repo"] == "SEARCH_CONFERENCES" for d in docs)
    file_doc = next(d for d in docs if d["kind"] == "FILE")
    assert file_doc["downloadPath"] == f"/api/documents/{env['file_doc']['id']}/download"

    # PUBLIC file documents in the Search Conferences repo download without login
    dl = client.get(f"/api/documents/{env['file_doc']['id']}/download")
    assert dl.status_code == 200
    assert dl.content == env["guide_bytes"]


def test_upload_defaults_repo_to_general_and_admin_listing_includes_repo(client: TestClient) -> None:
    env = _setup_conference_with_search_conferences_docs(client)
    assert env["general_doc"]["repo"] == "GENERAL"
    assert env["file_doc"]["repo"] == "SEARCH_CONFERENCES"

    # The GENERAL control doc stays out of the public Search Conferences listing
    public_titles = {d["title"] for d in client.get("/api/documents/search-conferences").json()["documents"]}
    assert "Judge Handbook" not in public_titles

    # Authenticated admin listing exposes the repo tag on every document
    r = client.get("/api/documents")
    assert r.status_code == 200
    repos = {d["title"]: d["repo"] for d in r.json()["documents"]}
    assert repos["Search Conferences Guide"] == "SEARCH_CONFERENCES"
    assert repos["Conference Schedule Sheet"] == "SEARCH_CONFERENCES"
    assert repos["Judge Handbook"] == "GENERAL"


def test_legacy_documents_without_repo_default_to_general(client: TestClient, tmp_path: Path) -> None:
    env = _setup_conference_with_search_conferences_docs(client)
    # Document metadata is encrypted at rest, so go through the store helpers
    store = client.app.state.store
    meta_path = tmp_path / "data" / "documents" / "conferences" / f"conference_{env['ev']['id']}.json"
    docs = store._read_json(meta_path, [])
    for d in docs:
        d.pop("repo", None)
    store._write_json(meta_path, docs)

    # Legacy records without a repo tag are excluded from the Search Conferences list
    r = client.get("/api/documents/search-conferences")
    assert r.status_code == 200
    assert r.json()["documents"] == []
    # ...and they surface as GENERAL in the authenticated listing
    listing = {d["title"]: d["repo"] for d in client.get("/api/documents").json()["documents"]}
    assert set(listing.values()) == {"GENERAL"}