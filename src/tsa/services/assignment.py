from __future__ import annotations
from typing import Any, Dict, List
from fastapi import HTTPException

from tsa.store import JsonStore

DEFAULT_JUDGES_PER_ROOM = 3

def place_competitors(slots: List[Dict[str, Any]], competitor_signups: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    slots = sorted(slots, key=lambda x: x["startsAt"])
    placements = []
    slot_by_id = {s["id"]: s for s in slots}
    slot_capacity = {slot["id"]: slot.get("capacity", float("inf")) for slot in slots}

    for signup in competitor_signups:
        chosen_slot_id = signup.get("timeSlotId")
        if chosen_slot_id in slot_capacity and slot_capacity[chosen_slot_id] > 0:
            placements.append({
                "competitorUserId": signup["userId"],
                "signupId": signup.get("id"),
                "timeSlotId": chosen_slot_id,
                "room": slot_by_id[chosen_slot_id].get("room") or slot_by_id[chosen_slot_id].get("name") or "Main"
            })
            slot_capacity[chosen_slot_id] -= 1
        else:
            for slot in slots:
                if slot_capacity[slot["id"]] > 0:
                    placements.append({
                        "competitorUserId": signup["userId"],
                        "signupId": signup.get("id"),
                        "timeSlotId": slot["id"],
                        "room": slot_by_id[slot["id"]].get("room") or slot_by_id[slot["id"]].get("name") or "Main"
                    })
                    slot_capacity[slot["id"]] -= 1
                    break
            else:
                raise HTTPException(409, "Not enough capacity across time slots for all competitors")

    return placements

def assign_judges_to_slots(competitor_placements: List[Dict[str, Any]], slots: List[Dict[str, Any]], judge_signups: List[Dict[str, Any]], judges_per_room: int = DEFAULT_JUDGES_PER_ROOM) -> List[Dict[str, Any]]:
    occupied_ids = sorted({p["timeSlotId"] for p in competitor_placements})
    placements = []
    slot_by_id = {s["id"]: s for s in slots}
    judge_count = {sid: 0 for sid in occupied_ids}

    for signup in judge_signups:
        chosen_id = signup.get("timeSlotId")
        if chosen_id in slot_by_id and chosen_id in occupied_ids:
            # Place judge in their chosen timeSlotId
            placements.append({
                "judgeUserId": signup["userId"],
                "timeSlotId": chosen_id,
                "room": slot_by_id[chosen_id].get("room") or "Main"
            })
            judge_count[chosen_id] += 1
        else:
            # Fall back to spreading evenly across occupied_ids
            assigned = False
            for sid in occupied_ids:
                if judge_count[sid] < judges_per_room:
                    placements.append({
                        "judgeUserId": signup["userId"],
                        "timeSlotId": sid,
                        "room": slot_by_id[sid].get("room") or "Main"
                    })
                    judge_count[sid] += 1
                    assigned = True
                    break
            if not assigned:
                # If all rooms are full, spread extra judges evenly
                min_judges = min(judge_count.values())
                for sid in occupied_ids:
                    if judge_count[sid] == min_judges:
                        placements.append({
                            "judgeUserId": signup["userId"],
                            "timeSlotId": sid,
                            "room": slot_by_id[sid].get("room") or "Main"
                        })
                        judge_count[sid] += 1
                        break

    return placements

def build_assignment_rows(competitor_placements: List[Dict[str, Any]], judge_placements: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    assignment_rows = []
    competitor_by_slot = {p["timeSlotId"]: [] for p in competitor_placements}
    judge_by_slot = {p["timeSlotId"]: [] for p in judge_placements}

    for p in competitor_placements:
        competitor_by_slot[p["timeSlotId"]].append(p)

    for p in judge_placements:
        judge_by_slot[p["timeSlotId"]].append(p)

    for slot_id in competitor_by_slot:
        if slot_id in judge_by_slot:
            for competitor in competitor_by_slot[slot_id]:
                for judge in judge_by_slot[slot_id]:
                    assignment_rows.append({
                        "competitorUserId": competitor["competitorUserId"],
                        "signupId": competitor.get("signupId"),
                        "judgeUserId": judge["judgeUserId"],
                        "timeSlotId": slot_id,
                        "room": competitor["room"]
                    })

    return assignment_rows

def run_assignment(store: JsonStore, session_id: int) -> List[Dict[str, Any]]:
    with store.transaction():
        session = store.get_session(session_id)
        if not session:
            raise HTTPException(404, "Session not found")
        if not session.get("timeSlots"):
            raise HTTPException(400, "Session has no time slots")
        signups = session.get("signups", [])
        competitor_signups = [s for s in signups if s["role"] == "COMPETITOR"]
        if not competitor_signups:
            raise HTTPException(400, "No competitors signed up")
        judge_signups = [s for s in signups if s["role"] == "JUDGE" and s.get("approved", True)]
        if not judge_signups:
            raise HTTPException(400, "No authorized judges signed up")

        slots = session["timeSlots"]
        competitor_placements = place_competitors(slots, competitor_signups)
        judge_placements = assign_judges_to_slots(competitor_placements, slots, judge_signups)
        assignments = build_assignment_rows(competitor_placements, judge_placements)

        # Assign auto-increment IDs
        for assignment in assignments:
            assignment["id"] = store.next_id("assignment")
            assignment["sessionId"] = session_id
            assignment["eventId"] = session["eventId"]
            assignment["stateId"] = session["stateId"]

        session["assignments"] = assignments
        session["status"] = "ASSIGNED"
        store.save_session(session)

        return assignments
