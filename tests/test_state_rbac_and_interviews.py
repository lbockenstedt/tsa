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

    # Creates "Kansas State Conference" (level: "STATE") and "Kansas Regional Conference" (level: "REGIONAL") -> 201
    response = client.post("/api/conferences", json={
        "name": "Kansas State Conference",
        "level": "STATE",
        "stateId": ks_id,
        "startsAt": "2099-05-01T08:00:00Z",
        "endsAt": "2099-05-02T17:00:00Z"
    })
    assert response.status_code == 201
    ks_conference_id = response.json()["id"]

    response = client.post("/api/conferences", json={
        "name": "Kansas Regional Conference",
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

    # CANNOT create an conference in Missouri (stateId=mo_id) -> 403
    response = client.post("/api/conferences", json={
        "name": "Missouri State Conference",
        "level": "STATE",
        "stateId": mo_id,
        "startsAt": "2099-05-05T08:00:00Z",
        "endsAt": "2099-05-06T17:00:00Z"
    })
    assert response.status_code == 403

    # Log in as mo.admin@tsa.local
    login_as(client, "mo.admin@tsa.local", "password123")

    # GET /api/conferences returns [] (does NOT see Kansas conferences!)
    response = client.get("/api/conferences")
    assert response.status_code == 200
    assert response.json() == []

    # GET /api/admin/users does NOT include Kansas users!
    response = client.get("/api/admin/users")
    assert response.status_code == 200
    assert all(user["stateId"] == mo_id for user in response.json())

    # DELETE /api/conferences/{ks_conference_id} -> 403!
    response = client.delete(f"/api/conferences/{ks_conference_id}")
    assert response.status_code == 403

def test_interview_event_enforces_single_booking_per_window(client: TestClient):
    # Log in as super admin
    login_as(client, "admin@tsa.local", "password")

    # Super Admin creates State "Kansas"
    response = client.post("/api/states", json={"name": "Kansas", "code": "KS"})
    assert response.status_code == 201
    ks_id = response.json()["id"]

    # Super Admin creates Conference "Kansas State Conference"
    response = client.post("/api/conferences", json={
        "name": "Kansas State Conference",
        "level": "STATE",
        "stateId": ks_id,
        "startsAt": "2099-05-01T08:00:00Z",
        "endsAt": "2099-05-02T17:00:00Z"
    })
    assert response.status_code == 201
    conference_id = response.json()["id"]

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

    # Creates an INTERVIEW event (eventType: "INTERVIEW", participationMode: "BOTH", empty rubric [], 2 time slots with capacity: 5 supplied in request)
    response = client.post("/api/events", json={
        "conferenceId": conference_id,
        "name": "Interview Event",
        "eventType": "INTERVIEW",
        "participationMode": "BOTH",
        "timeSlots": [
            {"startsAt": "2099-05-01T09:00:00Z", "endsAt": "2099-05-01T09:30:00Z", "capacity": 5, "room": "Room A"},
            {"startsAt": "2099-05-01T09:30:00Z", "endsAt": "2099-05-01T10:00:00Z", "capacity": 5, "room": "Room B"}
        ]
    })
    assert response.status_code == 201
    event_id = response.json()["id"]

    # Assert backend forced capacity == 1 on EVERY interview slot!
    event = client.get(f"/api/events/{event_id}").json()
    for slot in event["timeSlots"]:
        assert slot["capacity"] == 1

    # Log in as s1@ks.local: books slot 1 as team "Robo Cats" -> 201
    login_as(client, "s1@ks.local", "password123")
    response = client.post(f"/api/events/{event_id}/signups", json={
        "role": "COMPETITOR",
        "timeSlotId": event["timeSlots"][0]["id"],
        "isTeam": True,
        "teamName": "Robo Cats"
    })
    assert response.status_code == 201

    # Log in as s2@ks.local: tries to book the same slot 1 as individual -> 409 (slot already booked!), then books slot 2 -> 201!
    login_as(client, "s2@ks.local", "password123")
    response = client.post(f"/api/events/{event_id}/signups", json={
        "role": "COMPETITOR",
        "timeSlotId": event["timeSlots"][0]["id"],
        "isTeam": False
    })
    assert response.status_code == 409

    response = client.post(f"/api/events/{event_id}/signups", json={
        "role": "COMPETITOR",
        "timeSlotId": event["timeSlots"][1]["id"],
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

    # Super Admin creates Conference "Kansas State Conference"
    response = client.post("/api/conferences", json={
        "name": "Kansas State Conference",
        "level": "STATE",
        "stateId": ks_id,
        "startsAt": "2099-05-01T08:00:00Z",
        "endsAt": "2099-05-02T17:00:00Z"
    })
    assert response.status_code == 201
    conference_id = response.json()["id"]

    # Creates two events: "Graphics Design" and "Debate"
    response = client.post("/api/events", json={
        "conferenceId": conference_id,
        "name": "Graphics Design",
        "eventType": "COMPETITION",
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

    response = client.post("/api/events", json={
        "conferenceId": conference_id,
        "name": "Debate",
        "eventType": "COMPETITION",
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
    response = client.get(f"/api/events?q=Graphics+Design&onlyOpenJudgeSlots=true")
    assert response.status_code == 200
    events = response.json()
    assert len(events) == 1
    assert events[0]["name"] == "Graphics Design"
    assert events[0]["openJudgeSlots"] == 2
    assert events[0]["availableJudgeSlots"][0]["judgeRemaining"] == 2

    # Sign up for the event
    response = client.post(f"/api/events/{gd_id}/signups", json={
        "role": "JUDGE",
        "timeSlotId": slot_id
    })
    assert response.status_code == 201

    # Log in as judge2@ks.local
    login_as(client, "judge2@ks.local", "password123")

    # Search for "Graphics Design" with onlyOpenJudgeSlots=true
    response = client.get(f"/api/events?q=Graphics+Design&onlyOpenJudgeSlots=true")
    assert response.status_code == 200
    events = response.json()
    assert len(events) == 1
    assert events[0]["name"] == "Graphics Design"
    assert events[0]["openJudgeSlots"] == 1
    assert events[0]["availableJudgeSlots"][0]["judgeRemaining"] == 1

    # Sign up for the event
    response = client.post(f"/api/events/{gd_id}/signups", json={
        "role": "JUDGE",
        "timeSlotId": slot_id
    })
    assert response.status_code == 201
    signup2_id = response.json()["id"]

    # Log in as judge3@ks.local
    login_as(client, "judge3@ks.local", "password123")

    # Search for "Graphics Design" with onlyOpenJudgeSlots=true
    response = client.get(f"/api/events?q=Graphics+Design&onlyOpenJudgeSlots=true")
    assert response.status_code == 200
    events = response.json()
    assert len(events) == 0

    # Get event details
    response = client.get(f"/api/events/{gd_id}")
    assert response.status_code == 200
    event = response.json()
    assert len(event["availableJudgeSlots"]) == 0
    assert event["openJudgeSlots"] == 0

    # Try to sign up for the event
    response = client.post(f"/api/events/{gd_id}/signups", json={
        "role": "JUDGE",
        "timeSlotId": slot_id
    })
    assert response.status_code == 409

    # Log in as judge2@ks.local and delete the signup
    login_as(client, "judge2@ks.local", "password123")
    response = client.delete(f"/api/events/{gd_id}/signups/{signup2_id}")
    assert response.status_code == 204

    # Log in as judge3@ks.local
    login_as(client, "judge3@ks.local", "password123")

    # Search for "Graphics Design" with onlyOpenJudgeSlots=true
    response = client.get(f"/api/events?q=Graphics+Design&onlyOpenJudgeSlots=true")
    assert response.status_code == 200
    events = response.json()
    assert len(events) == 1
    assert events[0]["name"] == "Graphics Design"
    assert events[0]["openJudgeSlots"] == 1

def test_events_judge_browse_and_schedule_filters(client: TestClient):
    # Log in as super admin
    login_as(client, "admin@tsa.local", "password")

    # Super Admin creates State "Iowa" (IA)
    response = client.post("/api/states", json={"name": "Iowa", "code": "IA"})
    assert response.status_code == 201
    ia_id = response.json()["id"]

    # Super Admin creates ia.admin@tsa.local (role ADMIN, stateId=ia_id)
    response = client.post("/api/admin/users", json={
        "name": "IA Admin",
        "email": "ia.admin@tsa.local",
        "password": "password123",
        "role": "ADMIN",
        "stateId": ia_id
    })
    assert response.status_code == 201

    # Log in as ia.admin@tsa.local
    login_as(client, "ia.admin@tsa.local", "password123")

    # Create two Iowa conferences: Robotics and Webmaster
    response = client.post("/api/conferences", json={
        "name": "Robotics",
        "level": "STATE",
        "stateId": ia_id,
        "startsAt": "2099-06-10T08:00:00Z",
        "endsAt": "2099-06-11T18:00:00Z"
    })
    assert response.status_code == 201
    robotics_id = response.json()["id"]

    response = client.post("/api/conferences", json={
        "name": "Webmaster",
        "level": "STATE",
        "stateId": ia_id,
        "startsAt": "2099-06-11T08:00:00Z",
        "endsAt": "2099-06-11T18:00:00Z"
    })
    assert response.status_code == 201
    webmaster_id = response.json()["id"]

    # Create judge user ia.judge@tsa.local
    response = client.post("/api/admin/users", json={
        "name": "IA Judge",
        "email": "ia.judge@tsa.local",
        "password": "password123",
        "role": "JUDGE",
        "stateId": ia_id
    })
    assert response.status_code == 201

    # Create two open competition events
    response = client.post("/api/events", json={
        "conferenceId": robotics_id,
        "name": "Robotics Prelims",
        "eventType": "COMPETITION",
        "timeSlots": [
            {
                "room": "Room 101",
                "startsAt": "2099-06-10T09:00:00Z",
                "endsAt": "2099-06-10T11:00:00Z",
                "capacity": 10,
                "judgeCapacity": 2
            }
        ]
    })
    assert response.status_code == 201

    response = client.post("/api/events", json={
        "conferenceId": webmaster_id,
        "name": "Webmaster Finals",
        "eventType": "COMPETITION",
        "timeSlots": [
            {
                "room": "Room 202",
                "startsAt": "2099-06-11T14:30:00Z",
                "endsAt": "2099-06-11T16:30:00Z",
                "capacity": 10,
                "judgeCapacity": 1
            }
        ]
    })
    assert response.status_code == 201

    # Log in as ia.judge@tsa.local
    login_as(client, "ia.judge@tsa.local", "password123")

    # GET /api/conferences returns both conferences for browsing
    response = client.get("/api/conferences")
    assert response.status_code == 200
    conferences = response.json()
    conference_names = {e["name"] for e in conferences}
    assert "Robotics" in conference_names
    assert "Webmaster" in conference_names

    # GET /api/events?onlyOpenJudgeSlots=true (no q) returns both open judge events
    response = client.get("/api/events?onlyOpenJudgeSlots=true")
    assert response.status_code == 200
    events = response.json()
    assert len(events) == 2

    # Filter by date=2099-06-11 returns only Webmaster Finals
    response = client.get("/api/events?onlyOpenJudgeSlots=true&date=2099-06-11")
    assert response.status_code == 200
    events = response.json()
    assert len(events) == 1
    assert events[0]["name"] == "Webmaster Finals"

    # Filter by schedule=14:30 returns only Webmaster Finals
    response = client.get("/api/events?onlyOpenJudgeSlots=true&schedule=14:30")
    assert response.status_code == 200
    events = response.json()
    assert len(events) == 1
    assert events[0]["name"] == "Webmaster Finals"

    # Filter by schedule=Room+202 returns only Webmaster Finals
    response = client.get("/api/events?onlyOpenJudgeSlots=true&schedule=Room+202")
    assert response.status_code == 200
    events = response.json()
    assert len(events) == 1
    assert events[0]["name"] == "Webmaster Finals"

    # Filter by schedule=19:00 returns []
    response = client.get("/api/events?onlyOpenJudgeSlots=true&schedule=19:00")
    assert response.status_code == 200
    events = response.json()
    assert events == []

    # Combined date + schedule: date=2099-06-11 & schedule=19:00 returns [] (AND semantics)
    response = client.get("/api/events?onlyOpenJudgeSlots=true&date=2099-06-11&schedule=19:00")
    assert response.status_code == 200
    events = response.json()
    assert events == []

    # Combined date + schedule: date=2099-06-11 & schedule=14:30 returns [Webmaster Finals]
    response = client.get("/api/events?onlyOpenJudgeSlots=true&date=2099-06-11&schedule=14:30")
    assert response.status_code == 200
    events = response.json()
    assert len(events) == 1
    assert events[0]["name"] == "Webmaster Finals"


def test_public_judge_schedule_auto_approve_and_admin_deny(client: TestClient):
    # Admin creates state, conference, event
    login_as(client, "admin@tsa.local", "password")

    r = client.post("/api/states", json={"name": "Nebraska", "code": "NE"})
    assert r.status_code == 201
    ne_id = r.json()["id"]

    r = client.post("/api/conferences", json={"name": "Coding", "level": "STATE", "stateId": ne_id, "startsAt": "2099-07-01T08:00:00Z", "endsAt": "2099-07-01T18:00:00Z"})
    assert r.status_code == 201
    ev_id = r.json()["id"]

    r = client.post("/api/events", json={
        "conferenceId": ev_id,
        "name": "Coding Judging",
        "eventType": "COMPETITION",
        "timeSlots": [
            {
                "room": "Lab 1",
                "startsAt": "2099-07-01T10:00:00Z",
                "endsAt": "2099-07-01T12:00:00Z",
                "capacity": 10,
                "judgeCapacity": 1,
            }
        ],
    })
    assert r.status_code == 201
    sid = r.json()["id"]
    slot_id = r.json()["timeSlots"][0]["id"]

    # Log out
    client.post("/api/auth/logout")

    # Logged out: protected endpoints return 401
    r = client.get("/api/conferences")
    assert r.status_code == 401
    r = client.get("/api/events")
    assert r.status_code == 401

    # Logged out: public endpoints work
    r = client.get("/api/conferences/public")
    assert r.status_code == 200
    assert any(e["name"] == "Coding" for e in r.json())

    r = client.get("/api/events/public?onlyOpenJudgeSlots=true&date=2099-07-01&schedule=Lab+1")
    assert r.status_code == 200
    public_events = r.json()
    assert len(public_events) == 1
    s = public_events[0]
    assert s["name"] == "Coding Judging"
    assert "signups" not in s
    assert "assignments" not in s
    assert s["openJudgeSlots"] == 1

    # Register a new judge (logged out)
    r = client.post("/api/auth/register", json={
        "email": "new.judge@ne.local",
        "password": "password123",
        "name": "New Judge",
        "role": "JUDGE",
        "requestJudge": True,
        "stateId": ne_id,
    })
    assert r.status_code == 201
    assert r.json()["role"] == "JUDGE"
    assert r.json()["judgeRequested"] is False

    # Immediately sign up as judge (cookie set by register)
    r = client.post(f"/api/events/{sid}/signups", json={"role": "JUDGE", "timeSlotId": slot_id})
    assert r.status_code == 201
    assert r.json()["approved"] is True
    signup_id = r.json()["id"]

    # Admin logs in and verifies
    login_as(client, "admin@tsa.local", "password")

    r = client.get(f"/api/events?conferenceId={ev_id}")
    assert r.status_code == 200
    judge_signups = r.json()[0]["judgeSignups"]
    matching = [js for js in judge_signups if js["id"] == signup_id]
    assert len(matching) == 1
    assert matching[0]["approved"] is True
    assert matching[0]["userEmail"] == "new.judge@ne.local"

    # Admin denies the judge signup
    r = client.post(f"/api/events/{sid}/signups/{signup_id}/reject")
    assert r.status_code == 204

    # Public endpoint shows openJudgeSlots == 1 again
    client.post("/api/auth/logout")
    r = client.get(f"/api/events/public?conferenceId={ev_id}")
    assert r.status_code == 200
    assert r.json()[0]["openJudgeSlots"] == 1


def test_judge_last_slot_15min_hold_lock_and_expiry(client: TestClient):
    # Admin creates state, conference, event with 2 judge slots
    login_as(client, "admin@tsa.local", "password")

    r = client.post("/api/states", json={"name": "Texas", "code": "TX"})
    assert r.status_code == 201
    tx_id = r.json()["id"]

    r = client.post("/api/conferences", json={"name": "CAD", "level": "STATE", "stateId": tx_id, "startsAt": "2099-08-01T08:00:00Z", "endsAt": "2099-08-01T18:00:00Z"})
    assert r.status_code == 201
    ev_id = r.json()["id"]

    r = client.post("/api/events", json={
        "conferenceId": ev_id,
        "name": "CAD Judging",
        "eventType": "COMPETITION",
        "timeSlots": [
            {
                "room": "Lab 1",
                "startsAt": "2099-08-01T10:00:00Z",
                "endsAt": "2099-08-01T12:00:00Z",
                "capacity": 10,
                "judgeCapacity": 2,
            }
        ],
    })
    assert r.status_code == 201
    sid = r.json()["id"]
    slot_id = r.json()["timeSlots"][0]["id"]

    r = client.post("/api/admin/users", json={"name": "Judge One", "email": "judge1@tx.local", "password": "password123", "role": "JUDGE", "stateId": tx_id})
    assert r.status_code == 201
    r = client.post("/api/admin/users", json={"name": "Judge Two", "email": "judge2@tx.local", "password": "password123", "role": "JUDGE", "stateId": tx_id})
    assert r.status_code == 201

    # With 2 open slots left, hold request does not lock
    r = client.post(f"/api/events/{sid}/judge-holds", json={"timeSlotId": slot_id, "holdToken": "visitor-a-token"})
    assert r.status_code == 200
    assert r.json()["locked"] is False

    # judge1 signs up -> leaves 1 slot remaining
    login_as(client, "judge1@tx.local", "password123")
    r = client.post(f"/api/events/{sid}/signups", json={"role": "JUDGE", "timeSlotId": slot_id})
    assert r.status_code == 201
    client.post("/api/auth/logout")

    # Visitor A locks the last slot
    r = client.post(f"/api/events/{sid}/judge-holds", json={"timeSlotId": slot_id, "holdToken": "visitor-a-token"})
    assert r.status_code == 200
    body = r.json()
    assert body["locked"] is True
    assert body["expiresAt"]
    assert 890 <= body["remainingSeconds"] <= 900

    # Visitor B cannot lock the held slot
    r = client.post(f"/api/events/{sid}/judge-holds", json={"timeSlotId": slot_id, "holdToken": "visitor-b-token"})
    assert r.status_code == 409

    # Public view for Visitor B: slot appears full, no hold leakage
    r = client.get("/api/events/public?onlyOpenJudgeSlots=false&holdToken=visitor-b-token")
    assert r.status_code == 200
    s = next(x for x in r.json() if x["id"] == sid)
    sl = next(x for x in s["timeSlots"] if x["id"] == slot_id)
    assert sl["judgeRemaining"] == 0
    assert sl["heldByOther"] is True
    assert sl["heldByMe"] is False
    assert "judgeSlotHolds" not in s
    assert "visitor-a-token" not in str(s)

    # judge2 cannot sign up while slot is held by Visitor A
    login_as(client, "judge2@tx.local", "password123")
    r = client.post(f"/api/events/{sid}/signups", json={"role": "JUDGE", "timeSlotId": slot_id, "holdToken": "visitor-b-token"})
    assert r.status_code == 409
    client.post("/api/auth/logout")

    # Public view for Visitor A: heldByMe, remaining 1
    r = client.get("/api/events/public?holdToken=visitor-a-token")
    assert r.status_code == 200
    s = next(x for x in r.json() if x["id"] == sid)
    sl = next(x for x in s["timeSlots"] if x["id"] == slot_id)
    assert sl["judgeRemaining"] == 1
    assert sl["heldByMe"] is True

    # Visitor A releases early
    r = client.post(f"/api/events/{sid}/judge-holds/release", json={"timeSlotId": slot_id, "holdToken": "visitor-a-token"})
    assert r.status_code == 200
    assert r.json()["released"] is True

    # Visitor A re-locks, then judge2 signs up with that hold token
    r = client.post(f"/api/events/{sid}/judge-holds", json={"timeSlotId": slot_id, "holdToken": "visitor-a-token"})
    assert r.status_code == 200
    assert r.json()["locked"] is True

    login_as(client, "judge2@tx.local", "password123")
    r = client.post(f"/api/events/{sid}/signups", json={"role": "JUDGE", "timeSlotId": slot_id, "holdToken": "visitor-a-token"})
    assert r.status_code == 201
    assert r.json()["approved"] is True
    client.post("/api/auth/logout")

    login_as(client, "admin@tsa.local", "password")

    # Expired hold pruning: new event with 1 judge slot and an expired hold
    r = client.post("/api/events", json={
        "conferenceId": ev_id,
        "name": "Robotics Final",
        "eventType": "COMPETITION",
        "timeSlots": [
            {
                "room": "Lab 2",
                "startsAt": "2099-08-01T13:00:00Z",
                "endsAt": "2099-08-01T15:00:00Z",
                "capacity": 10,
                "judgeCapacity": 1,
            }
        ],
    })
    assert r.status_code == 201
    sid2 = r.json()["id"]
    slot_id2 = r.json()["timeSlots"][0]["id"]

    store = client.app.state.store
    event2 = store.get_event(sid2)
    event2["judgeSlotHolds"] = [
        {
            "timeSlotId": slot_id2,
            "holdToken": "expired-token",
            "createdAt": "2020-01-01T00:00:00Z",
            "expiresAt": "2020-01-01T00:00:00Z",
        }
    ]
    store.save_event(event2)
    client.post("/api/auth/logout")

    # A fresh visitor can immediately lock the slot (expired hold pruned)
    r = client.post(f"/api/events/{sid2}/judge-holds", json={"timeSlotId": slot_id2, "holdToken": "fresh-token"})
    assert r.status_code == 200
    assert r.json()["locked"] is True


def test_judge_phone_validation_storage_and_admin_visibility(client: TestClient):
    login_as(client, "admin@tsa.local", "password")

    r = client.post("/api/states", json={"name": "Ohio", "code": "OH"})
    assert r.status_code == 201
    oh_id = r.json()["id"]

    r = client.post("/api/conferences", json={
        "name": "Robotics",
        "level": "STATE",
        "stateId": oh_id,
        "startsAt": "2099-09-01T08:00:00Z",
        "endsAt": "2099-09-01T18:00:00Z"
    })
    assert r.status_code == 201
    ev_id = r.json()["id"]

    r = client.post("/api/events", json={
        "conferenceId": ev_id,
        "name": "Robotics Judging",
        "eventType": "COMPETITION",
        "timeSlots": [
            {
                "room": "Lab 1",
                "startsAt": "2099-09-01T10:00:00Z",
                "endsAt": "2099-09-01T12:00:00Z",
                "capacity": 10,
                "judgeCapacity": 2,
            }
        ],
    })
    assert r.status_code == 201
    sid = r.json()["id"]
    slot_id = r.json()["timeSlots"][0]["id"]
    client.post("/api/auth/logout")

    # Invalid phone formats on register -> 422
    for i, bad_phone in enumerate(["5554441234", "(555) 444-1234", "555-44-1234", "abc-def-ghij", ""]):
        r = client.post("/api/auth/register", json={
            "email": f"bad{i}@oh.local",
            "password": "password123",
            "name": "Bad Phone",
            "phone": bad_phone,
        })
        assert r.status_code == 400, f"expected 400 for phone {bad_phone!r}"
        assert "555-444-1234" in str(r.json())

    # Valid register with phone -> 201, phone echoed back
    r = client.post("/api/auth/register", json={
        "email": "oh.judge@oh.local",
        "password": "password123",
        "name": "Ohio Judge",
        "role": "JUDGE",
        "stateId": oh_id,
        "phone": "555-444-1234",
    })
    assert r.status_code == 201
    assert r.json()["phone"] == "555-444-1234"

    r = client.get("/api/auth/me")
    assert r.status_code == 200
    assert r.json()["phone"] == "555-444-1234"

    # Invalid phone on signup -> 422
    r = client.post(f"/api/events/{sid}/signups", json={"role": "JUDGE", "timeSlotId": slot_id, "phone": "555.444.1234"})
    assert r.status_code == 400
    assert "555-444-1234" in str(r.json())

    # Valid signup with phone -> 201, phone echoed back
    r = client.post(f"/api/events/{sid}/signups", json={"role": "JUDGE", "timeSlotId": slot_id, "phone": "555-444-1234"})
    assert r.status_code == 201
    assert r.json()["phone"] == "555-444-1234"
    client.post("/api/auth/logout")

    # Admin visibility: event list shows judge phone; CSV export includes it
    login_as(client, "admin@tsa.local", "password")
    r = client.get(f"/api/events?conferenceId={ev_id}")
    assert r.status_code == 200
    s = next(x for x in r.json() if x["id"] == sid)
    assert s["judgeSignups"][0]["userPhone"] == "555-444-1234"

    r = client.get(f"/api/events/{sid}/signups/export.csv")
    assert r.status_code == 200
    assert "Phone" in r.text
    assert "555-444-1234" in r.text
    client.post("/api/auth/logout")

    # Public events must not leak phone PII
    r = client.get("/api/events/public")
    assert r.status_code == 200
    assert "555-444-1234" not in r.text


def test_conference_categories_restricted_and_org_filtered_urls(client: TestClient):
    login_as(client, "admin@tsa.local", "password")

    # Create state Florida
    r = client.post("/api/states", json={"name": "Florida", "code": "FL"})
    assert r.status_code == 201
    fl_id = r.json()["id"]

    # Create 3 conferences in FL
    r = client.post("/api/conferences", json={
        "name": "Public Alpha",
        "level": "STATE",
        "stateId": fl_id,
        "category": "PUBLIC",
        "startsAt": "2099-10-01T08:00:00Z",
        "endsAt": "2099-10-01T18:00:00Z",
    })
    assert r.status_code == 201
    alpha_id = r.json()["id"]

    r = client.post("/api/conferences", json={
        "name": "Public Beta",
        "level": "STATE",
        "stateId": fl_id,
        "category": "PUBLIC",
        "startsAt": "2099-10-02T08:00:00Z",
        "endsAt": "2099-10-02T18:00:00Z",
    })
    assert r.status_code == 201
    beta_id = r.json()["id"]

    r = client.post("/api/conferences", json={
        "name": "Admin Secret",
        "level": "STATE",
        "stateId": fl_id,
        "category": "RESTRICTED",
        "startsAt": "2099-10-03T08:00:00Z",
        "endsAt": "2099-10-03T18:00:00Z",
    })
    assert r.status_code == 201
    restricted_id = r.json()["id"]

    # Create judge events for each conference
    r = client.post("/api/events", json={
        "conferenceId": alpha_id,
        "name": "Alpha Judging",
        "eventType": "COMPETITION",
        "timeSlots": [
            {"room": "Room A", "startsAt": "2099-10-01T09:00:00Z", "endsAt": "2099-10-01T12:00:00Z", "capacity": 10, "judgeCapacity": 2}
        ],
    })
    assert r.status_code == 201
    alpha_sid = r.json()["id"]
    alpha_slot = r.json()["timeSlots"][0]["id"]

    r = client.post("/api/events", json={
        "conferenceId": beta_id,
        "name": "Beta Judging",
        "eventType": "COMPETITION",
        "timeSlots": [
            {"room": "Room B", "startsAt": "2099-10-02T09:00:00Z", "endsAt": "2099-10-02T12:00:00Z", "capacity": 10, "judgeCapacity": 2}
        ],
    })
    assert r.status_code == 201
    beta_sid = r.json()["id"]
    beta_slot = r.json()["timeSlots"][0]["id"]

    r = client.post("/api/events", json={
        "conferenceId": restricted_id,
        "name": "Secret Judging",
        "eventType": "COMPETITION",
        "timeSlots": [
            {"room": "Room C", "startsAt": "2099-10-03T09:00:00Z", "endsAt": "2099-10-03T12:00:00Z", "capacity": 10, "judgeCapacity": 2}
        ],
    })
    assert r.status_code == 201
    restricted_sid = r.json()["id"]
    restricted_slot = r.json()["timeSlots"][0]["id"]

    # Create regular judge
    r = client.post("/api/admin/users", json={
        "name": "Free Judge",
        "email": "free.judge@fl.local",
        "password": "password123",
        "role": "JUDGE",
        "stateId": fl_id,
    })
    assert r.status_code == 201

    # --- Anonymous access checks ---
    client.post("/api/auth/logout")

    r = client.get("/api/conferences/public")
    assert r.status_code == 200
    names = [e["name"] for e in r.json()]
    assert "Public Alpha" in names
    assert "Public Beta" in names
    assert "Admin Secret" not in names

    r = client.get("/api/events/public")
    assert r.status_code == 200
    snames = [s["name"] for s in r.json()]
    assert "Alpha Judging" in snames
    assert "Beta Judging" in snames
    assert "Secret Judging" not in snames

    r = client.post(f"/api/events/{restricted_sid}/judge-holds", json={"timeSlotId": restricted_slot, "holdToken": "anon-tok"})
    assert r.status_code == 403

    # --- Regular judge (free.judge@fl.local) checks ---
    login_as(client, "free.judge@fl.local", "password123")

    r = client.get("/api/conferences")
    assert r.status_code == 200
    enames = [e["name"] for e in r.json()]
    assert "Admin Secret" not in enames

    r = client.get("/api/events")
    assert r.status_code == 200
    ssnames = [s["name"] for s in r.json()]
    assert "Secret Judging" not in ssnames

    r = client.get(f"/api/conferences/{restricted_id}")
    assert r.status_code == 403

    r = client.get(f"/api/events/{restricted_sid}")
    assert r.status_code == 403

    r = client.post(f"/api/events/{restricted_sid}/signups", json={"role": "JUDGE", "timeSlotId": restricted_slot, "phone": "555-444-1234"})
    assert r.status_code == 403

    # --- Admin checks ---
    client.post("/api/auth/logout")
    login_as(client, "admin@tsa.local", "password")

    r = client.get("/api/conferences")
    assert r.status_code == 200
    anames = [e["name"] for e in r.json()]
    assert "Admin Secret" in anames

    r = client.post(f"/api/events/{restricted_sid}/signups", json={"role": "JUDGE", "timeSlotId": restricted_slot, "phone": "555-444-1234"})
    assert r.status_code == 201

    # Org with restricted conference -> 400
    r = client.post("/api/organizations", json={"name": "Bad Org", "stateId": fl_id, "allowedEventIds": [restricted_id]})
    assert r.status_code == 400

    # Org with public conference -> 201
    r = client.post("/api/organizations", json={"name": "Acme Corp", "stateId": fl_id, "allowedEventIds": [alpha_id]})
    assert r.status_code == 201
    org_id = r.json()["id"]
    token = r.json()["token"]
    assert r.json()["sharePath"] == f"/#/judge/org/{token}"

    # --- Anonymous org token checks ---
    client.post("/api/auth/logout")

    r = client.get(f"/api/organizations/by-token/{token}")
    assert r.status_code == 200
    assert r.json()["name"] == "Acme Corp"

    r = client.get(f"/api/conferences/public?orgToken={token}")
    assert r.status_code == 200
    onames = [e["name"] for e in r.json()]
    assert onames == ["Public Alpha"]

    r = client.get(f"/api/events/public?orgToken={token}")
    assert r.status_code == 200
    osnames = [s["name"] for s in r.json()]
    assert osnames == ["Alpha Judging"]

    # --- Register via org link ---
    r = client.post("/api/auth/register", json={
        "email": "acme.judge@fl.local",
        "password": "password123",
        "name": "Acme Judge",
        "role": "JUDGE",
        "phone": "555-444-1234",
        "orgToken": token,
    })
    assert r.status_code == 201
    assert r.json()["chapter"] == "Acme Corp"
    assert r.json()["organizationId"] == org_id
    assert r.json()["organizationName"] == "Acme Corp"

    # Sign up for alpha_sid -> 201
    r = client.post(f"/api/events/{alpha_sid}/signups", json={"role": "JUDGE", "timeSlotId": alpha_slot, "phone": "555-444-1234"})
    assert r.status_code == 201
    assert r.json()["chapter"] == "Acme Corp"

    # Sign up for beta_sid -> 403
    r = client.post(f"/api/events/{beta_sid}/signups", json={"role": "JUDGE", "timeSlotId": beta_slot, "phone": "555-444-1234"})
    assert r.status_code == 403

    # --- Acme judge generic endpoints ---
    client.post("/api/auth/logout")
    login_as(client, "acme.judge@fl.local", "password123")

    r = client.get("/api/conferences")
    assert r.status_code == 200
    ge_names = [e["name"] for e in r.json()]
    assert ge_names == ["Public Alpha"]

    r = client.get("/api/events")
    assert r.status_code == 200
    gs_names = [s["name"] for s in r.json()]
    assert gs_names == ["Alpha Judging"]

    # --- Admin expands org allowed conferences ---
    client.post("/api/auth/logout")
    login_as(client, "admin@tsa.local", "password")

    r = client.patch(f"/api/organizations/{org_id}", json={"allowedEventIds": [alpha_id, beta_id]})
    assert r.status_code == 200

    # --- Acme judge now sees both public conferences ---
    client.post("/api/auth/logout")
    login_as(client, "acme.judge@fl.local", "password123")

    r = client.get("/api/conferences")
    assert r.status_code == 200
    final_names = [e["name"] for e in r.json()]
    assert "Public Alpha" in final_names
    assert "Public Beta" in final_names
    assert "Admin Secret" not in final_names


def test_org_conference_and_individual_conference_event_filtering(client: TestClient):
    login_as(client, "admin@tsa.local", "password")

    # Create state Georgia
    r = client.post("/api/states", json={"name": "Georgia", "code": "GA"})
    assert r.status_code == 201
    ga_id = r.json()["id"]

    # Create 1 PUBLIC conference
    r = client.post("/api/conferences", json={
        "name": "GA State Conference",
        "level": "STATE",
        "stateId": ga_id,
        "category": "PUBLIC",
        "startsAt": "2099-11-01T08:00:00Z",
        "endsAt": "2099-11-02T18:00:00Z",
    })
    assert r.status_code == 201
    conf_id = r.json()["id"]

    # Create 3 events inside it
    r = client.post("/api/events", json={
        "conferenceId": conf_id,
        "name": "Robotics",
        "eventType": "COMPETITION",
        "category": "PUBLIC",
        "timeSlots": [
            {"room": "Room R", "startsAt": "2099-11-01T09:00:00Z", "endsAt": "2099-11-01T12:00:00Z", "capacity": 10, "judgeCapacity": 2}
        ],
    })
    assert r.status_code == 201
    robotics_sid = r.json()["id"]
    robotics_slot = r.json()["timeSlots"][0]["id"]

    r = client.post("/api/events", json={
        "conferenceId": conf_id,
        "name": "Webmaster",
        "eventType": "COMPETITION",
        "category": "PUBLIC",
        "timeSlots": [
            {"room": "Room W", "startsAt": "2099-11-01T13:00:00Z", "endsAt": "2099-11-01T16:00:00Z", "capacity": 10, "judgeCapacity": 2}
        ],
    })
    assert r.status_code == 201
    webmaster_sid = r.json()["id"]
    webmaster_slot = r.json()["timeSlots"][0]["id"]

    r = client.post("/api/events", json={
        "conferenceId": conf_id,
        "name": "Executive Panel",
        "eventType": "COMPETITION",
        "category": "RESTRICTED",
        "timeSlots": [
            {"room": "Room E", "startsAt": "2099-11-02T09:00:00Z", "endsAt": "2099-11-02T12:00:00Z", "capacity": 10, "judgeCapacity": 2}
        ],
    })
    assert r.status_code == 201
    exec_sid = r.json()["id"]
    exec_slot = r.json()["timeSlots"][0]["id"]

    # Executive Panel excluded from public events
    r = client.get("/api/events/public")
    assert r.status_code == 200
    pnames = [s["name"] for s in r.json()]
    assert "Executive Panel" not in pnames

    # Non-admin hold on restricted event -> 403
    client.post("/api/auth/logout")
    r = client.post(f"/api/events/{exec_sid}/judge-holds", json={"timeSlotId": exec_slot, "holdToken": "anon-tok"})
    assert r.status_code == 403

    # Org including exec_sid -> 400
    login_as(client, "admin@tsa.local", "password")
    r = client.post("/api/organizations", json={"name": "Bad Event Org", "stateId": ga_id, "allowedEventIds": [conf_id], "allowedSessionIds": [exec_sid]})
    assert r.status_code == 400

    # Admin creates org Beta Partners
    r = client.post("/api/organizations", json={"name": "Beta Partners", "stateId": ga_id, "allowedEventIds": [conf_id], "allowedSessionIds": [robotics_sid]})
    assert r.status_code == 201
    org_id = r.json()["id"]
    token = r.json()["token"]

    # Logged out: org token public events returns ONLY Robotics
    client.post("/api/auth/logout")
    r = client.get(f"/api/events/public?orgToken={token}")
    assert r.status_code == 200
    onames = [s["name"] for s in r.json()]
    assert onames == ["Robotics"]

    # Register judge via orgToken
    r = client.post("/api/auth/register", json={
        "email": "beta.judge@ga.local",
        "password": "password123",
        "name": "Beta Judge",
        "role": "JUDGE",
        "phone": "555-444-1234",
        "orgToken": token,
    })
    assert r.status_code == 201
    assert r.json()["organizationId"] == org_id

    # Log out and log back in fresh (without orgToken)
    client.post("/api/auth/logout")
    login_as(client, "beta.judge@ga.local", "password123")

    r = client.get("/api/events")
    assert r.status_code == 200
    gnames = [s["name"] for s in r.json()]
    assert gnames == ["Robotics"]

    r = client.get(f"/api/events/{webmaster_sid}")
    assert r.status_code == 403

    r = client.post(f"/api/events/{webmaster_sid}/signups", json={"role": "JUDGE", "timeSlotId": webmaster_slot, "phone": "555-444-1234"})
    assert r.status_code == 403

    r = client.post(f"/api/events/{robotics_sid}/signups", json={"role": "JUDGE", "timeSlotId": robotics_slot, "phone": "555-444-1234"})
    assert r.status_code == 201

    # Admin expands org allowed events
    client.post("/api/auth/logout")
    login_as(client, "admin@tsa.local", "password")
    r = client.patch(f"/api/organizations/{org_id}", json={"allowedSessionIds": [robotics_sid, webmaster_sid]})
    assert r.status_code == 200

    # Beta judge now sees both Robotics and Webmaster, never Executive Panel
    client.post("/api/auth/logout")
    login_as(client, "beta.judge@ga.local", "password123")
    r = client.get("/api/events")
    assert r.status_code == 200
    final_names = [s["name"] for s in r.json()]
    assert "Robotics" in final_names
    assert "Webmaster" in final_names
    assert "Executive Panel" not in final_names
