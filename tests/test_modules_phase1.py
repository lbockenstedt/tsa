from __future__ import annotations
import pytest
from fastapi.testclient import TestClient
from tests.conftest import login_as

MODULE_KEYS = {"membership", "registration", "cms", "rubricScore", "examCenter"}


def _create_state(client: TestClient, name: str, code: str) -> int:
    response = client.post("/api/states", json={"name": name, "code": code})
    assert response.status_code == 201
    return response.json()["id"]


def _create_conference(client: TestClient, state_id: int, name: str) -> dict:
    response = client.post("/api/conferences", json={
        "stateId": state_id,
        "name": name,
        "startsAt": "2099-06-01T09:00:00Z",
        "endsAt": "2099-06-01T17:00:00Z",
    })
    assert response.status_code == 201
    return response.json()


def test_module_flags_default_false(client: TestClient):
    response = client.get("/api/modules/status")
    assert response.status_code == 200
    flags = response.json()
    assert set(flags) == MODULE_KEYS
    assert all(value is False for value in flags.values())


def test_membership_and_registration_routes_gated_when_disabled(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    for path in ("/api/chapters", "/api/members", "/api/registrations"):
        response = client.get(path)
        assert response.status_code == 403, f"{path} should be 403 while its module is off"


def test_admin_modules_endpoints_require_auth(client: TestClient):
    assert client.get("/api/admin/modules").status_code == 401
    assert client.put("/api/admin/modules", json={"membership": True}).status_code == 401


def test_enable_membership_module_via_admin(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    response = client.put("/api/admin/modules", json={"membership": True})
    assert response.status_code == 200
    assert response.json() == {"membership": True, "registration": False, "cms": False, "rubricScore": False, "examCenter": False}

    status = client.get("/api/modules/status").json()
    assert status["membership"] is True
    assert status["registration"] is False

    # Membership routes now respond; registration routes stay gated.
    assert client.get("/api/chapters").status_code == 200
    assert client.get("/api/members").status_code == 200
    assert client.get("/api/registrations").status_code == 403

    # Toggling is partial: unspecified keys keep their current values.
    client.put("/api/admin/modules", json={"registration": True})
    status = client.get("/api/modules/status").json()
    assert status["membership"] is True
    assert status["registration"] is True


def test_chapter_crud(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    client.put("/api/admin/modules", json={"membership": True})
    state_id = _create_state(client, "Kansas", "KS")

    created = client.post("/api/chapters", json={"name": "Olathe West", "stateId": state_id, "presidentName": "Sam Example", "email": "pres@olathe.local"})
    assert created.status_code == 201
    chapter = created.json()
    assert chapter["id"] > 0
    assert chapter["name"] == "Olathe West"
    assert chapter["stateId"] == state_id

    listed = client.get("/api/chapters").json()
    assert any(c["id"] == chapter["id"] for c in listed)

    updated = client.patch(f"/api/chapters/{chapter['id']}", json={"presidentName": "Alex Example"})
    assert updated.status_code == 200
    assert updated.json()["presidentName"] == "Alex Example"

    deleted = client.delete(f"/api/chapters/{chapter['id']}")
    assert deleted.status_code == 204
    assert client.get("/api/chapters").json() == []
    assert client.delete(f"/api/chapters/{chapter['id']}").status_code == 404


def test_member_crud_and_csv_import(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    client.put("/api/admin/modules", json={"membership": True})
    state_id = _create_state(client, "Missouri", "MO")
    chapter = client.post("/api/chapters", json={"name": "Parkway", "stateId": state_id}).json()

    created = client.post("/api/members", json={
        "name": "Riley Student",
        "email": "Riley@Student.Local",
        "chapterId": chapter["id"],
        "stateId": state_id,
    })
    assert created.status_code == 201
    member = created.json()
    assert member["email"] == "riley@student.local"  # normalized to lower case
    assert member["chapterId"] == chapter["id"]
    assert member["status"] == "ACTIVE"

    updated = client.patch(f"/api/members/{member['id']}", json={"status": "LAPSED"})
    assert updated.status_code == 200
    assert updated.json()["status"] == "LAPSED"

    # CSV import: existing email is updated, new rows are created, bad rows skipped.
    csv_bytes = (
        "name,email,chapter,stateId\r\n"
        "Riley Student Renewed,riley@student.local,Parkway,\r\n"
        "Morgan Newmember,morgan@student.local,Parkway,\r\n"
        "Bad Row,not-an-email,Parkway,\r\n"
    ).encode("utf-8")
    imported = client.post(
        "/api/members/import",
        files={"file": ("members.csv", csv_bytes, "text/csv")},
    )
    assert imported.status_code == 200
    result = imported.json()
    assert result["imported"] == 2
    assert result["skipped"] == 1
    assert len(result["errors"]) == 1

    members = client.get("/api/members").json()
    by_email = {m["email"]: m for m in members}
    assert by_email["riley@student.local"]["name"] == "Riley Student Renewed"
    assert "morgan@student.local" in by_email

    deleted = client.delete(f"/api/members/{member['id']}")
    assert deleted.status_code == 204
    assert client.delete(f"/api/members/{member['id']}").status_code == 404


def test_registration_crud_with_fee_and_invoice(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    client.put("/api/admin/modules", json={"membership": True, "registration": True})
    state_id = _create_state(client, "Texas", "TX")
    conference = _create_conference(client, state_id, "Texas State Conference")

    # Plain registration: default base fee, no discount.
    created = client.post("/api/registrations", json={
        "conferenceId": conference["id"],
        "name": "Taylor Competitor",
        "email": "taylor@example.local",
    })
    assert created.status_code == 201
    registration = created.json()
    assert registration["baseFee"] == 50.00
    assert registration["discountAmount"] == 0.0
    assert registration["feeTotal"] == 50.00
    assert registration["invoiceNumber"].startswith("INV-")
    assert registration["status"] == "CONFIRMED"
    assert registration["conferenceName"] == "Texas State Conference"

    # Chapter member registration: 10% discount off the base fee.
    client.post("/api/members", json={"name": "Jordan Member", "email": "jordan@example.local", "stateId": state_id})
    member_reg = client.post("/api/registrations", json={
        "conferenceId": conference["id"],
        "name": "Jordan Member",
        "email": "jordan@example.local",
    })
    assert member_reg.status_code == 201
    member_fees = member_reg.json()
    assert member_fees["baseFee"] == 50.00
    assert member_fees["discountAmount"] == 5.00
    assert member_fees["feeTotal"] == 45.00
    assert member_fees["chapterMemberDiscount"] is True

    # Unknown conference is rejected.
    missing = client.post("/api/registrations", json={"conferenceId": 999999, "name": "X", "email": "x@example.local"})
    assert missing.status_code == 404

    # Admin listing works; deleting works.
    listed = client.get("/api/registrations").json()
    assert len(listed) == 2
    deleted = client.delete(f"/api/registrations/{registration['id']}")
    assert deleted.status_code == 204
    assert client.delete(f"/api/registrations/{registration['id']}").status_code == 404


def test_registration_routes_gated_independently(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    # Enable membership only: registration stays 403 even though membership is on.
    client.put("/api/admin/modules", json={"membership": True})
    assert client.get("/api/chapters").status_code == 200
    assert client.get("/api/registrations").status_code == 403

    client.put("/api/admin/modules", json={"membership": False})
    assert client.get("/api/chapters").status_code == 403
    assert client.get("/api/registrations").status_code == 403