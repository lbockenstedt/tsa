# TSA Digital Scoring Router (Phase 2 feature module)
# Rubrics, project submissions, digital scoring, and tabulation — all gated
# behind the `rubricScore` module flag.
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from tsa.auth import assert_state_access, is_super_admin, require_auth
from tsa.store import JsonStore, utc_now_iso

router = APIRouter(prefix="/api", tags=["rubric-score"])

RUBRIC_SCORE_ROLES = ("ADMIN", "JUDGE")


def _module_dependency(staff_only: bool):
    """Build a dependency that requires auth, the rubricScore flag, and optionally a judge/admin role."""

    async def dependency(request: Request) -> Dict[str, Any]:
        user = await require_auth(request)
        if staff_only and user.get("role") not in RUBRIC_SCORE_ROLES:
            raise HTTPException(403, "Judge or admin access required")
        store: JsonStore = request.app.state.store
        if not store.get_modules_config().get("rubricScore", False):
            raise HTTPException(403, "The 'rubricScore' module is disabled")
        return user

    return dependency


require_rubric_score_staff = _module_dependency(staff_only=True)


def _assert_conference_access(user: Dict[str, Any], store: JsonStore, conference_id: int) -> Dict[str, Any]:
    """Load an conference or 404, then enforce state-admin boundaries."""
    conference = store.get_conference(conference_id)
    if not conference:
        raise HTTPException(404, "Conference/conference not found")
    assert_state_access(user, conference.get("stateId"))
    return conference


# ── Rubrics ──────────────────────────────────────────────────────────────────

class CriterionIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=150)
    maxPoints: float = Field(..., gt=0)
    weight: float = Field(1.0, ge=0, le=10)


class RubricIn(BaseModel):
    conferenceId: int
    name: str = Field("", max_length=150)
    criteria: List[CriterionIn] = Field(..., min_length=1)


class RubricOut(BaseModel):
    id: int
    conferenceId: int
    name: str = ""
    criteria: List[Dict[str, Any]]


def _normalize_criteria(criteria: List[CriterionIn]) -> List[Dict[str, Any]]:
    """Dedupe criterion names and clamp weights; stored shape is {name, maxPoints, weight}."""
    seen = set()
    normalized: List[Dict[str, Any]] = []
    for criterion in criteria:
        name = criterion.name.strip()
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        normalized.append({"name": name, "maxPoints": criterion.maxPoints, "weight": criterion.weight})
    if not normalized:
        raise HTTPException(400, "Rubric must define at least one distinct criterion")
    return normalized


@router.get("/rubrics", response_model=List[RubricOut])
async def list_rubrics(
    request: Request,
    conferenceId: Optional[int] = None,
    user: Dict[str, Any] = Depends(require_rubric_score_staff),
):
    store: JsonStore = request.app.state.store
    rubrics = store.list_rubrics(conference_id=conferenceId)
    if not is_super_admin(user) and user.get("stateId") is not None:
        # Non-super-admins only see rubrics for conferences in their own state.
        allowed = {
            conference["id"]
            for conference in store.list_conferences(state_id=user.get("stateId"))
        }
        rubrics = [r for r in rubrics if r.get("conferenceId") in allowed]
    return rubrics


@router.post("/rubrics", status_code=201, response_model=RubricOut)
async def create_rubric(
    request: Request,
    body: RubricIn,
    user: Dict[str, Any] = Depends(require_rubric_score_staff),
):
    store: JsonStore = request.app.state.store
    _assert_conference_access(user, store, body.conferenceId)
    rubric = store.save_rubric({
        "conferenceId": body.conferenceId,
        "name": body.name.strip(),
        "criteria": _normalize_criteria(body.criteria),
        "createdBy": user.get("email"),
    })
    return rubric


# ── Submissions ──────────────────────────────────────────────────────────────

class SubmissionIn(BaseModel):
    conferenceId: int
    competitorId: int
    fileUrl: str = Field(..., min_length=1, max_length=2048)


@router.get("/submissions", response_model=List[Dict[str, Any]])
async def list_submissions(
    request: Request,
    conferenceId: Optional[int] = None,
    competitorId: Optional[int] = None,
    user: Dict[str, Any] = Depends(require_rubric_score_staff),
):
    store: JsonStore = request.app.state.store
    submissions = store.list_submissions(conference_id=conferenceId, competitor_id=competitorId)
    if not is_super_admin(user) and user.get("stateId") is not None:
        allowed = {conference["id"] for conference in store.list_conferences(state_id=user.get("stateId"))}
        submissions = [s for s in submissions if s.get("conferenceId") in allowed]
    return submissions


@router.post("/submissions", status_code=201, response_model=Dict[str, Any])
async def create_submission(
    request: Request,
    body: SubmissionIn,
    user: Dict[str, Any] = Depends(require_rubric_score_staff),
):
    store: JsonStore = request.app.state.store
    _assert_conference_access(user, store, body.conferenceId)
    submission = store.save_submission({
        "conferenceId": body.conferenceId,
        "competitorId": body.competitorId,
        "fileUrl": body.fileUrl.strip(),
        "submittedBy": user.get("email"),
    })
    return submission


# ── Scores ───────────────────────────────────────────────────────────────────

class ScoreIn(BaseModel):
    rubricId: int
    competitorId: int
    criterionScores: Dict[str, float] = Field(..., min_length=1)
    comments: str = Field("", max_length=4000)
    judgeUserId: Optional[int] = None
    locked: Optional[bool] = None


