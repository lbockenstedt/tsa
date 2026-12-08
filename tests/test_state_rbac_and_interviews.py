from __future__ import annotations
import pytest
from fastapi.testclient import TestClient
from tests.conftest import login_as

def test_state_admin_strict_isolation(client: TestClient):
    # Log in as super admin
    login_as(client, "admin@tsa.local", "password")

    # Super Admin creates State "Kansas" (KS) and "Missouri" (MO)
    response = client.post("/api/states", json={"name": "Kansas", "code": "KS"})
    assert response.status_code == 201
    ks_id = response.json()["id"]

    response = client.post("/api/states", json={"name": "Missouri", "code": "MO"})
    assert response.status_code == 201
    mo_id = response.json()["id"]

    # Super Admin creates ks.admin@tsa.local (role ADMIN, stateId=ks_id)
    response = client.post("/api/admin/users", json={
        "name": "KS Admin",
        "email": "ks.admin@tsa.local",
        "password": "password123",
        "role": "ADMIN",
        "stateId": ks_id
    })
    assert response.status_code == 201

    # Super Admin creates mo.admin@tsa.local (role ADMIN, stateId=mo_id)
    response = client.post("/api/admin/users", json={
        "name": "MO Admin",
        "email": "mo.admin@tsa.local",
        "password": "password123",
        "role": "ADMIN",
        "stateId": mo_id
    })
    assert response.status_code == 201

    # Log in as ks.admin@tsa.local
    login_as(client, "ks.admin@tsa.local", "password123")

    # Creates "Kansas State Event" (level: "STATE") and "Kansas Regional Event" (level: "REGIONAL") -> 201
    response = client.post("/api/events", json={
        "name": "Kansas State Event",
        "level": "STATE",
        "stateId": ks_id,
        "startsAt": "2099-05-01T08:00:00Z",
        "endsAt": "2099-05-02T17:00:00Z"
    })
    assert response.status_code == 201
    ks_event_id = response.json()["id"]

    response = client.post("/api/events", json={
        "name": "Kansas Regional Event",
        "level": "REGIONAL",
        "stateId": ks_id,
        "startsAt": "2099-05-03T08:00:00Z",
        "endsAt": "2099-05-04T17:00:00Z"
    })
    assert response.status_code == 201

    # Creates Kansas student (ks.student@tsa.local) and Kansas judge (ks.judge@tsa.local) -> 201
    response = client.post("/api/admin/users", json={
        "name": "KS Student",
        "email": "ks.student@tsa.local",
        "password": "password123",
        "role": "COMPETITOR",
        "stateId": ks_id
    })
    assert response.status_code == 201

    response = client.post("/api/admin/users", json={
        "name": "KS Judge",
        "email": "ks.judge@tsa.local",
        "password": "password123",
        "role": "JUDGE",
        "stateId": ks_id
    })
    assert response.status_code == 201

    # CANNOT create a new State (POST /api/states) -> 403
    response = client.post("/api/states", json={
        "name": "Nebraska",
        "code": "NE"
    })
    assert response.status_code == 403

    # CANNOT create another ADMIN (POST /api/admin/users with role: "ADMIN") -> 403
    response = client.post("/api/admin/users", json={
        "name": "KS Admin 2",
        "email": "ks.admin2@tsa.local",
        "password": "password123",
        "role": "ADMIN",
        "stateId": ks_id
    })
    assert response.status_code == 403

    # CANNOT access /api/admin/vault or /api/admin/update/status -> 403
    response = client.get("/api/admin/vault")
    assert response.status_code == 403

    response = client.get("/api/admin/update/status")
    assert response.status_code == 403

    # CANNOT create an event in Missouri (stateId=mo_id) -> 403
    response = client.post("/api/events", json={
        "name": "Missouri State Event",
        "level": "STATE",
        "stateId": mo_id,
        "startsAt": "2099-05-05T08:00:00Z",
        "endsAt": "2099-05-06T17:00:00Z"
    })
    assert response.status_code == 403

    # Log in as mo.admin@tsa.local
    login_as(client, "mo.admin@tsa.local", "password123")

    # GET /api/events returns [] (does NOT see Kansas events!)
    response = client.get("/api/events")
    assert response.status_code == 200
    assert response.json() == []

    # GET /api/admin/users does NOT include Kansas users!
    response = client.get("/api/admin/users")
    assert response.status_code == 200
    assert all(user["stateId"] == mo_id for user in response.json())

    # DELETE /api/events/{ks_event_id} -> 403!
    response = client.delete(f"/api/events/{ks_event_id}")
    assert response.status_code == 403

