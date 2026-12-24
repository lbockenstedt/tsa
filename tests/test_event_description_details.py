from __future__ import annotations

import datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.conftest import login_as


def _future_window(days: int = 7) -> tuple[str, str, str]:
    now = datetime.datetime.now(datetime.timezone.utc)
    start_iso = (now + datetime.timedelta(days=days)).isoformat()
    end_iso = (now + datetime.timedelta(days=days, hours=3)).isoformat()
    closes_iso = (now + datetime.timedelta(days=days - 1)).isoformat()
    return start_iso, end_iso, closes_iso


def test_event_and_session_with_description_and_details(client: TestClient):
    """Creating events/sessions with description and multi-line details."""
    login_as(client, "admin@tsa.local", "password")

    start_iso, end_iso, _ = _future_window()

    # Create state
    state = client.post("/api/states", json={"name": "Kansas", "code": "KS"}).json()
    state_id = state["id"]

    # Create event with description and details
    event = client.post(
        "/api/events",
        json={
            "stateId": state_id,
            "name": "Kansas State Conference",
            "level": "STATE",
            "description": "Annual statewide conference",
            "details": "Welcome to the Kansas State Conference!\n\nSchedule:\n- Day 1: Opening ceremony\n- Day 2: Competitions\n- Day 3: Awards\n\nParking: Lot A\n\nCheck-in opens at 8 AM.",
            "location": "Wichita",
            "startsAt": start_iso,
            "endsAt": end_iso,
        },
    ).json()
    event_id = event["id"]

    assert event["description"] == "Annual statewide conference"
    assert "Welcome to the Kansas State Conference!" in event["details"]
    assert "Day 1: Opening ceremony" in event["details"]

    # Create session with description and details
    session = client.post(
        "/api/sessions",
        json={
            "eventId": event_id,
            "name": "Graphics Design Competition",
            "description": "Create visual designs",
            "details": "Judging Criteria:\n1. Creativity (40%)\n2. Technical skill (30%)\n3. Presentation (30%)\n\nRules:\n- Original work only\n- 10-minute time limit\n- Materials provided\n\nRoom 204 - Second floor",
            "location": "Room 204",
            "startsAt": start_iso,
            "endsAt": end_iso,
            "sessionType": "COMPETITION",
            "timeSlots": [{"startsAt": start_iso, "endsAt": end_iso, "capacity": 10, "room": "Room 204", "judgeCapacity": 2}],
        },
    ).json()
    session_id = session["id"]

    assert session["description"] == "Create visual designs"
    assert "Judging Criteria:" in session["details"]
    assert "Original work only" in session["details"]


def test_public_endpoints_return_description_and_details(client: TestClient):
    """Pre-login reads include description and details for public events/sessions."""
    login_as(client, "admin@tsa.local", "password")

    start_iso, end_iso, _ = _future_window()

    state = client.post("/api/states", json={"name": "Missouri", "code": "MO"}).json()
    state_id = state["id"]

    event = client.post(
        "/api/events",
        json={
            "stateId": state_id,
            "name": "Missouri Regional",
            "level": "REGIONAL",
            "description": "Regional showcase event",
            "details": "Multi-day regional event with competitions and workshops.",
            "location": "Springfield",
            "startsAt": start_iso,
            "endsAt": end_iso,
            "category": "PUBLIC",
        },
    ).json()
    event_id = event["id"]

    session = client.post(
        "/api/sessions",
        json={
            "eventId": event_id,
            "name": "Extemporaneous Speaking",
            "description": "Prepared speech competition",
            "details": "Speakers present on current events topics.\nJudges score based on content and delivery.",
            "location": "Room 101",
            "startsAt": start_iso,
            "endsAt": end_iso,
            "sessionType": "COMPETITION",
            "timeSlots": [{"startsAt": start_iso, "endsAt": end_iso, "capacity": 15, "room": "Room 101", "judgeCapacity": 3}],
        },
    ).json()

    client.post("/api/auth/logout")

    # GET /api/events/public
    public_events = client.get("/api/events/public").json()
    assert len(public_events) >= 1

    ks_event = next(e for e in public_events if e["id"] == event_id)
    assert ks_event["description"] == "Regional showcase event"
    assert ks_event["details"] == "Multi-day regional event with competitions and workshops."

    # GET /api/sessions/public
    public_sessions = client.get("/api/sessions/public").json()
    assert len(public_sessions) >= 1

    extemp = next(s for s in public_sessions if s["id"] == session["id"])
    assert extemp["description"] == "Prepared speech competition"
    assert "Speakers present on current events topics." in extemp["details"]

    # Test ?q= matching text inside details
    search_results = client.get(f"/api/sessions/public?q=delivery").json()
    assert len(search_results) >= 1
    assert search_results[0]["details"] == extemp["details"]


