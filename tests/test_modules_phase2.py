from __future__ import annotations
import pytest
from fastapi.testclient import TestClient
from tests.conftest import login_as

RUBRIC_SCORE_PATHS = ("/api/rubrics", "/api/submissions", "/api/scores", "/api/scores/tabulate/1")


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


def _enable_rubric_score(client: TestClient):
    response = client.put("/api/admin/modules", json={"rubricScore": True})
    assert response.status_code == 200
    assert response.json()["rubricScore"] is True


def _create_judge(client: TestClient, state_id: int, email: str, name: str) -> dict:
    response = client.post("/api/admin/users", json={
        "email": email,
        "name": name,
        "password": "password",
        "role": "JUDGE",
        "stateId": state_id,
    })
    assert response.status_code == 201
    return response.json()


def test_rubric_score_routes_gated_when_disabled(client: TestClient):
    # Unauthenticated requests are rejected before anything else.
    for path in RUBRIC_SCORE_PATHS:
        assert client.get(path).status_code == 401, f"{path} should be 401 when unauthenticated"

    login_as(client, "admin@tsa.local", "password")
    for path in RUBRIC_SCORE_PATHS:
        response = client.get(path)
        assert response.status_code == 403, f"{path} should be 403 while rubricScore is off"
        assert "rubricScore" in response.json()["error"]


