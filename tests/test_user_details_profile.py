from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from tests.conftest import login_as


def test_user_detail_get_patch_sync_and_validation(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        "tsa.services.email_scheduler.send_mail",
        lambda to, subject, text, store=None, smtp_override=None: True,
    )

    login_as(client, "admin@tsa.local", "password")
    ks = client.post("/api/states", json={"name": "Kansas", "code": "KS"}).json()
    ks_id = ks["id"]

    # Register a judge with heardFrom, returningJudge, and hasLaptop
    client.post("/api/auth/logout")
    reg = client.post(
        "/api/auth/register",
        json={
            "name": "Jordan Taylor",
            "email": "jordan@ks.local",
            "password": "password123",
            "requestJudge": True,
            "stateId": ks_id,
            "phone": "555-222-3333",
            "chapter": "Wichita Chapter",
            "heardFrom": "Chapter Advisor",
            "returningJudge": True,
            "hasLaptop": True,
        },
    )
    assert reg.status_code == 201
    judge_id = reg.json()["id"]

    # Admin creates an conference + event and judge signs up -> auto-sets initialEmailConfirmation
    login_as(client, "admin@tsa.local", "password")
    start_dt = datetime.now(timezone.utc) + timedelta(days=5)
    end_dt = start_dt + timedelta(hours=3)
    ev = client.post(
        "/api/conferences",
        json={
            "stateId": ks_id,
            "name": "KS State Conference",
            "level": "STATE",
            "location": "Wichita",
            "startsAt": start_dt.isoformat().replace("+00:00", "Z"),
            "endsAt": end_dt.isoformat().replace("+00:00", "Z"),
        },
    ).json()
    sess = client.post(
        "/api/events",
        json={
            "conferenceId": ev["id"],
            "name": "Software Design",
            "location": "Room 10",
            "startsAt": start_dt.isoformat().replace("+00:00", "Z"),
            "endsAt": end_dt.isoformat().replace("+00:00", "Z"),
            "signupClosesAt": (start_dt - timedelta(days=1)).isoformat().replace("+00:00", "Z"),
            "eventType": "COMPETITION",
            "timeSlots": [
                {
                    "startsAt": start_dt.isoformat().replace("+00:00", "Z"),
                    "endsAt": end_dt.isoformat().replace("+00:00", "Z"),
                    "capacity": 5,
                    "room": "Room 10",
                    "judgeCapacity": 2,
                }
            ],
        },
    ).json()

    login_as(client, "jordan@ks.local", "password123")
    su_res = client.post(
        f"/api/events/{sess['id']}/signups",
        json={"role": "JUDGE", "timeSlotId": sess["timeSlots"][0]["id"], "phone": "555-222-3333"},
    )
    assert su_res.status_code == 201

    login_as(client, "admin@tsa.local", "password")
    detail = client.get(f"/api/admin/users/{judge_id}")
    assert detail.status_code == 200
    d = detail.json()
    assert d["firstName"] == "Jordan"
    assert d["lastName"] == "Taylor"
    assert d["phone"] == "555-222-3333"
    assert d["email"] == "jordan@ks.local"
    assert d["heardFrom"] == "Chapter Advisor"
    assert d["returningJudge"] is True
    assert d["hasLaptop"] is True
    assert d["initialEmailConfirmation"] is True
    assert d["finalConfirmation"] is False
    assert d["judgingComplete"] is False
    assert d["generalNotes"] == ""
    assert len(d["signups"]) == 1
    assert d["signups"][0]["eventName"] == "Software Design"

    # PATCH updates name, phone, email, heardFrom, all 5 booleans, and generalNotes
    upd = client.patch(
        f"/api/admin/users/{judge_id}",
        json={
            "firstName": "Jordan",
            "lastName": "Morgan",
            "phone": "555-888-9999",
            "email": "jordan.morgan@ks.local",
            "heardFrom": "TSA Website",
            "returningJudge": False,
            "initialEmailConfirmation": False,
            "hasLaptop": True,
            "finalConfirmation": True,
            "judgingComplete": True,
            "generalNotes": "Experienced robotics judge; prefers morning slots.",
        },
    )
    assert upd.status_code == 200
    u = upd.json()
    assert u["name"] == "Jordan Morgan"
    assert u["firstName"] == "Jordan"
    assert u["lastName"] == "Morgan"
    assert u["phone"] == "555-888-9999"
    assert u["email"] == "jordan.morgan@ks.local"
    assert u["heardFrom"] == "TSA Website"
    assert u["returningJudge"] is False
    assert u["initialEmailConfirmation"] is False
    assert u["hasLaptop"] is True
    assert u["finalConfirmation"] is True
    assert u["judgingComplete"] is True
    assert u["generalNotes"] == "Experienced robotics judge; prefers morning slots."

    # Invalid phone -> 400; duplicate email -> 409
    assert client.patch(f"/api/admin/users/{judge_id}", json={"phone": "12345"}).status_code == 400
    assert client.patch(f"/api/admin/users/{judge_id}", json={"email": "admin@tsa.local"}).status_code == 409


def test_user_detail_rbac_and_state_isolation(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    ks = client.post("/api/states", json={"name": "Kansas", "code": "KS"}).json()
    mo = client.post("/api/states", json={"name": "Missouri", "code": "MO"}).json()

    ks_admin = client.post(
        "/api/admin/users",
        json={"email": "admin@ks.local", "password": "password123", "name": "KS Admin", "role": "ADMIN", "stateId": ks["id"]},
    ).json()
    ks_judge = client.post(
        "/api/admin/users",
        json={"email": "j@ks.local", "password": "password123", "name": "KS Judge", "role": "JUDGE", "stateId": ks["id"]},
    ).json()
    mo_student = client.post(
        "/api/admin/users",
        json={"email": "s@mo.local", "password": "password123", "name": "MO Student", "role": "COMPETITOR", "stateId": mo["id"]},
    ).json()

    # Non-admin cannot view or edit user details
    client.post("/api/auth/logout")
    login_as(client, "j@ks.local", "password123")
    assert client.get(f"/api/admin/users/{ks_judge['id']}").status_code == 403
    assert client.patch(f"/api/admin/users/{ks_judge['id']}", json={"generalNotes": "No"}).status_code == 403

    # State admin can view/edit own state's user, NOT other state's user or global super admin
    login_as(client, "admin@ks.local", "password123")
    assert client.get(f"/api/admin/users/{ks_judge['id']}").status_code == 200
    assert client.patch(f"/api/admin/users/{ks_judge['id']}", json={"finalConfirmation": True}).status_code == 200
    assert client.get(f"/api/admin/users/{mo_student['id']}").status_code == 403
    assert client.patch(f"/api/admin/users/{mo_student['id']}", json={"generalNotes": "Cross-state"}).status_code == 403
    assert client.get("/api/admin/users/1").status_code == 403
    assert client.patch("/api/admin/users/1", json={"generalNotes": "Super admin"}).status_code == 403
    assert ks_admin["id"] > 0
