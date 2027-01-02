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


def test_conference_and_event_with_description_and_details(client: TestClient):
    """Creating conferences/events with description and multi-line details."""
    login_as(client, "admin@tsa.local", "password")

    start_iso, end_iso, _ = _future_window()

    # Create state
    state = client.post("/api/states", json={"name": "Kansas", "code": "KS"}).json()
    state_id = state["id"]

    # Create conference with description and details
    conference = client.post(
        "/api/conferences",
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
    conference_id = conference["id"]

    assert conference["description"] == "Annual statewide conference"
    assert "Welcome to the Kansas State Conference!" in conference["details"]
    assert "Day 1: Opening ceremony" in conference["details"]

    # Create event with description and details
    event = client.post(
        "/api/events",
        json={
            "conferenceId": conference_id,
            "name": "Graphics Design Competition",
            "description": "Create visual designs",
            "details": "Judging Criteria:\n1. Creativity (40%)\n2. Technical skill (30%)\n3. Presentation (30%)\n\nRules:\n- Original work only\n- 10-minute time limit\n- Materials provided\n\nRoom 204 - Second floor",
            "location": "Room 204",
            "startsAt": start_iso,
            "endsAt": end_iso,
            "eventType": "COMPETITION",
            "timeSlots": [{"startsAt": start_iso, "endsAt": end_iso, "capacity": 10, "room": "Room 204", "judgeCapacity": 2}],
        },
    ).json()
    event_id = event["id"]

    assert event["description"] == "Create visual designs"
    assert "Judging Criteria:" in event["details"]
    assert "Original work only" in event["details"]


def test_public_endpoints_return_description_and_details(client: TestClient):
    """Pre-login reads include description and details for public conferences/events."""
    login_as(client, "admin@tsa.local", "password")

    start_iso, end_iso, _ = _future_window()

    state = client.post("/api/states", json={"name": "Missouri", "code": "MO"}).json()
    state_id = state["id"]

    conference = client.post(
        "/api/conferences",
        json={
            "stateId": state_id,
            "name": "Missouri Regional",
            "level": "REGIONAL",
            "description": "Regional showcase conference",
            "details": "Multi-day regional conference with competitions and workshops.",
            "location": "Springfield",
            "startsAt": start_iso,
            "endsAt": end_iso,
            "category": "PUBLIC",
        },
    ).json()
    conference_id = conference["id"]

    event = client.post(
        "/api/events",
        json={
            "conferenceId": conference_id,
            "name": "Extemporaneous Speaking",
            "description": "Prepared speech competition",
            "details": "Speakers present on current conferences topics.\nJudges score based on content and delivery.",
            "location": "Room 101",
            "startsAt": start_iso,
            "endsAt": end_iso,
            "eventType": "COMPETITION",
            "timeSlots": [{"startsAt": start_iso, "endsAt": end_iso, "capacity": 15, "room": "Room 101", "judgeCapacity": 3}],
        },
    ).json()

    client.post("/api/auth/logout")

    # GET /api/conferences/public
    public_conferences = client.get("/api/conferences/public").json()
    assert len(public_conferences) >= 1

    ks_conference = next(e for e in public_conferences if e["id"] == conference_id)
    assert ks_conference["description"] == "Regional showcase conference"
    assert ks_conference["details"] == "Multi-day regional conference with competitions and workshops."

    # GET /api/events/public
    public_events = client.get("/api/events/public").json()
    assert len(public_events) >= 1

    extemp = next(s for s in public_events if s["id"] == event["id"])
    assert extemp["description"] == "Prepared speech competition"
    assert "Speakers present on current conferences topics." in extemp["details"]

    # Test ?q= matching text inside details
    search_results = client.get(f"/api/events/public?q=delivery").json()
    assert len(search_results) >= 1
    assert search_results[0]["details"] == extemp["details"]


def test_authenticated_endpoints_return_description_and_details(client: TestClient):
    """Post-login reads include description and details for judges and admins."""
    login_as(client, "admin@tsa.local", "password")

    start_iso, end_iso, closes_iso = _future_window()

    state = client.post("/api/states", json={"name": "Kansas", "code": "KS"}).json()
    state_id = state["id"]

    conference = client.post(
        "/api/conferences",
        json={
            "stateId": state_id,
            "name": "KS Chapter Conference",
            "level": "CHAPTER",
            "description": "Chapter-level workshop",
            "details": "Hands-on workshop for chapter members.",
            "location": "Topeka",
            "startsAt": start_iso,
            "endsAt": end_iso,
            "category": "PUBLIC",
        },
    ).json()
    conference_id = conference["id"]

    event = client.post(
        "/api/events",
        json={
            "conferenceId": conference_id,
            "name": "Interview Skills",
            "description": "Mock interview practice",
            "details": "Participants practice interview skills with professional judges.",
            "location": "Room 305",
            "startsAt": start_iso,
            "endsAt": end_iso,
            "signupClosesAt": closes_iso,
            "eventType": "INTERVIEW",
            "participationMode": "INDIVIDUAL",
            "timeSlots": [{"startsAt": start_iso, "endsAt": end_iso, "capacity": 1, "room": "Room 305", "judgeCapacity": 1}],
        },
    ).json()
    event_id = event["id"]

    # GET /api/conferences (authenticated)
    conferences_list = client.get("/api/conferences").json()
    ks_chapter = next(e for e in conferences_list if e["id"] == conference_id)
    assert ks_chapter["description"] == "Chapter-level workshop"
    assert ks_chapter["details"] == "Hands-on workshop for chapter members."

    # GET /api/conferences/{id}
    conference_detail = client.get(f"/api/conferences/{conference_id}").json()
    assert conference_detail["description"] == "Chapter-level workshop"
    assert conference_detail["details"] == "Hands-on workshop for chapter members."
    assert len(conference_detail["events"]) >= 1
    assert conference_detail["events"][0]["description"] == "Mock interview practice"
    assert conference_detail["events"][0]["details"] == "Participants practice interview skills with professional judges."

    # GET /api/events
    events_list = client.get("/api/events").json()
    interview = next(s for s in events_list if s["id"] == event_id)
    assert interview["description"] == "Mock interview practice"
    assert interview["details"] == "Participants practice interview skills with professional judges."

    # GET /api/events/{id}
    event_detail = client.get(f"/api/events/{event_id}").json()
    assert event_detail["description"] == "Mock interview practice"
    assert event_detail["details"] == "Participants practice interview skills with professional judges."

    # Test ?q= matching details
    search = client.get("/api/events?q=interview").json()
    assert len(search) >= 1
    assert search[0]["id"] == event_id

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

    judge_conferences = client.get("/api/conferences").json()
    judge_ev = next(e for e in judge_conferences if e["id"] == conference_id)
    assert judge_ev["description"] == "Chapter-level workshop"
    assert judge_ev["details"] == "Hands-on workshop for chapter members."

    judge_conference_detail = client.get(f"/api/conferences/{conference_id}").json()
    assert judge_conference_detail["description"] == "Chapter-level workshop"
    assert judge_conference_detail["details"] == "Hands-on workshop for chapter members."
    assert judge_conference_detail["events"][0]["description"] == "Mock interview practice"
    assert judge_conference_detail["events"][0]["details"] == "Participants practice interview skills with professional judges."

    judge_events = client.get("/api/events").json()
    judge_sess = next(s for s in judge_events if s["id"] == event_id)
    assert judge_sess["description"] == "Mock interview practice"
    assert judge_sess["details"] == "Participants practice interview skills with professional judges."

    judge_sess_detail = client.get(f"/api/events/{event_id}").json()
    assert judge_sess_detail["description"] == "Mock interview practice"
    assert judge_sess_detail["details"] == "Participants practice interview skills with professional judges."


def test_restricted_conferences_and_events_do_not_leak_on_public(client: TestClient):
    """Restricted conferences/events with description/details do not appear on /public endpoints."""
    login_as(client, "admin@tsa.local", "password")

    start_iso, end_iso, _ = _future_window()

    state = client.post("/api/states", json={"name": "Oklahoma", "code": "OK"}).json()
    state_id = state["id"]

    # Create restricted conference
    restricted_conference = client.post(
        "/api/conferences",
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
    conference_id = restricted_conference["id"]

    # Create restricted event
    restricted_event = client.post(
        "/api/events",
        json={
            "conferenceId": conference_id,
            "name": "Secret Event",
            "description": "Restricted event",
            "details": "Top secret admin event.",
            "location": "Room 999",
            "startsAt": start_iso,
            "endsAt": end_iso,
            "eventType": "COMPETITION",
            "category": "RESTRICTED",
            "timeSlots": [{"startsAt": start_iso, "endsAt": end_iso, "capacity": 5, "room": "Room 999", "judgeCapacity": 1}],
        },
    ).json()

    client.post("/api/auth/logout")

    # Verify they don't appear on public endpoints
    public_conferences = client.get("/api/conferences/public").json()
    assert all(e["id"] != conference_id for e in public_conferences)

    public_events = client.get("/api/events/public").json()
    assert all(s["id"] != restricted_event["id"] for s in public_events)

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

    # Attempt to access restricted conference
    response = client.get(f"/api/conferences/{conference_id}")
    assert response.status_code == 403

    # Attempt to access restricted event
    response = client.get(f"/api/events/{restricted_event['id']}")
    assert response.status_code == 403


def test_patch_conferences_and_events_update_description_and_details(client: TestClient):
    """PATCH /api/conferences/{id} and /api/events/{id} update description and details, including clearing."""
    login_as(client, "admin@tsa.local", "password")

    start_iso, end_iso, _ = _future_window()

    state = client.post("/api/states", json={"name": "Texas", "code": "TX"}).json()
    state_id = state["id"]

    conference = client.post(
        "/api/conferences",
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
    conference_id = conference["id"]

    event = client.post(
        "/api/events",
        json={
            "conferenceId": conference_id,
            "name": "Original Event",
            "description": "Original event description",
            "details": "Original event details.",
            "location": "Room 100",
            "startsAt": start_iso,
            "endsAt": end_iso,
            "eventType": "COMPETITION",
            "timeSlots": [{"startsAt": start_iso, "endsAt": end_iso, "capacity": 10, "room": "Room 100", "judgeCapacity": 2}],
        },
    ).json()
    event_id = event["id"]

    # PATCH conference with new description and details
    update_conference = client.patch(
        f"/api/conferences/{conference_id}",
        json={
            "description": "Updated conference description",
            "details": "Updated conference details.\nEven more lines now.",
        },
    ).json()
    assert update_conference["description"] == "Updated conference description"
    assert update_conference["details"] == "Updated conference details.\nEven more lines now."

    # Clear conference details
    clear_conference = client.patch(
        f"/api/conferences/{conference_id}",
        json={"details": ""},
    ).json()
    assert clear_conference["details"] == ""
    assert clear_conference["description"] == "Updated conference description"

    # PATCH event with new description and details
    update_event = client.patch(
        f"/api/events/{event_id}",
        json={
            "description": "Updated event description",
            "details": "Updated event details.",
        },
    ).json()
    assert update_event["description"] == "Updated event description"
    assert update_event["details"] == "Updated event details."

    # Clear event details
    clear_event = client.patch(
        f"/api/events/{event_id}",
        json={"details": ""},
    ).json()
    assert clear_event["details"] == ""
    assert clear_event["description"] == "Updated event description"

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

    response = client.patch(f"/api/conferences/{conference_id}", json={"description": "Hacked"})
    assert response.status_code == 403

    response = client.patch(f"/api/events/{event_id}", json={"description": "Hacked"})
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

    response = client.patch(f"/api/conferences/{conference_id}", json={"description": "Cross-state edit"})
    assert response.status_code == 403

    response = client.patch(f"/api/events/{event_id}", json={"description": "Cross-state edit"})
    assert response.status_code == 403


def test_legacy_compatibility_missing_details_key(client: TestClient):
    """Conferences/events saved without 'details' key still return 'details': '' on all endpoints."""
    login_as(client, "admin@tsa.local", "password")

    start_iso, end_iso, _ = _future_window()

    state = client.post("/api/states", json={"name": "Florida", "code": "FL"}).json()
    state_id = state["id"]

    # Create conference and event, then manually remove the 'details' key from store
    conference = client.post(
        "/api/conferences",
        json={
            "stateId": state_id,
            "name": "Legacy Conference",
            "level": "STATE",
            "description": "Legacy conference description",
            "location": "Miami",
            "startsAt": start_iso,
            "endsAt": end_iso,
        },
    ).json()
    conference_id = conference["id"]

    event = client.post(
        "/api/events",
        json={
            "conferenceId": conference_id,
            "name": "Legacy Event",
            "description": "Legacy event description",
            "location": "Room 202",
            "startsAt": start_iso,
            "endsAt": end_iso,
            "eventType": "COMPETITION",
            "timeSlots": [{"startsAt": start_iso, "endsAt": end_iso, "capacity": 8, "room": "Room 202", "judgeCapacity": 2}],
        },
    ).json()
    event_id = event["id"]

    # Access store directly to remove 'details' key
    store = client.app.state.store
    stored_conference = store.get_conference(conference_id)
    stored_conference.pop("details", None)
    store.save_conference(stored_conference)

    stored_event = store.get_event(event_id)
    stored_event.pop("details", None)
    store.save_event(stored_event)

    # Verify public endpoints return empty string for details
    client.post("/api/auth/logout")

    public_conferences = client.get("/api/conferences/public").json()
    legacy_conference = next(e for e in public_conferences if e["id"] == conference_id)
    assert legacy_conference["description"] == "Legacy conference description"
    assert legacy_conference["details"] == ""

    public_events = client.get("/api/events/public").json()
    legacy_event = next(s for s in public_events if s["id"] == event_id)
    assert legacy_event["description"] == "Legacy event description"
    assert legacy_event["details"] == ""

    # Verify authenticated endpoints also return empty string
    login_as(client, "admin@tsa.local", "password")

    conferences_list = client.get("/api/conferences").json()
    auth_conference = next(e for e in conferences_list if e["id"] == conference_id)
    assert auth_conference["details"] == ""

    conference_detail = client.get(f"/api/conferences/{conference_id}").json()
    assert conference_detail["details"] == ""

    events_list = client.get("/api/events").json()
    auth_event = next(s for s in events_list if s["id"] == event_id)
    assert auth_event["details"] == ""

    event_detail = client.get(f"/api/events/{event_id}").json()
    assert event_detail["details"] == ""