def test_authenticated_endpoints_return_description_and_details(client: TestClient):
    """Post-login reads include description and details for judges and admins."""
    login_as(client, "admin@tsa.local", "password")

    start_iso, end_iso, closes_iso = _future_window()

    state = client.post("/api/states", json={"name": "Kansas", "code": "KS"}).json()
    state_id = state["id"]

    event = client.post(
        "/api/events",
        json={
            "stateId": state_id,
            "name": "KS Chapter Event",
            "level": "CHAPTER",
            "description": "Chapter-level workshop",
            "details": "Hands-on workshop for chapter members.",
            "location": "Topeka",
            "startsAt": start_iso,
            "endsAt": end_iso,
            "category": "PUBLIC",
        },
    ).json()
    event_id = event["id"]

    session = client.post(
        "/api/sessions",
        json={
            "eventId": event_id,
            "name": "Interview Skills",
            "description": "Mock interview practice",
            "details": "Participants practice interview skills with professional judges.",
            "location": "Room 305",
            "startsAt": start_iso,
            "endsAt": end_iso,
            "signupClosesAt": closes_iso,
            "sessionType": "INTERVIEW",
            "participationMode": "INDIVIDUAL",
            "timeSlots": [{"startsAt": start_iso, "endsAt": end_iso, "capacity": 1, "room": "Room 305", "judgeCapacity": 1}],
        },
    ).json()
    session_id = session["id"]

    # GET /api/events (authenticated)
    events_list = client.get("/api/events").json()
    ks_chapter = next(e for e in events_list if e["id"] == event_id)
    assert ks_chapter["description"] == "Chapter-level workshop"
    assert ks_chapter["details"] == "Hands-on workshop for chapter members."

    # GET /api/events/{id}
    event_detail = client.get(f"/api/events/{event_id}").json()
    assert event_detail["description"] == "Chapter-level workshop"
    assert event_detail["details"] == "Hands-on workshop for chapter members."
    assert len(event_detail["sessions"]) >= 1
    assert event_detail["sessions"][0]["description"] == "Mock interview practice"
    assert event_detail["sessions"][0]["details"] == "Participants practice interview skills with professional judges."

    # GET /api/sessions
    sessions_list = client.get("/api/sessions").json()
    interview = next(s for s in sessions_list if s["id"] == session_id)
    assert interview["description"] == "Mock interview practice"
    assert interview["details"] == "Participants practice interview skills with professional judges."

    # GET /api/sessions/{id}
    session_detail = client.get(f"/api/sessions/{session_id}").json()
    assert session_detail["description"] == "Mock interview practice"
    assert session_detail["details"] == "Participants practice interview skills with professional judges."

    # Test ?q= matching details
    search = client.get("/api/sessions?q=interview").json()
    assert len(search) >= 1
    assert search[0]["id"] == session_id

    # Also verify a logged-in JUDGE user sees description and details
    res = client.post(
        "/api/admin/users",
        json={
            "email": "judge@ks.local",
            "password": "password123",
            "name": "KS Judge",
            "role": "JUDGE",
            "stateId": state_id,
        },
    )
    assert res.status_code == 201
    client.post("/api/auth/logout")
    login_as(client, "judge@ks.local", "password123")

    judge_events = client.get("/api/events").json()
    judge_ev = next(e for e in judge_events if e["id"] == event_id)
    assert judge_ev["description"] == "Chapter-level workshop"
    assert judge_ev["details"] == "Hands-on workshop for chapter members."

    judge_event_detail = client.get(f"/api/events/{event_id}").json()
    assert judge_event_detail["description"] == "Chapter-level workshop"
    assert judge_event_detail["details"] == "Hands-on workshop for chapter members."
    assert judge_event_detail["sessions"][0]["description"] == "Mock interview practice"
    assert judge_event_detail["sessions"][0]["details"] == "Participants practice interview skills with professional judges."

    judge_sessions = client.get("/api/sessions").json()
    judge_sess = next(s for s in judge_sessions if s["id"] == session_id)
    assert judge_sess["description"] == "Mock interview practice"
    assert judge_sess["details"] == "Participants practice interview skills with professional judges."

    judge_sess_detail = client.get(f"/api/sessions/{session_id}").json()
    assert judge_sess_detail["description"] == "Mock interview practice"
    assert judge_sess_detail["details"] == "Participants practice interview skills with professional judges."


