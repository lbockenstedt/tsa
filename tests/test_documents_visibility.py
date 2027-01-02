from __future__ import annotations

import base64
import datetime
from typing import Any

from fastapi.testclient import TestClient

from tests.conftest import login_as


def _future_window(days: int = 7) -> tuple[str, str, str]:
    now = datetime.datetime.now(datetime.timezone.utc)
    start_iso = (now + datetime.timedelta(days=days)).isoformat()
    end_iso = (now + datetime.timedelta(days=days, hours=3)).isoformat()
    closes_iso = (now + datetime.timedelta(days=days - 1)).isoformat()
    return start_iso, end_iso, closes_iso


def _setup_conference_with_docs(client: TestClient) -> dict[str, Any]:
    """Create KS state, one conference + event, a judge, a competitor, and one
    PUBLIC plus one JUDGE_SIGNED_UP file document on the conference."""
    start_iso, end_iso, closes_iso = _future_window()
    login_as(client, "admin@tsa.local", "password")

    ks_id = client.post("/api/states", json={"name": "Kansas", "code": "KS"}).json()["id"]
    ev = client.post(
        "/api/conferences",
        json={
            "stateId": ks_id,
            "name": "Kansas State Conference",
            "level": "STATE",
            "location": "Wichita",
            "startsAt": start_iso,
            "endsAt": end_iso,
        },
    ).json()
    sess = client.post(
        "/api/events",
        json={
            "conferenceId": ev["id"],
            "name": "Software Development",
            "location": "Room 101",
            "startsAt": start_iso,
            "endsAt": end_iso,
            "signupClosesAt": closes_iso,
            "eventType": "COMPETITION",
            "participationMode": "TEAM",
            "timeSlots": [
                {"startsAt": start_iso, "endsAt": end_iso, "capacity": 5, "room": "Room 101", "judgeCapacity": 3}
            ],
        },
    ).json()

    for email, name, role in [
        ("judge1@ks.local", "Judge One", "JUDGE"),
        ("comp1@ks.local", "Competitor One", "COMPETITOR"),
    ]:
        r = client.post(
            "/api/admin/users",
            json={"email": email, "password": "password123", "name": name, "role": role, "stateId": ks_id},
        )
        assert r.status_code == 201

    # Default visibility is PUBLIC (no visibility field sent)
    pub_bytes = b"PUBLIC JUDGE HANDBOOK CONTENT"
    r_pub = client.post(
        f"/api/documents/conferences/{ev['id']}",
        json={
            "kind": "FILE",
            "title": "Public Handbook",
            "fileName": "public_handbook.txt",
            "contentType": "text/plain",
            "contentBase64": base64.b64encode(pub_bytes).decode("ascii"),
        },
    )
    assert r_pub.status_code == 201, r_pub.text
    assert r_pub.json()["visibility"] == "PUBLIC"

    # Explicitly private document
    priv_bytes = b"PRIVATE ANSWER KEY CONTENT"
    r_priv = client.post(
        f"/api/documents/conferences/{ev['id']}",
        json={
            "kind": "FILE",
            "title": "Private Answer Key",
            "visibility": "JUDGE_SIGNED_UP",
            "fileName": "private_key.txt",
            "contentType": "text/plain",
            "contentBase64": base64.b64encode(priv_bytes).decode("ascii"),
        },
    )
    assert r_priv.status_code == 201, r_priv.text
    assert r_priv.json()["visibility"] == "JUDGE_SIGNED_UP"

    return {
        "ks_id": ks_id,
        "ev": ev,
        "sess": sess,
        "pub_id": r_pub.json()["id"],
        "priv_id": r_priv.json()["id"],
        "pub_bytes": pub_bytes,
        "priv_bytes": priv_bytes,
    }


