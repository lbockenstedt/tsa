from __future__ import annotations

import base64
import datetime

from fastapi.testclient import TestClient

from tests.conftest import login_as


def _utc_now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _portal_setup(client: TestClient) -> dict:
    """Create a state, one PUBLIC conference with one event, and one protected
    (JUDGE_SIGNED_UP) file document on the conference."""
    login_as(client, "admin@tsa.local", "password")

    now = _utc_now()
    start_iso = (now + datetime.timedelta(days=7)).isoformat()
    end_iso = (now + datetime.timedelta(days=7, hours=3)).isoformat()
    closes_iso = (now + datetime.timedelta(days=6)).isoformat()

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

    priv = client.post(
        f"/api/documents/conferences/{ev['id']}",
        json={
            "kind": "FILE",
            "title": "Private Answer Key",
            "visibility": "JUDGE_SIGNED_UP",
            "fileName": "private_key.txt",
            "contentType": "text/plain",
            "contentBase64": base64.b64encode(b"SECRET ANSWER KEY CONTENT").decode("ascii"),
        },
    )
    assert priv.status_code == 201, priv.text

    return {"ks_id": ks_id, "ev": ev, "sess": sess, "priv": priv.json()}


def test_portal_config_admin_only_and_roundtrip(client: TestClient) -> None:
    # Unauthenticated access is rejected
    assert client.get("/api/admin/portal-config").status_code == 401
    assert client.put("/api/admin/portal-config", json={"releaseAt": ""}).status_code == 401

    login_as(client, "admin@tsa.local", "password")

    r = client.get("/api/admin/portal-config")
    assert r.status_code == 200, r.text
    assert r.json() == {"releaseAt": "", "hasPassword": False, "updatedAt": None}

    future = (_utc_now() + datetime.timedelta(hours=2)).isoformat()
    r_put = client.put(
        "/api/admin/portal-config",
        json={"releaseAt": future, "accessPassword": "portal-secret-123"},
    )
    assert r_put.status_code == 200, r_put.text
    body = r_put.json()
    assert body["releaseAt"] == future
    assert body["hasPassword"] is True
    # The password hash is never exposed through the API
    assert "accessPasswordHash" not in body

    r_get = client.get("/api/admin/portal-config")
    assert r_get.status_code == 200
    assert r_get.json()["releaseAt"] == future
    assert r_get.json()["hasPassword"] is True


def test_portal_overview_is_public_and_lists_conferences_with_events(client: TestClient) -> None:
    env = _portal_setup(client)

    # No release configured yet: overview is public and the gate is open
    client.post("/api/auth/logout")
    r = client.get("/api/portal/overview")
    assert r.status_code == 200, r.text
    overview = r.json()
    assert overview["releaseAt"] == ""
    assert overview["isTimeReached"] is True

    names = [e["name"] for e in overview["conferences"]]
    assert env["ev"]["name"] in names
    conference_entry = next(e for e in overview["conferences"] if e["id"] == env["ev"]["id"])
    assert [s["name"] for s in conference_entry["events"]] == [env["sess"]["name"]]
    assert conference_entry["events"][0]["startsAt"] == env["sess"]["startsAt"]

    # With a future release time configured, the gate reports not reached
    login_as(client, "admin@tsa.local", "password")
    future = (_utc_now() + datetime.timedelta(hours=2)).isoformat()
    r_put = client.put("/api/admin/portal-config", json={"releaseAt": future})
    assert r_put.status_code == 200
    client.post("/api/auth/logout")

    r2 = client.get("/api/portal/overview")
    assert r2.status_code == 200
    assert r2.json()["releaseAt"] == future
    assert r2.json()["isTimeReached"] is False


def test_unlock_rejected_before_release_time(client: TestClient) -> None:
    _portal_setup(client)

    login_as(client, "admin@tsa.local", "password")
    future = (_utc_now() + datetime.timedelta(hours=2)).isoformat()
    r_put = client.put(
        "/api/admin/portal-config",
        json={"releaseAt": future, "accessPassword": "portal-secret-123"},
    )
    assert r_put.status_code == 200
    client.post("/api/auth/logout")

    # Even the correct password is refused while the release time is in the future
    r = client.post("/api/portal/unlock", json={"password": "portal-secret-123"})
    assert r.status_code == 403


def test_unlock_wrong_password_rejected_after_release(client: TestClient) -> None:
    _portal_setup(client)

    login_as(client, "admin@tsa.local", "password")
    past = (_utc_now() - datetime.timedelta(hours=1)).isoformat()
    r_put = client.put(
        "/api/admin/portal-config",
        json={"releaseAt": past, "accessPassword": "portal-secret-123"},
    )
    assert r_put.status_code == 200
    client.post("/api/auth/logout")

    r_wrong = client.post("/api/portal/unlock", json={"password": "not-the-password"})
    assert r_wrong.status_code == 403


def test_unlock_returns_protected_documents_with_valid_password(client: TestClient) -> None:
    env = _portal_setup(client)

    login_as(client, "admin@tsa.local", "password")
    past = (_utc_now() - datetime.timedelta(hours=1)).isoformat()
    r_put = client.put(
        "/api/admin/portal-config",
        json={"releaseAt": past, "accessPassword": "portal-secret-123"},
    )
    assert r_put.status_code == 200
    client.post("/api/auth/logout")

    r = client.post("/api/portal/unlock", json={"password": "portal-secret-123"})
    assert r.status_code == 200, r.text
    docs = r.json()["documents"]
    titles = [d["title"] for d in docs]
    assert "Private Answer Key" in titles
    entry = next(d for d in docs if d["title"] == "Private Answer Key")
    assert entry["visibility"] == "JUDGE_SIGNED_UP"
    assert entry["conferenceName"] == env["ev"]["name"]
    assert entry["downloadPath"] == f"/api/documents/{env['priv']['id']}/download"