def test_enable_rubric_score_via_admin_modules(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    _enable_rubric_score(client)

    status = client.get("/api/modules/status").json()
    assert status["rubricScore"] is True
    # Other modules stay off.
    assert status["membership"] is False
    assert status["examCenter"] is False

    # Routes now respond instead of 403-gating on the module flag.
    assert client.get("/api/rubrics").status_code == 200
    assert client.get("/api/submissions").status_code == 200
    assert client.get("/api/scores").status_code == 200


def test_rubric_creation_and_validation(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    _enable_rubric_score(client)
    state_id = _create_state(client, "Ohio", "OH")
    conference = _create_conference(client, state_id, "Ohio State Conference")

    created = client.post("/api/rubrics", json={
        "conferenceId": conference["id"],
        "name": "Project Rubric",
        "criteria": [
            {"name": "Innovation", "maxPoints": 25, "weight": 2},
            {"name": "Feasibility", "maxPoints": 25, "weight": 1},
        ],
    })
    assert created.status_code == 201
    rubric = created.json()
    assert rubric["id"] > 0
    assert rubric["conferenceId"] == conference["id"]
    assert rubric["criteria"][0] == {"name": "Innovation", "maxPoints": 25, "weight": 2}

    listed = client.get("/api/rubrics", params={"conferenceId": conference["id"]}).json()
    assert any(r["id"] == rubric["id"] for r in listed)

    # Empty criteria and unknown conferences are rejected (validation errors map to 400).
    assert client.post("/api/rubrics", json={"conferenceId": conference["id"], "criteria": []}).status_code == 400
    assert client.post("/api/rubrics", json={
        "conferenceId": 999999,
        "criteria": [{"name": "X", "maxPoints": 10}],
    }).status_code == 404


def test_submission_and_score_crud_with_weighted_totals(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    _enable_rubric_score(client)
    state_id = _create_state(client, "Michigan", "MI")
    conference = _create_conference(client, state_id, "Michigan State Conference")

    submission = client.post("/api/submissions", json={
        "conferenceId": conference["id"],
        "competitorId": 42,
        "fileUrl": "https://files.example.local/project-42.pdf",
    })
    assert submission.status_code == 201
    submission = submission.json()
    assert submission["id"] > 0
    assert submission["competitorId"] == 42
    assert submission["submittedAt"]

    listed = client.get("/api/submissions", params={"conferenceId": conference["id"]}).json()
    assert any(s["id"] == submission["id"] for s in listed)

    rubric = client.post("/api/rubrics", json={
        "conferenceId": conference["id"],
        "name": "Project Rubric",
        "criteria": [
            {"name": "Innovation", "maxPoints": 25, "weight": 2},
            {"name": "Feasibility", "maxPoints": 25, "weight": 1},
        ],
    }).json()

    # Scores above a criterion's max are clamped; total is the weighted sum.
    score = client.post("/api/scores", json={
        "rubricId": rubric["id"],
        "competitorId": 42,
        "criterionScores": {"Innovation": 30, "Feasibility": 15},
        "comments": "Strong prototype.",
    })
    assert score.status_code == 201
    score = score.json()
    assert score["criterionScores"] == {"Innovation": 25, "Feasibility": 15}
    assert score["totalScore"] == 65.0  # 25*2 + 15*1
    assert score["locked"] is False
    assert score["judgeUserId"] >= 1

    # Unknown rubric is rejected.
    missing = client.post("/api/scores", json={
        "rubricId": 999999,
        "competitorId": 42,
        "criterionScores": {"Innovation": 10},
    })
    assert missing.status_code == 404

    scores = client.get("/api/scores").json()
    assert any(s["id"] == score["id"] for s in scores)


def test_judge_scoring_and_tabulation(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    _enable_rubric_score(client)
    state_id = _create_state(client, "Texas", "TX")
    conference = _create_conference(client, state_id, "Texas State Conference")

    rubric = client.post("/api/rubrics", json={
        "conferenceId": conference["id"],
        "name": "Project Rubric",
        "criteria": [
            {"name": "Innovation", "maxPoints": 25, "weight": 2},
            {"name": "Feasibility", "maxPoints": 25, "weight": 1},
        ],
    }).json()

    client.post("/api/submissions", json={
        "conferenceId": conference["id"],
        "competitorId": 7,
        "fileUrl": "https://files.example.local/project-7.pdf",
    })

    # Admin scores competitor 7: 20*2 + 15*1 = 55.
    admin_score = client.post("/api/scores", json={
        "rubricId": rubric["id"],
        "competitorId": 7,
        "criterionScores": {"Innovation": 20, "Feasibility": 15},
    }).json()
    assert admin_score["totalScore"] == 55.0

    # A second judge scores the same competitor: 25*2 (clamped from 30) + 10*1 = 60.
    _create_judge(client, state_id, "judge@tx.local", "Texas Judge")
    judge_event = TestClient(client.app)
    login_as(judge_event, "judge@tx.local", "password")
    judge_score = judge_event.post("/api/scores", json={
        "rubricId": rubric["id"],
        "competitorId": 7,
        "criterionScores": {"Innovation": 30, "Feasibility": 10},
    }).json()
    assert judge_score["totalScore"] == 60.0
    assert judge_score["criterionScores"]["Innovation"] == 25  # clamped to max

    # Judges only see their own scores; admins see all.
    judge_scores = judge_event.get("/api/scores").json()
    assert [s["id"] for s in judge_scores] == [judge_score["id"]]
    admin_scores = client.get("/api/scores").json()
    assert {s["id"] for s in admin_scores} == {admin_score["id"], judge_score["id"]}

    # Tabulation averages the weighted totals and ranks competitors.
    tabulated = client.get(f"/api/scores/tabulate/{conference['id']}").json()
    assert tabulated["conferenceId"] == conference["id"]
    assert tabulated["scoreCount"] == 2
    assert len(tabulated["competitors"]) == 1
    row = tabulated["competitors"][0]
    assert row["competitorId"] == 7
    assert row["rank"] == 1
    assert row["judgeCount"] == 2
    assert row["submissionCount"] == 1
    assert row["weightedTotal"] == pytest.approx(57.5)  # (55 + 60) / 2

    # Judges may tabulate too.
    assert judge_event.get(f"/api/scores/tabulate/{conference['id']}").status_code == 200

    # Unknown conference is a 404.
    assert client.get("/api/scores/tabulate/999999").status_code == 404


def test_competitor_role_cannot_use_rubric_score(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    _enable_rubric_score(client)
    state_id = _create_state(client, "Florida", "FL")
    _create_conference(client, state_id, "Florida State Conference")

    client.post("/api/admin/users", json={
        "email": "student@fl.local",
        "name": "Fl Student",
        "password": "password",
        "role": "COMPETITOR",
        "stateId": state_id,
    })
    student_event = TestClient(client.app)
    login_as(student_event, "student@fl.local", "password")

    for path in RUBRIC_SCORE_PATHS:
        response = student_event.get(path)
        assert response.status_code == 403, f"{path} should be 403 for a competitor"