def test_restricted_events_and_sessions_do_not_leak_on_public(client: TestClient):
    """Restricted events/sessions with description/details do not appear on /public endpoints."""
    login_as(client, "admin@tsa.local", "password")

    start_iso, end_iso, _ = _future_window()

    state = client.post("/api/states", json={"name": "Oklahoma", "code": "OK"}).json()
    state_id = state["id"]

    # Create restricted event
    restricted_event = client.post(
        "/api/events",
        json={
            "stateId": state_id,
            "name": "Admin-Only Planning Meeting",
            "level": "STATE",
            "description": "Internal admin planning",
            "details": "Confidential discussion about state strategy.",
            "location": "OKC",
            "startsAt": start_iso,
            "endsAt": end_iso,
            "category": "RESTRICTED",
        },
    ).json()
    event_id = restricted_event["id"]

    # Create restricted session
    restricted_session = client.post(
        "/api/sessions",
        json={
            "eventId": event_id,
            "name": "Secret Session",
            "description": "Restricted session",
            "details": "Top secret admin session.",
            "location": "Room 999",
            "startsAt": start_iso,
            "endsAt": end_iso,
            "sessionType": "COMPETITION",
            "category": "RESTRICTED",
            "timeSlots": [{"startsAt": start_iso, "endsAt": end_iso, "capacity": 5, "room": "Room 999", "judgeCapacity": 1}],
        },
    ).json()

    client.post("/api/auth/logout")

    # Verify they don't appear on public endpoints
    public_events = client.get("/api/events/public").json()
    assert all(e["id"] != event_id for e in public_events)

    public_sessions = client.get("/api/sessions/public").json()
    assert all(s["id"] != restricted_session["id"] for s in public_sessions)

    # Create judge user (re-login as admin first), then log out and verify 403 as judge
    login_as(client, "admin@tsa.local", "password")
    res = client.post(
        "/api/admin/users",
        json={
            "email": "judge@ok.local",
            "password": "password123",
            "name": "OK Judge",
            "role": "JUDGE",
            "stateId": state_id,
        },
    )
    assert res.status_code == 201
    client.post("/api/auth/logout")
    login_as(client, "judge@ok.local", "password123")

    # Attempt to access restricted event
    response = client.get(f"/api/events/{event_id}")
    assert response.status_code == 403

    # Attempt to access restricted session
    response = client.get(f"/api/sessions/{restricted_session['id']}")
    assert response.status_code == 403


def test_patch_events_and_sessions_update_description_and_details(client: TestClient):
    """PATCH /api/events/{id} and /api/sessions/{id} update description and details, including clearing."""
    login_as(client, "admin@tsa.local", "password")

    start_iso, end_iso, _ = _future_window()

    state = client.post("/api/states", json={"name": "Texas", "code": "TX"}).json()
    state_id = state["id"]

    event = client.post(
        "/api/events",
        json={
            "stateId": state_id,
            "name": "Texas State",
            "level": "STATE",
            "description": "Original description",
            "details": "Original details.\nWith multiple lines.",
            "location": "Austin",
            "startsAt": start_iso,
            "endsAt": end_iso,
        },
    ).json()
    event_id = event["id"]

    session = client.post(
        "/api/sessions",
        json={
            "eventId": event_id,
            "name": "Original Session",
            "description": "Original session description",
            "details": "Original session details.",
            "location": "Room 100",
            "startsAt": start_iso,
            "endsAt": end_iso,
            "sessionType": "COMPETITION",
            "timeSlots": [{"startsAt": start_iso, "endsAt": end_iso, "capacity": 10, "room": "Room 100", "judgeCapacity": 2}],
        },
    ).json()
    session_id = session["id"]

    # PATCH event with new description and details
    update_event = client.patch(
        f"/api/events/{event_id}",
        json={
            "description": "Updated event description",
            "details": "Updated event details.\nEven more lines now.",
        },
    ).json()
    assert update_event["description"] == "Updated event description"
    assert update_event["details"] == "Updated event details.\nEven more lines now."

    # Clear event details
    clear_event = client.patch(
        f"/api/events/{event_id}",
        json={"details": ""},
    ).json()
    assert clear_event["details"] == ""
    assert clear_event["description"] == "Updated event description"

    # PATCH session with new description and details
    update_session = client.patch(
        f"/api/sessions/{session_id}",
        json={
            "description": "Updated session description",
            "details": "Updated session details.",
        },
    ).json()
    assert update_session["description"] == "Updated session description"
    assert update_session["details"] == "Updated session details."

    # Clear session details
    clear_session = client.patch(
        f"/api/sessions/{session_id}",
        json={"details": ""},
    ).json()
    assert clear_session["details"] == ""
    assert clear_session["description"] == "Updated session description"

    # Test RBAC: non-admin judge cannot patch
    client.post("/api/admin/users", json={
        "email": "judge@tx.local",
        "password": "password123",
        "name": "TX Judge",
        "role": "JUDGE",
        "stateId": state_id,
    })
    client.post("/api/auth/logout")
    login_as(client, "judge@tx.local", "password123")

    response = client.patch(f"/api/events/{event_id}", json={"description": "Hacked"})
    assert response.status_code == 403

    response = client.patch(f"/api/sessions/{session_id}", json={"description": "Hacked"})
    assert response.status_code == 403

    # Test RBAC: cross-state admin cannot patch
    client.post("/api/auth/logout")
    login_as(client, "admin@tsa.local", "password")
    other_state = client.post("/api/states", json={"name": "New York", "code": "NY"}).json()
    client.post(
        "/api/admin/users",
        json={
            "email": "nyadmin@ny.local",
            "password": "password123",
            "name": "NY Admin",
            "role": "ADMIN",
            "stateId": other_state["id"],
        },
    )
    client.post("/api/auth/logout")
    login_as(client, "nyadmin@ny.local", "password123")

    response = client.patch(f"/api/events/{event_id}", json={"description": "Cross-state edit"})
    assert response.status_code == 403

    response = client.patch(f"/api/sessions/{session_id}", json={"description": "Cross-state edit"})
    assert response.status_code == 403


