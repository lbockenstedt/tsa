from __future__ import annotations

import datetime
import pytest
from fastapi.testclient import TestClient


def login_as(client: TestClient, email: str, password: str = "password") -> dict:
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, f"Login failed for {email}: {r.text}"
    return r.json()


def test_team_signup_pending_judge_auth_and_csv(client: TestClient) -> None:
    # --- Setup timestamps (future so signups are OPEN) ---
    now = datetime.datetime.now(datetime.timezone.utc)
    start_iso = (now + datetime.timedelta(days=7)).isoformat()
    end_iso = (now + datetime.timedelta(days=8)).isoformat()
    signup_closes_at = (now + datetime.timedelta(days=6)).isoformat()

    # --- Step 1: Admin login ---
    login_as(client, "admin@tsa.local", "password")

    # --- Step 2: Create state ---
    r = client.post("/api/states", json={"name": "Kansas", "code": "KS"})
    assert r.status_code == 201, f"Create state failed: {r.text}"
    state_id = r.json()["id"]

    # --- Step 3: Create event ---
    r = client.post(
        "/api/events",
        json={
            "stateId": state_id,
            "name": "Kansas State Event",
            "level": "STATE",
            "location": "Wichita",
            "startsAt": start_iso,
            "endsAt": end_iso,
        },
    )
    assert r.status_code == 201, f"Create event failed: {r.text}"
    event_id = r.json()["id"]

    # --- Step 4: Create session with time slots ---
    r = client.post(
        "/api/sessions",
        json={
            "eventId": event_id,
            "name": "Robotics Challenge",
            "sessionType": "COMPETITION",
            "participationMode": "TEAM",
            "maxTeamSize": 3,
            "startsAt": start_iso,
            "endsAt": end_iso,
            "signupClosesAt": signup_closes_at,
            "timeSlots": [
                {"room": "Room A", "startsAt": start_iso, "endsAt": end_iso, "capacity": 2},
                {"room": "Room B", "startsAt": start_iso, "endsAt": end_iso, "capacity": 2},
            ],
        },
    )
    assert r.status_code == 201, f"Create session failed: {r.text}"
    session_data = r.json()
    session_id = session_data["id"]
    slots = session_data.get("timeSlots", [])
    slot1_id = slots[0]["id"]
    slot2_id = slots[1]["id"]

    # --- Step 5: Create competitor users via admin ---
    r = client.post(
        "/api/admin/users",
        json={
            "email": "captain@ks.local",
            "password": "password123",
            "role": "COMPETITOR",
            "stateId": state_id,
            "name": "Captain One",
        },
    )
    assert r.status_code in (200, 201), f"Create captain failed: {r.text}"

    r = client.post(
        "/api/admin/users",
        json={
            "email": "volunteer@ks.local",
            "password": "password123",
            "role": "COMPETITOR",
            "stateId": state_id,
            "name": "Volunteer Judge",
        },
    )
    assert r.status_code in (200, 201), f"Create volunteer failed: {r.text}"

    # --- Step 6: Captain attempts team signup ---
    login_as(client, "captain@ks.local", "password123")

    # Individual signup on a TEAM session should fail
    r = client.post(
        f"/api/sessions/{session_id}/signups",
        json={"isTeam": False, "timeSlotId": slot1_id},
    )
    assert r.status_code == 400, f"Individual signup on team session should be rejected: {r.text}"

    # Team missing teamName should fail
    r = client.post(
        f"/api/sessions/{session_id}/signups",
        json={
            "isTeam": True,
            "teamMembers": ["Alice", "Bob"],
            "chapter": "Wichita High",
            "timeSlotId": slot1_id,
        },
    )
    assert r.status_code == 400, f"Missing teamName should be rejected: {r.text}"

    # Team with too many members (maxTeamSize=3) should fail
    r = client.post(
        f"/api/sessions/{session_id}/signups",
        json={
            "isTeam": True,
            "teamName": "Overflow Crew",
            "teamMembers": ["A", "B", "C", "D"],
            "chapter": "Wichita High",
            "timeSlotId": slot1_id,
        },
    )
    assert r.status_code == 400, f"Team exceeding max size should be rejected: {r.text}"

    # Valid team signup
    r = client.post(
        f"/api/sessions/{session_id}/signups",
        json={
            "isTeam": True,
            "teamName": "=Cyber Hawks",
            "teamMembers": ["Alice", "Bob"],
            "chapter": "Wichita High",
            "timeSlotId": slot1_id,
        },
    )
    assert r.status_code == 201, f"Valid team signup failed: {r.text}"

    # --- Step 7: Volunteer signs up as JUDGE (auto-approved) ---
    login_as(client, "volunteer@ks.local", "password123")

    r = client.post(
        f"/api/sessions/{session_id}/signups",
        json={"role": "JUDGE", "timeSlotId": slot1_id},
    )
    assert r.status_code == 201, f"Judge signup failed: {r.text}"
    judge_signup_data = r.json()
    assert judge_signup_data.get("approved") is True, "Judge should be auto-approved"
    judge_signup_id = judge_signup_data["id"]

    # Confirm role is JUDGE
    me = client.get("/api/auth/me").json()
    assert me["role"] == "JUDGE"

    # --- Step 8: Admin denies judge, re-opens, volunteer re-signs up, assignments run ---
    login_as(client, "admin@tsa.local", "password")

    # Admin denies the approved judge signup
    r = client.post(f"/api/sessions/{session_id}/signups/{judge_signup_id}/reject")
    assert r.status_code == 204, f"Reject judge signup failed: {r.text}"

    # Admin closes signups
    r = client.patch(f"/api/sessions/{session_id}/close")
    assert r.status_code == 200, f"Close signups failed: {r.text}"

    # Run assignments -> should fail (no approved judge remains)
    r = client.post(f"/api/sessions/{session_id}/assignments/run")
    assert r.status_code == 400, f"Assignment run without approved judge should fail: {r.text}"

    # Admin re-opens signups
    r = client.patch(f"/api/sessions/{session_id}", json={"status": "OPEN"})
    assert r.status_code == 200, f"Re-open signups failed: {r.text}"

    # Volunteer logs in again and signs up
    login_as(client, "volunteer@ks.local", "password123")
    r = client.post(
        f"/api/sessions/{session_id}/signups",
        json={"role": "JUDGE", "timeSlotId": slot1_id},
    )
    assert r.status_code == 201, f"Judge re-signup failed: {r.text}"
    assert r.json().get("approved") is True, "Judge should be auto-approved on re-signup"

    # Admin logs in, closes signups, runs assignments
    login_as(client, "admin@tsa.local", "password")
    r = client.patch(f"/api/sessions/{session_id}/close")
    assert r.status_code == 200, f"Close signups failed: {r.text}"

    r = client.post(f"/api/sessions/{session_id}/assignments/run")
    assert r.status_code == 200, f"Assignment run failed: {r.text}"
    assign_data = r.json()
    assert assign_data.get("count") == 1, f"Expected 1 assignment, got {assign_data}"
    assert assign_data.get("status") == "ASSIGNED", f"Expected ASSIGNED status, got {assign_data}"

    # Fetch session to get the assignment id
    r = client.get(f"/api/sessions/{session_id}")
    assert r.status_code == 200, f"Get session failed: {r.text}"
    assignments = r.json().get("assignments", [])
    assert len(assignments) >= 1, "Expected at least one assignment"
    assignment_id = assignments[0]["id"]

    # Reassign to Room B (slot2)
    r = client.patch(
        f"/api/sessions/{session_id}/assignments/{assignment_id}",
        json={"timeSlotId": slot2_id},
    )
    assert r.status_code == 200, f"Reassign assignment failed: {r.text}"
    reassign_data = r.json()
    assert reassign_data.get("room") == "Room B", f"Expected Room B, got {reassign_data}"

    # --- Step 9: Judge logs in ---
    login_as(client, "volunteer@ks.local", "password123")

    r = client.get("/api/auth/me")
    assert r.status_code == 200, f"Judge /me failed: {r.text}"
    me_data = r.json()
    assert me_data.get("role") == "JUDGE", f"Expected JUDGE role, got {me_data}"

    r = client.get("/api/sessions/me/assignments")
    assert r.status_code == 200, f"Judge assignments failed: {r.text}"
    assignments_data = r.json()
    assert len(assignments_data.get("asJudge", [])) == 1, "Expected 1 assignment as judge"

    # --- Step 10: Admin exports CSVs ---
    login_as(client, "admin@tsa.local", "password")

    # Export signups CSV
    r = client.get(f"/api/sessions/{session_id}/signups/export.csv")
    assert r.status_code == 200, f"Signups export failed: {r.text}"
    assert "text/csv" in r.headers.get("content-type", ""), (
        f"Expected text/csv for signups export, got {r.headers.get('content-type')}"
    )
    csv_text = r.text
    assert "'=Cyber Hawks" in csv_text, f"Expected team name in CSV output, got: {csv_text[:500]}"

    # Export assignments CSV
    r = client.get(f"/api/sessions/{session_id}/assignments/export.csv")
    assert r.status_code == 200, f"Assignments export failed: {r.text}"
    assert "text/csv" in r.headers.get("content-type", ""), (
        f"Expected text/csv for assignments export, got {r.headers.get('content-type')}"
    )

    # Verify removed scoring/results endpoints return 404
    r = client.get(f"/api/sessions/{session_id}/scores")
    assert r.status_code == 404, f"Scores endpoint should return 404, got {r.status_code}"

    r = client.get(f"/api/sessions/{session_id}/results")
    assert r.status_code == 404, f"Results endpoint should return 404, got {r.status_code}"