def _compute_score(rubric: Dict[str, Any], criterion_scores: Dict[str, float]) -> Dict[str, Any]:
    """Clamp submitted points to each criterion's max and compute the weighted total."""
    clamped: Dict[str, float] = {}
    total = 0.0
    for criterion in rubric.get("criteria") or []:
        name = str(criterion.get("name") or "")
        max_points = float(criterion.get("maxPoints") or 0)
        weight = float(criterion.get("weight") if criterion.get("weight") is not None else 1.0)
        raw = criterion_scores.get(name, criterion_scores.get(name.lower(), 0.0))
        try:
            points = float(raw)
        except (TypeError, ValueError):
            points = 0.0
        points = max(0.0, min(points, max_points))
        clamped[name] = points
        total += points * weight
    return {"criterionScores": clamped, "totalScore": round(total, 2)}


@router.get("/scores", response_model=List[Dict[str, Any]])
async def list_scores(
    request: Request,
    conferenceId: Optional[int] = None,
    rubricId: Optional[int] = None,
    competitorId: Optional[int] = None,
    user: Dict[str, Any] = Depends(require_rubric_score_staff),
):
    store: JsonStore = request.app.state.store
    scores = store.list_scores(
        conference_id=conferenceId, rubric_id=rubricId, competitor_id=competitorId
    )
    # Judges only see their own scoring; admins see everything in scope.
    if user.get("role") != "ADMIN":
        scores = [s for s in scores if s.get("judgeUserId") == user.get("id")]
    return scores


@router.post("/scores", status_code=201, response_model=Dict[str, Any])
async def create_score(
    request: Request,
    body: ScoreIn,
    user: Dict[str, Any] = Depends(require_rubric_score_staff),
):
    store: JsonStore = request.app.state.store
    rubric = store.get_rubric(body.rubricId)
    if not rubric:
        raise HTTPException(404, "Rubric not found")
    _assert_conference_access(user, store, rubric.get("conferenceId"))
    if user.get("role") != "ADMIN":
        # Non-admins may only score as themselves.
        judge_user_id = user.get("id")
    else:
        judge_user_id = body.judgeUserId if body.judgeUserId is not None else user.get("id")
    computed = _compute_score(rubric, body.criterionScores)
    score = store.save_score({
        "rubricId": body.rubricId,
        "judgeUserId": judge_user_id,
        "competitorId": body.competitorId,
        "criterionScores": computed["criterionScores"],
        "totalScore": computed["totalScore"],
        "comments": body.comments.strip(),
        "locked": bool(body.locked) if body.locked is not None else False,
    })
    return score


# ── Tabulation ───────────────────────────────────────────────────────────────

@router.get("/scores/tabulate/{conference_id}", response_model=Dict[str, Any])
async def tabulate_scores(
    request: Request,
    conference_id: int,
    user: Dict[str, Any] = Depends(require_rubric_score_staff),
):
    """Aggregate every rubric score for an conference into a weighted, ranked leaderboard."""
    store: JsonStore = request.app.state.store
    conference = _assert_conference_access(user, store, conference_id)
    rubrics = store.list_rubrics(conference_id=conference_id)
    scores = store.list_scores(conference_id=conference_id)
    submissions = store.list_submissions(conference_id=conference_id)

    competitors: Dict[int, Dict[str, Any]] = {}
    for score in scores:
        competitor_id = score.get("competitorId")
        if competitor_id is None:
            continue
        entry = competitors.setdefault(competitor_id, {
            "competitorId": competitor_id,
            "judgeCount": 0,
            "rubricScores": [],
            "criterionAverages": {},
            "weightedTotal": 0.0,
        })
        rubric = store.get_rubric(score.get("rubricId")) or {}
        criterion_scores = score.get("criterionScores") or {}
        entry["judgeCount"] += 1
        entry["rubricScores"].append({
            "rubricId": score.get("rubricId"),
            "rubricName": rubric.get("name") or "",
            "totalScore": score.get("totalScore"),
            "locked": bool(score.get("locked")),
        })
        for criterion in rubric.get("criteria") or []:
            name = str(criterion.get("name") or "")
            weight = float(criterion.get("weight") if criterion.get("weight") is not None else 1.0)
            try:
                points = float(criterion_scores.get(name, 0.0))
            except (TypeError, ValueError):
                points = 0.0
            bucket = entry["criterionAverages"].setdefault(
                name, {"sum": 0.0, "count": 0, "weight": weight}
            )
            bucket["sum"] += points
            bucket["count"] += 1
            entry["weightedTotal"] += points * weight

    submission_counts: Dict[int, int] = {}
    for submission in submissions:
        cid = submission.get("competitorId")
        if cid is not None:
            submission_counts[cid] = submission_counts.get(cid, 0) + 1

    leaderboard = []
    for competitor_id, entry in competitors.items():
        criterion_averages = {
            name: {
                "averagePoints": round(values["sum"] / values["count"], 2) if values["count"] else 0.0,
                "weight": values["weight"],
            }
            for name, values in entry["criterionAverages"].items()
        }
        leaderboard.append({
            "competitorId": competitor_id,
            "judgeCount": entry["judgeCount"],
            "submissionCount": submission_counts.get(competitor_id, 0),
            "rubricScores": entry["rubricScores"],
            "criterionAverages": criterion_averages,
            "weightedTotal": round(entry["weightedTotal"] / entry["judgeCount"], 2)
            if entry["judgeCount"]
            else 0.0,
        })
    leaderboard.sort(key=lambda row: (-row["weightedTotal"], row["competitorId"]))
    for rank, row in enumerate(leaderboard, start=1):
        row["rank"] = rank

    return {
        "conferenceId": conference_id,
        "conferenceName": conference.get("name"),
        "rubricCount": len(rubrics),
        "scoreCount": len(scores),
        "competitors": leaderboard,
    }