def test_interview_session_enforces_single_booking_per_window(client: TestClient):
    # Log in as super admin
    login_as(client, "admin@tsa.local", "password")

    # Super Admin creates State "Kansas"
    response = client.post("/api/states", json={"name": "Kansas", "code": "KS"})
    assert response.status_code == 201
    ks_id = response.json()["id"]

    # Super Admin creates Event "Kansas State Event"
    response = client.post("/api/events", json={
        "name": "Kansas State Event",
        "level": "STATE",
        "stateId": ks_id,
        "startsAt": "2099-05-01T08:00:00Z",
        "endsAt": "2099-05-02T17:00:00Z"
    })
    assert response.status_code == 201
    event_id = response.json()["id"]

    # Creates two students (s1@ks.local, s2@ks.local) in Kansas
    response = client.post("/api/admin/users", json={
        "name": "Student 1",
        "email": "s1@ks.local",
        "password": "password123",
        "role": "COMPETITOR",
        "stateId": ks_id
    })
    assert response.status_code == 201
    s1_id = response.json()["id"]

    response = client.post("/api/admin/users", json={
        "name": "Student 2",
        "email": "s2@ks.local",
        "password": "password123",
        "role": "COMPETITOR",
        "stateId": ks_id
    })
    assert response.status_code == 201
    s2_id = response.json()["id"]

    # Creates an INTERVIEW session (sessionType: "INTERVIEW", participationMode: "BOTH", empty rubric [], 2 time slots with capacity: 5 supplied in request)
    response = client.post("/api/sessions", json={
        "eventId": event_id,
        "name": "Interview Session",
        "sessionType": "INTERVIEW",
        "participationMode": "BOTH",
        "timeSlots": [
            {"startsAt": "2099-05-01T09:00:00Z", "endsAt": "2099-05-01T09:30:00Z", "capacity": 5, "room": "Room A"},
            {"startsAt": "2099-05-01T09:30:00Z", "endsAt": "2099-05-01T10:00:00Z", "capacity": 5, "room": "Room B"}
        ]
    })
    assert response.status_code == 201
    session_id = response.json()["id"]

    # Assert backend forced capacity == 1 on EVERY interview slot!
    session = client.get(f"/api/sessions/{session_id}").json()
    for slot in session["timeSlots"]:
        assert slot["capacity"] == 1

    # Log in as s1@ks.local: books slot 1 as team "Robo Cats" -> 201
    login_as(client, "s1@ks.local", "password123")
    response = client.post(f"/api/sessions/{session_id}/signups", json={
        "role": "COMPETITOR",
        "timeSlotId": session["timeSlots"][0]["id"],
        "isTeam": True,
        "teamName": "Robo Cats"
    })
    assert response.status_code == 201

    # Log in as s2@ks.local: tries to book the same slot 1 as individual -> 409 (slot already booked!), then books slot 2 -> 201!
    login_as(client, "s2@ks.local", "password123")
    response = client.post(f"/api/sessions/{session_id}/signups", json={
        "role": "COMPETITOR",
        "timeSlotId": session["timeSlots"][0]["id"],
        "isTeam": False
    })
    assert response.status_code == 409

    response = client.post(f"/api/sessions/{session_id}/signups", json={
        "role": "COMPETITOR",
        "timeSlotId": session["timeSlots"][1]["id"],
        "isTeam": False
    })
    assert response.status_code == 201

