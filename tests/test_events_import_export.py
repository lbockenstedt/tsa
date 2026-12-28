from __future__ import annotations
import csv
import io
import pytest
from fastapi.testclient import TestClient
from tests.conftest import login_as

EVENT_CSV_HEADERS = "name,level,description,details,location,startsAt,endsAt,category,stateId"


def _create_state(client: TestClient, name: str, code: str) -> int:
    response = client.post("/api/states", json={"name": name, "code": code})
    assert response.status_code == 201
    return response.json()["id"]


def _create_event(client: TestClient, state_id: int, name: str, starts_at: str, **overrides) -> dict:
    payload = {
        "stateId": state_id,
        "name": name,
        "startsAt": starts_at,
        "endsAt": "2099-12-31T17:00:00Z",
    }
    payload.update(overrides)
    response = client.post("/api/events", json=payload)
    assert response.status_code == 201
    return response.json()


def _create_judge(client: TestClient, state_id: int, email: str = "judge@tsa.local") -> None:
    response = client.post("/api/admin/users", json={
        "name": "Judge User",
        "email": email,
        "password": "password123",
        "role": "JUDGE",
        "stateId": state_id,
    })
    assert response.status_code == 201


def test_export_events_csv_admin(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    ks_id = _create_state(client, "Kansas", "KS")
    _create_event(client, ks_id, "Kansas Graphics Design", "2099-05-01T08:00:00Z",
                  level="STATE", description="Design contest", details="Line one\nLine two",
                  location="Topeka", category="PUBLIC")
    _create_event(client, ks_id, "Kansas Coding", "2099-06-01T08:00:00Z",
                  level="REGIONAL", category="RESTRICTED")

    response = client.get("/api/events/export.csv")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert response.headers["content-disposition"] == 'attachment; filename="events.csv"'

    lines = response.text.splitlines()
    assert lines[0] == EVENT_CSV_HEADERS

    rows = list(csv.DictReader(io.StringIO(response.text)))
    assert [row["name"] for row in rows] == ["Kansas Graphics Design", "Kansas Coding"]
    assert rows[0]["level"] == "STATE"
    assert rows[0]["description"] == "Design contest"
    assert rows[0]["details"] == "Line one\nLine two"
    assert rows[0]["location"] == "Topeka"
    assert rows[0]["startsAt"] == "2099-05-01T08:00:00Z"
    assert rows[0]["category"] == "PUBLIC"
    assert int(rows[0]["stateId"]) == ks_id
    assert rows[1]["level"] == "REGIONAL"
    assert rows[1]["category"] == "RESTRICTED"


def test_export_events_csv_non_admin(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    ks_id = _create_state(client, "Kansas", "KS")
    _create_event(client, ks_id, "Kansas Graphics Design", "2099-05-01T08:00:00Z")
    _create_judge(client, ks_id)

    login_as(client, "judge@tsa.local", "password123")
    response = client.get("/api/events/export.csv")
    assert response.status_code == 403


def test_export_events_csv_state_scoped(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    ks_id = _create_state(client, "Kansas", "KS")
    mo_id = _create_state(client, "Missouri", "MO")
    _create_event(client, ks_id, "Kansas Graphics Design", "2099-05-01T08:00:00Z")
    _create_event(client, mo_id, "Missouri Coding", "2099-06-01T08:00:00Z")

    response = client.post("/api/admin/users", json={
        "name": "KS Admin",
        "email": "ks.admin@tsa.local",
        "password": "password123",
        "role": "ADMIN",
        "stateId": ks_id,
    })
    assert response.status_code == 201

    login_as(client, "ks.admin@tsa.local", "password123")
    response = client.get("/api/events/export.csv")
    assert response.status_code == 200
    rows = list(csv.DictReader(io.StringIO(response.text)))
    assert [row["name"] for row in rows] == ["Kansas Graphics Design"]

    # State admin may not export another state's events via the query param
    response = client.get(f"/api/events/export.csv?stateId={mo_id}")
    assert response.status_code == 403


def test_import_events_csv_valid_rows_with_bom(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    ks_id = _create_state(client, "Kansas", "KS")

    csv_text = (
        EVENT_CSV_HEADERS + "\r\n"
        + f"Kansas Graphics Design,STATE,Design contest,,Topeka,2099-05-01T08:00:00Z,2099-05-02T17:00:00Z,PUBLIC,{ks_id}\r\n"
        # Blank level and category -> defaults to STATE / PUBLIC
        + f"Kansas Chapter Meet,,Chapter meet,,Wichita,2099-07-01T08:00:00Z,2099-07-02T17:00:00Z,,{ks_id}\r\n"
    )
    # Excel-style UTF-8 BOM must be tolerated
    file_bytes = b"\xef\xbb\xbf" + csv_text.encode("utf-8")

    response = client.post(
        "/api/events/import",
        files={"file": ("events.csv", file_bytes, "text/csv")},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["created"] == 2
    assert body["errors"] == []
    assert len(body["events"]) == 2

    by_name = {event["name"]: event for event in body["events"]}
    assert by_name["Kansas Graphics Design"]["level"] == "STATE"
    assert by_name["Kansas Graphics Design"]["category"] == "PUBLIC"
    assert by_name["Kansas Chapter Meet"]["level"] == "STATE"
    assert by_name["Kansas Chapter Meet"]["category"] == "PUBLIC"
    for event in body["events"]:
        assert event["stateId"] == ks_id

    # Events were persisted
    listed = client.get("/api/events").json()
    assert {event["name"] for event in listed} >= {"Kansas Graphics Design", "Kansas Chapter Meet"}


def test_import_events_csv_partial_invalid_rows(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    ks_id = _create_state(client, "Kansas", "KS")

    csv_text = (
        EVENT_CSV_HEADERS + "\r\n"
        + f"Valid Event,STATE,,,,2099-05-01T08:00:00Z,2099-05-02T17:00:00Z,PUBLIC,{ks_id}\r\n"
        + f",STATE,Missing name,,Topeka,2099-05-01T08:00:00Z,2099-05-02T17:00:00Z,PUBLIC,{ks_id}\r\n"
        + f"Bad Level,PLANETS,,,,2099-05-01T08:00:00Z,2099-05-02T17:00:00Z,PUBLIC,{ks_id}\r\n"
    )

    response = client.post(
        "/api/events/import",
        files={"file": ("events.csv", csv_text.encode("utf-8"), "text/csv")},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["created"] == 1
    assert len(body["events"]) == 1
    assert body["events"][0]["name"] == "Valid Event"

    # Row numbers are 1-based CSV line numbers (header is row 1)
    assert [error["row"] for error in body["errors"]] == [3, 4]
    assert "name" in body["errors"][0]["error"].lower()
    assert "level" in body["errors"][1]["error"].lower()


def test_import_events_csv_state_admin_cross_state_row(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    ks_id = _create_state(client, "Kansas", "KS")
    mo_id = _create_state(client, "Missouri", "MO")

    response = client.post("/api/admin/users", json={
        "name": "KS Admin",
        "email": "ks.admin@tsa.local",
        "password": "password123",
        "role": "ADMIN",
        "stateId": ks_id,
    })
    assert response.status_code == 201

    login_as(client, "ks.admin@tsa.local", "password123")
    csv_text = (
        EVENT_CSV_HEADERS + "\r\n"
        + f"Kansas Event,STATE,,,,2099-05-01T08:00:00Z,2099-05-02T17:00:00Z,PUBLIC,{ks_id}\r\n"
        + f"Missouri Event,STATE,,,,2099-06-01T08:00:00Z,2099-06-02T17:00:00Z,PUBLIC,{mo_id}\r\n"
    )

    response = client.post(
        "/api/events/import",
        files={"file": ("events.csv", csv_text.encode("utf-8"), "text/csv")},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["created"] == 1
    assert body["events"][0]["name"] == "Kansas Event"
    assert len(body["errors"]) == 1
    assert body["errors"][0]["row"] == 3
    assert "another state" in body["errors"][0]["error"].lower()


def test_import_events_csv_non_admin(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    ks_id = _create_state(client, "Kansas", "KS")
    _create_judge(client, ks_id)

    login_as(client, "judge@tsa.local", "password123")
    csv_text = EVENT_CSV_HEADERS + f"\r\nKansas Event,STATE,,,,2099-05-01T08:00:00Z,2099-05-02T17:00:00Z,PUBLIC,{ks_id}\r\n"
    response = client.post(
        "/api/events/import",
        files={"file": ("events.csv", csv_text.encode("utf-8"), "text/csv")},
    )
    assert response.status_code == 403