def test_public_endpoint_lists_only_public_docs_without_auth(client: TestClient) -> None:
    env = _setup_conference_with_docs(client)
    client.post("/api/auth/logout")

    r = client.get("/api/documents/public")
    assert r.status_code == 200, r.text
    docs = r.json()["documents"]
    assert {d["title"] for d in docs} == {"Public Handbook"}
    assert all(d["visibility"] == "PUBLIC" for d in docs)
    assert docs[0]["conferenceName"] == env["ev"]["name"]
    assert docs[0]["downloadPath"] == f"/api/documents/{env['pub_id']}/download"

    # The authenticated listing endpoint still requires authentication
    assert client.get("/api/documents").status_code == 401


def test_private_doc_hidden_from_unauthenticated_and_non_signed_up(client: TestClient) -> None:
    env = _setup_conference_with_docs(client)

    # Unauthenticated: PUBLIC doc downloads fine, PRIVATE doc is 403
    client.post("/api/auth/logout")
    dl_pub = client.get(f"/api/documents/{env['pub_id']}/download")
    assert dl_pub.status_code == 200
    assert dl_pub.content == env["pub_bytes"]
    assert client.get(f"/api/documents/{env['priv_id']}/download").status_code == 403

    # Competitor (authenticated, no JUDGE signup): only PUBLIC doc listed, PRIVATE download 403
    login_as(client, "comp1@ks.local", "password123")
    r = client.get("/api/documents")
    assert r.status_code == 200
    titles = [d["title"] for d in r.json()["documents"]]
    assert "Public Handbook" in titles
    assert "Private Answer Key" not in titles
    assert client.get(f"/api/documents/{env['priv_id']}/download").status_code == 403
    assert client.get(f"/api/documents/{env['pub_id']}/download").status_code == 200

    # Judge without any signup also cannot see or download the private doc
    login_as(client, "judge1@ks.local", "password123")
    titles = [d["title"] for d in client.get("/api/documents").json()["documents"]]
    assert "Private Answer Key" not in titles
    assert client.get(f"/api/documents/{env['priv_id']}/download").status_code == 403


def test_private_doc_visible_to_signed_up_judge_and_admin(client: TestClient) -> None:
    env = _setup_conference_with_docs(client)

    # Judge signs up as JUDGE for the event inside the conference
    login_as(client, "judge1@ks.local", "password123")
    r_su = client.post(
        f"/api/events/{env['sess']['id']}/signups",
        json={"role": "JUDGE", "timeSlotId": env["sess"]["timeSlots"][0]["id"], "phone": "555-444-1234"},
    )
    assert r_su.status_code == 201, r_su.text

    # Signed-up judge now sees and can download the private document
    titles = [d["title"] for d in client.get("/api/documents").json()["documents"]]
    assert {"Public Handbook", "Private Answer Key"} <= set(titles)
    dl = client.get(f"/api/documents/{env['priv_id']}/download")
    assert dl.status_code == 200
    assert dl.content == env["priv_bytes"]

    # Admin sees all documents regardless of signup
    login_as(client, "admin@tsa.local", "password")
    titles = [d["title"] for d in client.get("/api/documents").json()["documents"]]
    assert {"Public Handbook", "Private Answer Key"} <= set(titles)
    assert client.get(f"/api/documents/{env['priv_id']}/download").status_code == 200

    # Event-scoped private documents follow the same rules
    r_sess = client.post(
        f"/api/documents/events/{env['sess']['id']}",
        json={
            "kind": "LINK",
            "title": "Event Private Link",
            "visibility": "JUDGE_SIGNED_UP",
            "url": "https://example.org/private",
        },
    )
    assert r_sess.status_code == 201
    sess_titles = [
        d["title"]
        for d in client.get(f"/api/documents/events/{env['sess']['id']}").json()["eventDocuments"]
    ]
    assert "Event Private Link" in sess_titles
    pub_titles = [d["title"] for d in client.get("/api/documents/public").json()["documents"]]
    assert "Event Private Link" not in pub_titles