def test_legacy_compatibility_missing_details_key(client: TestClient):
    """Events/sessions saved without 'details' key still return 'details': '' on all endpoints."""
    login_as(client, "admin@tsa.local", "password")

    start_iso, end_iso, _ = _future_window()

    state = client.post("/api/states", json={"name": "Florida", "code": "FL"}).json()
    state_id = state["id"]

    # Create event and session, then manually remove the 'details' key from store
    event = client.post(
        "/api/events",
        json={
            "stateId": state_id,
            "name": "Legacy Event",
            "level": "STATE",
            "description": "Legacy event description",
            "location": "Miami",
            "startsAt": start_iso,
            "endsAt": end_iso,
        },
    ).json()
    event_id = event["id"]

    session = client.post(
        "/api/sessions",
        json={
            "eventId": event_id,
            "name": "Legacy Session",
            "description": "Legacy session description",
            "location": "Room 202",
            "startsAt": start_iso,
            "endsAt": end_iso,
            "sessionType": "COMPETITION",
            "timeSlots": [{"startsAt": start_iso, "endsAt": end_iso, "capacity": 8, "room": "Room 202", "judgeCapacity": 2}],
        },
    ).json()
    session_id = session["id"]

    # Access store directly to remove 'details' key
    store = client.app.state.store
    stored_event = store.get_event(event_id)
    stored_event.pop("details", None)
    store.save_event(stored_event)

    stored_session = store.get_session(session_id)
    stored_session.pop("details", None)
    store.save_session(stored_session)

    # Verify public endpoints return empty string for details
    client.post("/api/auth/logout")

    public_events = client.get("/api/events/public").json()
    legacy_event = next(e for e in public_events if e["id"] == event_id)
    assert legacy_event["description"] == "Legacy event description"
    assert legacy_event["details"] == ""

    public_sessions = client.get("/api/sessions/public").json()
    legacy_session = next(s for s in public_sessions if s["id"] == session_id)
    assert legacy_session["description"] == "Legacy session description"
    assert legacy_session["details"] == ""

    # Verify authenticated endpoints also return empty string
    login_as(client, "admin@tsa.local", "password")

    events_list = client.get("/api/events").json()
    auth_event = next(e for e in events_list if e["id"] == event_id)
    assert auth_event["details"] == ""

    event_detail = client.get(f"/api/events/{event_id}").json()
    assert event_detail["details"] == ""

    sessions_list = client.get("/api/sessions").json()
    auth_session = next(s for s in sessions_list if s["id"] == session_id)
    assert auth_session["details"] == ""

    session_detail = client.get(f"/api/sessions/{session_id}").json()
    assert session_detail["details"] == ""
