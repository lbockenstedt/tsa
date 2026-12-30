from __future__ import annotations
from typing import Any, Dict
from tsa.auth import hash_password
from tsa.store import JsonStore, utc_now_iso
from tsa.services.sample_fixtures import SAMPLE_STATES, SAMPLE_EVENTS, SAMPLE_USERS, SAMPLE_SESSIONS, SAMPLE_LOGINS

def get_sample_data_status(store: JsonStore) -> Dict[str, Any]:
    counts = {
        "states": sum(1 for s in store.list_states() if s.get("isSample", False)),
        "events": sum(1 for e in store.list_events() if e.get("isSample", False)),
        "sessions": sum(1 for s in store.list_sessions() if s.get("isSample", False)),
        "users": sum(1 for u in store.list_users() if u.get("isSample", False)),
    }
    return {
        "loaded": any(counts.values()),
        "counts": counts,
        "logins": SAMPLE_LOGINS,
    }

def load_sample_data(store: JsonStore) -> Dict[str, Any]:
    status = get_sample_data_status(store)
    if status["loaded"]:
        return {"ok": True, "alreadyLoaded": True, **status}

    now = utc_now_iso()
    pw_hash = hash_password("password")
    state_by_code = {}
    event_by_name = {}
    user_by_email = {}

    with store.transaction():
        for s in SAMPLE_STATES:
            st = store.save_state({
                "id": store.next_id("state"),
                **s,
                "createdAt": now,
                "isSample": True,
            })
            state_by_code[s["code"]] = st["id"]

        for e in SAMPLE_EVENTS:
            ev = store.save_event({
                "id": store.next_id("event"),
                "stateId": state_by_code[e["stateCode"]],
                "name": e["name"],
                "level": e["level"],
                "location": e["location"],
                "description": e["description"],
                "startsAt": e["startsAt"],
                "endsAt": e["endsAt"],
                "createdAt": now,
                "isSample": True,
            })
            event_by_name[e["name"]] = ev

        for u in SAMPLE_USERS:
            if not store.find_user_by_email(u["email"]):
                usr = store.save_user({
                    "id": store.next_id("user"),
                    "email": u["email"],
                    "passwordHash": pw_hash,
                    "name": u["name"],
                    "role": u["role"],
                    "stateId": state_by_code[u["stateCode"]],
                    "judgeRequested": bool(u.get("judgeRequested", False)),
                    "chapter": u.get("chapter"),
                    "createdAt": now,
                    "isSample": True,
                })
                user_by_email[u["email"]] = usr["id"]

        for sess in SAMPLE_SESSIONS:
            ev = event_by_name[sess["eventName"]]
            sess_id = store.next_id("session")
            slots = [{"id": store.next_id("slot"), **sl} for sl in sess["slots"]]
            signups = [
                {
                    "id": store.next_id("signup"),
                    "sessionId": sess_id,
                    "userId": user_by_email[su["email"]],
                    "role": su["role"],
                    "approved": bool(su["approved"]),
                    "timeSlotId": slots[su["slotIdx"]]["id"],
                    "isTeam": bool(su.get("isTeam", False)),
                    "teamName": su.get("teamName"),
                    "teamMembers": su.get("teamMembers"),
                    "chapter": su.get("chapter"),
                    "createdAt": now,
                }
                for su in sess.get("signups", [])
                if su["email"] in user_by_email
            ]
            store.save_session({
                "id": sess_id,
                "eventId": ev["id"],
                "stateId": ev["stateId"],
                "name": sess["name"],
                "description": sess["description"],
                "location": sess["location"],
                "startsAt": sess["startsAt"],
                "endsAt": sess["endsAt"],
                "signupClosesAt": sess["signupClosesAt"],
                "sessionType": sess["sessionType"],
                "participationMode": sess["participationMode"],
                "maxTeamSize": sess["maxTeamSize"],
                "timeSlots": slots,
                "status": "OPEN",
                "signups": signups,
                "assignments": [],
                "isSample": True,
            })

        # Seed sample documents for each event across GENERAL, SEARCH_EVENTS, and PORTAL
        ev_name = ev.get("name", f"Event {ev['id']}")
        slug = ev_name.lower().replace(" ", "-")[:24]
        for title, fname, repo, vis, body in [
            (f"{ev_name} — Rules & Overview", f"{slug}-rules.txt", "GENERAL", "PUBLIC",
             f"{ev_name}\n\nGeneral rules, check-in, and schedule overview.\n".encode()),
            (f"{ev_name} — Judge Rubric", f"{slug}-judge-rubric.txt", "GENERAL", "JUDGE_SIGNED_UP",
             f"{ev_name}\n\nConfidential judge scoring rubric and tie-breaker criteria.\n".encode()),
            (f"{ev_name} — Room & Slot Guide", f"{slug}-room-guide.txt", "SEARCH_EVENTS", "PUBLIC",
             f"{ev_name}\n\nRoom assignments and judging slot details.\n".encode()),
            (f"{ev_name} — Protected Prompts", f"{slug}-portal-prompts.txt", "PORTAL", "JUDGE_SIGNED_UP",
             f"{ev_name}\n\nProtected competition prompts released at portal unlock time.\n".encode()),
        ]:
            store.save_document({
                "scope": "EVENT",
                "eventId": ev["id"],
                "sessionId": None,
                "kind": "FILE",
                "title": title,
                "filename": fname,
                "contentType": "text/plain",
                "sizeBytes": len(body),
                "visibility": vis,
                "repo": repo,
                "uploadedBy": "sample-data",
                "createdAt": now,
                "isSample": True,
            }, body)

    return {"ok": True, "alreadyLoaded": False, **get_sample_data_status(store)}

def purge_sample_data(store: JsonStore) -> Dict[str, Any]:
    removed = 0

    with store.transaction():
        # Delete sample sessions
        for sess in store.list_sessions():
            if sess.get("isSample", False):
                store.delete_session(sess["id"])
                removed += 1

        # Delete sample events
        for event in store.list_events():
            if event.get("isSample", False):
                store.delete_event(event["id"])
                removed += 1

        # Delete sample users
        for user in store.list_users():
            if user.get("isSample", False):
                store.delete_user(user["id"])
                removed += 1

        # Delete sample states
        for state in store.list_states():
            if state.get("isSample", False) and not any(
                e["stateId"] == state["id"] for e in store.list_events() if not e.get("isSample", False)
            ) and not any(
                u["stateId"] == state["id"] for u in store.list_users() if not u.get("isSample", False)
            ):
                store.delete_state(state["id"])
                removed += 1

    return {"ok": True, "removed": removed, **get_sample_data_status(store)}
