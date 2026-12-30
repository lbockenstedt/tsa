from __future__ import annotations
import csv
import io
import pytest
from fastapi.testclient import TestClient
from tests.conftest import login_as

EVENT_CSV_HEADERS = (
    "name,level,description,details,location,startsAt,endsAt,category,stateId,judgeSlots,"
    "sessionTitle,sessionType,participationMode,room,slotStartsAt,slotEndsAt,competitorCapacity"
)


def _events_csv(rows: list[dict]) -> str:
    """Build an events CSV whose header matches EVENT_CSV_HEADERS.

    Each row dict maps column names to cell values; absent columns are blank.
    """
    headers = EVENT_CSV_HEADERS.split(",")
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(headers)
    for row in rows:
        writer.writerow([row.get(header, "") for header in headers])
    return buf.getvalue()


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
    graphics_event = _create_event(client, ks_id, "Kansas Graphics Design", "2099-05-01T08:00:00Z",
                  level="STATE", description="Design contest", details="Line one\nLine two",
                  location="Topeka", category="PUBLIC")
    _create_event(client, ks_id, "Kansas Coding", "2099-06-01T08:00:00Z",
                  level="REGIONAL", category="RESTRICTED")

    # judgeSlots is the sum of judgeCapacity across all time slots of all
    # sessions for the event (3 + 4 = 7 here)
    session_response = client.post("/api/sessions", json={
        "eventId": graphics_event["id"],
        "name": "Graphics Design Round",
        "startsAt": "2099-05-01T08:00:00Z",
        "endsAt": "2099-05-01T17:00:00Z",
        "timeSlots": [
            {"startsAt": "2099-05-01T08:00:00Z", "endsAt": "2099-05-01T12:00:00Z",
             "capacity": 10, "room": "Room A", "judgeCapacity": 3},
            {"startsAt": "2099-05-01T13:00:00Z", "endsAt": "2099-05-01T17:00:00Z",
             "capacity": 10, "room": "Room B", "judgeCapacity": 4},
        ],
    })
    assert session_response.status_code == 201

    response = client.get("/api/events/export.csv")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert response.headers["content-disposition"] == 'attachment; filename="events.csv"'

    lines = response.text.splitlines()
    assert lines[0] == EVENT_CSV_HEADERS
    assert "judgeSlots" in lines[0].split(",")

    rows = list(csv.DictReader(io.StringIO(response.text)))
    assert [row["name"] for row in rows] == ["Kansas Graphics Design", "Kansas Coding"]
    assert rows[0]["level"] == "STATE"
    assert rows[0]["description"] == "Design contest"
    assert rows[0]["details"] == "Line one\nLine two"
    assert rows[0]["location"] == "Topeka"
    assert rows[0]["startsAt"] == "2099-05-01 08:00"
    assert rows[0]["category"] == "PUBLIC"
    assert int(rows[0]["stateId"]) == ks_id
    assert rows[0]["judgeSlots"] == "7"
    assert rows[1]["level"] == "REGIONAL"
    assert rows[1]["category"] == "RESTRICTED"
    # An event without sessions exports judgeSlots 0
    assert rows[1]["judgeSlots"] == "0"

    # Session/slot columns describe the first session's first time slot
    assert rows[0]["sessionTitle"] == "Graphics Design Round"
    assert rows[0]["sessionType"] == "COMPETITION"
    assert rows[0]["participationMode"] == "BOTH"
    assert rows[0]["room"] == "Room A"
    assert rows[0]["slotStartsAt"] == "2099-05-01 08:00"
    assert rows[0]["slotEndsAt"] == "2099-05-01 12:00"
    assert rows[0]["competitorCapacity"] == "10"
    # An event without sessions exports blank session/slot columns
    assert rows[1]["sessionTitle"] == ""
    assert rows[1]["sessionType"] == ""
    assert rows[1]["room"] == ""
    assert rows[1]["competitorCapacity"] == ""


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
        # judgeSlots is a session trigger column: these rows create new
        # events, so each event also gets a session with one time slot
        + f"Kansas Graphics Design,STATE,Design contest,,Topeka,2099-05-01T08:00:00Z,2099-05-02T17:00:00Z,PUBLIC,{ks_id},7\r\n"
        # Blank level and category -> defaults to STATE / PUBLIC
        + f"Kansas Chapter Meet,,Chapter meet,,Wichita,2099-07-01T08:00:00Z,2099-07-02T17:00:00Z,,{ks_id},3\r\n"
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
        # judgeSlots triggered creation of one session per event
        assert event["sessionCount"] == 1

    # Events were persisted
    listed = client.get("/api/events").json()
    assert {event["name"] for event in listed} >= {"Kansas Graphics Design", "Kansas Chapter Meet"}