def test_judge_search_and_slot_allocation(client: TestClient):
    # Log in as super admin
    login_as(client, "admin@tsa.local", "password")

    # Super Admin creates State "Kansas" (KS)
    response = client.post("/api/states", json={"name": "Kansas", "code": "KS"})
    assert response.status_code == 201
    ks_id = response.json()["id"]

    # Super Admin creates Event "Kansas State Event"
    response = client.post("/api/events", json={
        "name": "Kansas State Event",
        "level": "STATE",
        "stateId": ks_id,
        "startsAt": "2099-05-01T08:00:00Z",
        "endsAt": "2099-05-02T17:00:00Z"
    })
    assert response.status_code == 201
    event_id = response.json()["id"]

    # Creates two sessions: "Graphics Design" and "Debate"
    response = client.post("/api/sessions", json={
        "eventId": event_id,
        "name": "Graphics Design",
        "sessionType": "COMPETITION",
        "timeSlots": [
            {
                "room": "Lab 204",
                "startsAt": "2099-05-01T15:00:00Z",
                "endsAt": "2099-05-01T18:00:00Z",
                "capacity": 10,
                "judgeCapacity": 2
            }
        ]
    })
    assert response.status_code == 201
    gd_id = response.json()["id"]
    slot_id = response.json()["timeSlots"][0]["id"]

    response = client.post("/api/sessions", json={
        "eventId": event_id,
        "name": "Debate",
        "sessionType": "COMPETITION",
        "timeSlots": [
            {
                "room": "Room 101",
                "startsAt": "2099-05-01T10:00:00Z",
                "endsAt": "2099-05-01T12:00:00Z",
                "capacity": 10,
                "judgeCapacity": 2
            }
        ]
    })
    assert response.status_code == 201

    # Creates 3 judges
    for i in range(1, 4):
        response = client.post("/api/admin/users", json={
            "name": f"Judge {i}",
            "email": f"judge{i}@ks.local",
            "password": "password123",
            "role": "JUDGE",
            "stateId": ks_id
        })
        assert response.status_code == 201

    # Log in as judge1@ks.local
    login_as(client, "judge1@ks.local", "password123")

    # Search for "Graphics Design" with onlyOpenJudgeSlots=true
    response = client.get(f"/api/sessions?q=Graphics+Design&onlyOpenJudgeSlots=true")
    assert response.status_code == 200
    sessions = response.json()
    assert len(sessions) == 1
    assert sessions[0]["name"] == "Graphics Design"
    assert sessions[0]["openJudgeSlots"] == 2
    assert sessions[0]["availableJudgeSlots"][0]["judgeRemaining"] == 2

    # Sign up for the session
    response = client.post(f"/api/sessions/{gd_id}/signups", json={
        "role": "JUDGE",
        "timeSlotId": slot_id
    })
    assert response.status_code == 201

    # Log in as judge2@ks.local
    login_as(client, "judge2@ks.local", "password123")

    # Search for "Graphics Design" with onlyOpenJudgeSlots=true
    response = client.get(f"/api/sessions?q=Graphics+Design&onlyOpenJudgeSlots=true")
    assert response.status_code == 200
    sessions = response.json()
    assert len(sessions) == 1
    assert sessions[0]["name"] == "Graphics Design"
    assert sessions[0]["openJudgeSlots"] == 1
    assert sessions[0]["availableJudgeSlots"][0]["judgeRemaining"] == 1

    # Sign up for the session
    response = client.post(f"/api/sessions/{gd_id}/signups", json={
        "role": "JUDGE",
        "timeSlotId": slot_id
    })
    assert response.status_code == 201
    signup2_id = response.json()["id"]

    # Log in as judge3@ks.local
    login_as(client, "judge3@ks.local", "password123")

    # Search for "Graphics Design" with onlyOpenJudgeSlots=true
    response = client.get(f"/api/sessions?q=Graphics+Design&onlyOpenJudgeSlots=true")
    assert response.status_code == 200
    sessions = response.json()
    assert len(sessions) == 0

    # Get session details
    response = client.get(f"/api/sessions/{gd_id}")
    assert response.status_code == 200
    session = response.json()
    assert len(session["availableJudgeSlots"]) == 0
    assert session["openJudgeSlots"] == 0

    # Try to sign up for the session
    response = client.post(f"/api/sessions/{gd_id}/signups", json={
        "role": "JUDGE",
        "timeSlotId": slot_id
    })
    assert response.status_code == 409

    # Log in as judge2@ks.local and delete the signup
    login_as(client, "judge2@ks.local", "password123")
    response = client.delete(f"/api/sessions/{gd_id}/signups/{signup2_id}")
    assert response.status_code == 204

    # Log in as judge3@ks.local
    login_as(client, "judge3@ks.local", "password123")

    # Search for "Graphics Design" with onlyOpenJudgeSlots=true
    response = client.get(f"/api/sessions?q=Graphics+Design&onlyOpenJudgeSlots=true")
    assert response.status_code == 200
    sessions = response.json()
    assert len(sessions) == 1
    assert sessions[0]["name"] == "Graphics Design"
    assert sessions[0]["openJudgeSlots"] == 1