def test_import_events_csv_partial_invalid_rows(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    ks_id = _create_state(client, "Kansas", "KS")

    csv_text = (
        EVENT_CSV_HEADERS + "\r\n"
        + f"Valid Event,STATE,,,,2099-05-01T08:00:00Z,2099-05-02T17:00:00Z,PUBLIC,{ks_id},2\r\n"
        + f",STATE,Missing name,,Topeka,2099-05-01T08:00:00Z,2099-05-02T17:00:00Z,PUBLIC,{ks_id},2\r\n"
        + f"Bad Level,PLANETS,,,,2099-05-01T08:00:00Z,2099-05-02T17:00:00Z,PUBLIC,{ks_id},2\r\n"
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
        + f"Kansas Event,STATE,,,,2099-05-01T08:00:00Z,2099-05-02T17:00:00Z,PUBLIC,{ks_id},2\r\n"
        + f"Missouri Event,STATE,,,,2099-06-01T08:00:00Z,2099-06-02T17:00:00Z,PUBLIC,{mo_id},2\r\n"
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
    csv_text = EVENT_CSV_HEADERS + f"\r\nKansas Event,STATE,,,,2099-05-01T08:00:00Z,2099-05-02T17:00:00Z,PUBLIC,{ks_id},2\r\n"
    response = client.post(
        "/api/events/import",
        files={"file": ("events.csv", csv_text.encode("utf-8"), "text/csv")},
    )
    assert response.status_code == 403


def test_import_events_csv_human_readable_datetimes(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    ks_id = _create_state(client, "Kansas", "KS")

    csv_text = _events_csv([{
        "name": "Readable Event",
        "stateId": str(ks_id),
        # "%Y-%m-%d %H:%M" and "%m/%d/%Y %I:%M %p"
        "startsAt": "2099-05-01 08:00",
        "endsAt": "05/01/2099 05:00 PM",
        # "%Y-%m-%d %I:%M %p" and "%b %d, %Y %I:%M %p" (comma auto-quoted)
        "slotStartsAt": "2099-05-01 9:00 AM",
        "slotEndsAt": "May 01, 2099 11:30 AM",
        "room": "Room 1",
    }])
    response = client.post(
        "/api/events/import",
        files={"file": ("events.csv", csv_text.encode("utf-8"), "text/csv")},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["created"] == 1
    assert body["errors"] == []
    event = body["events"][0]
    # Human-readable cells are normalized to ISO-8601 (UTC) on save
    assert event["startsAt"] == "2099-05-01T08:00:00Z"
    assert event["endsAt"] == "2099-05-01T17:00:00Z"

    sessions = client.get(f"/api/sessions?eventId={event['id']}").json()
    assert len(sessions) == 1
    slot = sessions[0]["timeSlots"][0]
    assert slot["startsAt"] == "2099-05-01T09:00:00Z"
    assert slot["endsAt"] == "2099-05-01T11:30:00Z"


def test_import_events_csv_invalid_datetime_row(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    ks_id = _create_state(client, "Kansas", "KS")

    csv_text = _events_csv([
        {"name": "Bad Date", "stateId": str(ks_id), "startsAt": "somtime"},
    ])
    response = client.post(
        "/api/events/import",
        files={"file": ("events.csv", csv_text.encode("utf-8"), "text/csv")},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["created"] == 0
    assert len(body["errors"]) == 1
    assert body["errors"][0]["row"] == 2
    assert "startsAt" in body["errors"][0]["error"]


# ── judgeCapacity editing on existing sessions ─────────────────────────────

def _create_session_with_slots(client: TestClient, event_id: int) -> dict:
    response = client.post("/api/sessions", json={
        "eventId": event_id,
        "name": "Graphics Design Round",
        "timeSlots": [
            {"startsAt": "2099-05-01T08:00:00Z", "endsAt": "2099-05-01T12:00:00Z",
             "capacity": 10, "room": "Room A", "judgeCapacity": 2},
            {"startsAt": "2099-05-01T13:00:00Z", "endsAt": "2099-05-01T17:00:00Z",
             "capacity": 10, "room": "Room B", "judgeCapacity": 3},
        ],
    })
    assert response.status_code == 201
    return response.json()


def test_patch_slot_judge_capacity_admin(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    ks_id = _create_state(client, "Kansas", "KS")
    event = _create_event(client, ks_id, "Kansas Graphics Design", "2099-05-01T08:00:00Z")
    session = _create_session_with_slots(client, event["id"])
    slot_id = session["timeSlots"][0]["id"]

    response = client.patch(
        f"/api/sessions/{session['id']}/slots/{slot_id}",
        json={"judgeCapacity": 5},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["id"] == slot_id
    assert body["judgeCapacity"] == 5

    # Persisted on the session's time slot
    detail = client.get(f"/api/sessions/{session['id']}").json()
    capacities = {sl["id"]: sl["judgeCapacity"] for sl in detail["timeSlots"]}
    assert capacities[slot_id] == 5
    # The other slot is untouched
    assert capacities[session["timeSlots"][1]["id"]] == 3

    # Negative capacity is rejected (app maps validation errors to 400)
    response = client.patch(
        f"/api/sessions/{session['id']}/slots/{slot_id}",
        json={"judgeCapacity": -1},
    )
    assert response.status_code == 400

    # Unknown slot -> 404
    response = client.patch(
        f"/api/sessions/{session['id']}/slots/999999",
        json={"judgeCapacity": 5},
    )
    assert response.status_code == 404


def test_patch_slot_judge_capacity_non_admin(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    ks_id = _create_state(client, "Kansas", "KS")
    event = _create_event(client, ks_id, "Kansas Graphics Design", "2099-05-01T08:00:00Z")
    session = _create_session_with_slots(client, event["id"])
    slot_id = session["timeSlots"][0]["id"]

    _create_judge(client, ks_id)
    login_as(client, "judge@tsa.local", "password123")
    response = client.patch(
        f"/api/sessions/{session['id']}/slots/{slot_id}",
        json={"judgeCapacity": 5},
    )
    assert response.status_code == 403


def test_patch_slot_judge_capacity_other_state_admin(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    ks_id = _create_state(client, "Kansas", "KS")
    mo_id = _create_state(client, "Missouri", "MO")
    event = _create_event(client, ks_id, "Kansas Graphics Design", "2099-05-01T08:00:00Z")
    session = _create_session_with_slots(client, event["id"])
    slot_id = session["timeSlots"][0]["id"]

    response = client.post("/api/admin/users", json={
        "name": "MO Admin",
        "email": "mo.admin@tsa.local",
        "password": "password123",
        "role": "ADMIN",
        "stateId": mo_id,
    })
    assert response.status_code == 201

    login_as(client, "mo.admin@tsa.local", "password123")
    response = client.patch(
        f"/api/sessions/{session['id']}/slots/{slot_id}",
        json={"judgeCapacity": 5},
    )
    assert response.status_code == 403


# ── CSV import upsert (existing events + judgeSlots overwrite) ─────────────

def test_import_events_csv_updates_existing_event_and_judge_slots(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    ks_id = _create_state(client, "Kansas", "KS")
    event = _create_event(client, ks_id, "Kansas Graphics Design", "2099-05-01T08:00:00Z",
                          level="STATE", description="Old description", location="Topeka")
    session = _create_session_with_slots(client, event["id"])

    csv_text = (
        EVENT_CSV_HEADERS + "\r\n"
        # Same name + stateId -> update instead of create; judgeSlots 4
        # overwrites judgeCapacity on every time slot of the event's sessions
        + f"Kansas Graphics Design,REGIONAL,New description,,Wichita,2099-05-01T08:00:00Z,2099-05-03T17:00:00Z,PUBLIC,{ks_id},4\r\n"
    )
    response = client.post(
        "/api/events/import",
        files={"file": ("events.csv", csv_text.encode("utf-8"), "text/csv")},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["created"] == 0
    assert body["updated"] == 1
    assert body["errors"] == []
    assert body["updatedEvents"][0]["id"] == event["id"]
    assert body["updatedEvents"][0]["level"] == "REGIONAL"
    assert body["updatedEvents"][0]["description"] == "New description"
    assert body["updatedEvents"][0]["location"] == "Wichita"

    # No duplicate event was created
    listed = client.get("/api/events").json()
    assert [e["name"] for e in listed] == ["Kansas Graphics Design"]

    # judgeCapacity overwritten on both time slots
    detail = client.get(f"/api/sessions/{session['id']}").json()
    assert [sl["judgeCapacity"] for sl in detail["timeSlots"]] == [4, 4]

    # A follow-up import with a blank judgeSlots cell leaves capacity alone
    csv_text_blank = (
        EVENT_CSV_HEADERS + "\r\n"
        + f"Kansas Graphics Design,,,,,,,,{ks_id},\r\n"
    )
    response = client.post(
        "/api/events/import",
        files={"file": ("events.csv", csv_text_blank.encode("utf-8"), "text/csv")},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["created"] == 0
    assert body["updated"] == 1
    detail = client.get(f"/api/sessions/{session['id']}").json()
    assert [sl["judgeCapacity"] for sl in detail["timeSlots"]] == [4, 4]


def test_import_events_csv_invalid_judge_slots_row(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    ks_id = _create_state(client, "Kansas", "KS")

    csv_text = (
        EVENT_CSV_HEADERS + "\r\n"
        + f"Kansas Graphics Design,STATE,,,,2099-05-01T08:00:00Z,2099-05-02T17:00:00Z,PUBLIC,{ks_id},abc\r\n"
        + f"Kansas Coding,STATE,,,,2099-06-01T08:00:00Z,2099-06-02T17:00:00Z,PUBLIC,{ks_id},-1\r\n"
    )
    response = client.post(
        "/api/events/import",
        files={"file": ("events.csv", csv_text.encode("utf-8"), "text/csv")},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["created"] == 0
    assert body["updated"] == 0
    assert [error["row"] for error in body["errors"]] == [2, 3]
    assert all("judgeSlots" in error["error"] for error in body["errors"])


# ── CSV import of sessions + time slots ───────────────────────────────────

def test_import_events_csv_creates_event_with_session_and_time_slot(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    ks_id = _create_state(client, "Kansas", "KS")

    csv_text = _events_csv([{
        "name": "Kansas Coding",
        "level": "STATE",
        "location": "Overland Park",
        "startsAt": "2099-06-01T08:00:00Z",
        "endsAt": "2099-06-01T17:00:00Z",
        "category": "PUBLIC",
        "stateId": str(ks_id),
        "sessionTitle": "Round 1",
        "sessionType": "COMPETITION",
        "participationMode": "TEAM",
        "room": "Room 5",
        "slotStartsAt": "2099-06-01T09:00:00Z",
        "slotEndsAt": "2099-06-01T11:00:00Z",
        "competitorCapacity": "12",
    }])
    response = client.post(
        "/api/events/import",
        files={"file": ("events.csv", csv_text.encode("utf-8"), "text/csv")},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["created"] == 1
    assert body["errors"] == []
    event = body["events"][0]
    assert event["name"] == "Kansas Coding"
    assert event["sessionCount"] == 1

    sessions = client.get(f"/api/sessions?eventId={event['id']}").json()
    assert len(sessions) == 1
    session = sessions[0]
    assert session["name"] == "Round 1"
    assert session["sessionType"] == "COMPETITION"
    assert session["participationMode"] == "TEAM"
    assert session["startsAt"] == "2099-06-01T09:00:00Z"
    assert session["endsAt"] == "2099-06-01T11:00:00Z"
    assert len(session["timeSlots"]) == 1
    slot = session["timeSlots"][0]
    assert slot["startsAt"] == "2099-06-01T09:00:00Z"
    assert slot["endsAt"] == "2099-06-01T11:00:00Z"
    assert slot["capacity"] == 12
    assert slot["room"] == "Room 5"
    # The judgeSlots cell was blank -> defaults to 2
    assert slot["judgeCapacity"] == 2


def test_import_events_csv_session_slot_defaults(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    ks_id = _create_state(client, "Kansas", "KS")

    csv_text = _events_csv([{
        "name": "Kansas Graphics",
        "level": "STATE",
        "location": "Topeka",
        "startsAt": "2099-05-01T08:00:00Z",
        "endsAt": "2099-05-01T17:00:00Z",
        "category": "PUBLIC",
        "stateId": str(ks_id),
        # Only `room` is filled: the session is created with all defaults
        "room": "Main Hall",
    }])
    response = client.post(
        "/api/events/import",
        files={"file": ("events.csv", csv_text.encode("utf-8"), "text/csv")},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["created"] == 1
    assert body["errors"] == []
    event = body["events"][0]

    sessions = client.get(f"/api/sessions?eventId={event['id']}").json()
    assert len(sessions) == 1
    session = sessions[0]
    assert session["name"] == "Kansas Graphics Session"
    assert session["sessionType"] == "COMPETITION"
    assert session["participationMode"] == "INDIVIDUAL"
    assert len(session["timeSlots"]) == 1
    slot = session["timeSlots"][0]
    # Slot times fall back to the event's startsAt/endsAt
    assert slot["startsAt"] == "2099-05-01T08:00:00Z"
    assert slot["endsAt"] == "2099-05-01T17:00:00Z"
    assert slot["capacity"] == 10
    assert slot["room"] == "Main Hall"
    assert slot["judgeCapacity"] == 2


def test_import_events_csv_updates_existing_session_time_slots(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    ks_id = _create_state(client, "Kansas", "KS")
    event = _create_event(client, ks_id, "Kansas Graphics Design", "2099-05-01T08:00:00Z")
    session = _create_session_with_slots(client, event["id"])

    csv_text = _events_csv([{
        "name": "Kansas Graphics Design",
        "stateId": str(ks_id),
        "judgeSlots": "5",
        "competitorCapacity": "8",
        "room": "Room Z",
    }])
    response = client.post(
        "/api/events/import",
        files={"file": ("events.csv", csv_text.encode("utf-8"), "text/csv")},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["created"] == 0
    assert body["updated"] == 1
    assert body["errors"] == []

    # The first session's time slots got judgeCapacity/capacity/room applied
    detail = client.get(f"/api/sessions/{session['id']}").json()
    slots = detail["timeSlots"]
    assert [sl["judgeCapacity"] for sl in slots] == [5, 5]
    assert [sl["capacity"] for sl in slots] == [8, 8]
    assert [sl["room"] for sl in slots] == ["Room Z", "Room Z"]


def test_import_events_csv_session_matched_by_title(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    ks_id = _create_state(client, "Kansas", "KS")
    event = _create_event(client, ks_id, "Kansas Coding", "2099-06-01T08:00:00Z")
    first = _create_session_with_slots(client, event["id"])
    second_response = client.post("/api/sessions", json={
        "eventId": event["id"],
        "name": "Interview Room",
        "sessionType": "INTERVIEW",
        "timeSlots": [
            {"startsAt": "2099-06-01T14:00:00Z", "endsAt": "2099-06-01T15:00:00Z",
             "capacity": 1, "room": "Booth 1", "judgeCapacity": 1},
        ],
    })
    assert second_response.status_code == 201
    second = second_response.json()

    csv_text = _events_csv([{
        "name": "Kansas Coding",
        "stateId": str(ks_id),
        "sessionTitle": "Interview Room",
        "judgeSlots": "3",
    }])
    response = client.post(
        "/api/events/import",
        files={"file": ("events.csv", csv_text.encode("utf-8"), "text/csv")},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["created"] == 0
    assert body["updated"] == 1
    assert body["errors"] == []

    # Only the session matching sessionTitle was touched
    first_detail = client.get(f"/api/sessions/{first['id']}").json()
    assert [sl["judgeCapacity"] for sl in first_detail["timeSlots"]] == [2, 3]
    second_detail = client.get(f"/api/sessions/{second['id']}").json()
    assert [sl["judgeCapacity"] for sl in second_detail["timeSlots"]] == [3]


def test_import_events_csv_invalid_session_columns(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    ks_id = _create_state(client, "Kansas", "KS")

    csv_text = _events_csv([
        {"name": "Bad Capacity", "stateId": str(ks_id), "competitorCapacity": "0"},
        {"name": "Bad Type", "stateId": str(ks_id), "sessionType": "PRACTICE"},
        {"name": "Bad Mode", "stateId": str(ks_id), "participationMode": "GROUP"},
    ])
    response = client.post(
        "/api/events/import",
        files={"file": ("events.csv", csv_text.encode("utf-8"), "text/csv")},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["created"] == 0
    assert body["updated"] == 0
    assert [error["row"] for error in body["errors"]] == [2, 3, 4]
    assert "competitorCapacity" in body["errors"][0]["error"]
    assert "sessionType" in body["errors"][1]["error"]
    assert "participationMode" in body["errors"][2]["error"]