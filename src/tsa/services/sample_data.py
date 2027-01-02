from __future__ import annotations
from typing import Any, Dict
from tsa.auth import hash_password
from tsa.store import JsonStore, utc_now_iso
from tsa.services.sample_fixtures import SAMPLE_STATES, SAMPLE_CONFERENCES, SAMPLE_USERS, SAMPLE_EVENTS, SAMPLE_LOGINS

def get_sample_data_status(store: JsonStore) -> Dict[str, Any]:
    counts = {
        "states": sum(1 for s in store.list_states() if s.get("isSample", False)),
        "conferences": sum(1 for e in store.list_conferences() if e.get("isSample", False)),
        "events": sum(1 for s in store.list_events() if s.get("isSample", False)),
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
    conference_by_name = {}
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

        for e in SAMPLE_CONFERENCES:
            ev = store.save_conference({
                "id": store.next_id("conference"),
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
            conference_by_name[e["name"]] = ev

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

        for sess in SAMPLE_EVENTS:
            ev = conference_by_name.get(sess["conferenceName"])
            if not ev:
                continue
            sess_id = store.next_id("event")
            slots = [{"id": store.next_id("slot"), **sl} for sl in sess["slots"]]
            signups = [
                {
                    "id": store.next_id("signup"),
                    "eventId": sess_id,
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
            store.save_event({
                "id": sess_id,
                "conferenceId": ev["id"],
                "stateId": ev["stateId"],
                "name": sess["name"],
                "description": sess["description"],
                "location": sess["location"],
                "startsAt": sess["startsAt"],
                "endsAt": sess["endsAt"],
                "signupClosesAt": sess["signupClosesAt"],
                "eventType": sess["eventType"],
                "participationMode": sess["participationMode"],
                "maxTeamSize": sess["maxTeamSize"],
                "timeSlots": slots,
                "status": "OPEN",
                "signups": signups,
                "assignments": [],
                "isSample": True,
            })

        # Seed 200 overlapping scale-test events (Virtual & In-Person, HS & MS) + random judge assignments
        scale_conferences = [ev for ev in conference_by_name.values() if ev.get("category", "PUBLIC") == "PUBLIC"] or list(conference_by_name.values())
        judge_emails = [u["email"] for u in SAMPLE_USERS if u.get("role") == "JUDGE" and u["email"] in user_by_email]
        scale_times = [
            ("2099-04-10T09:00:00Z", "2099-04-10T12:00:00Z"),
            ("2099-04-10T09:30:00Z", "2099-04-10T11:30:00Z"),
            ("2099-04-10T10:00:00Z", "2099-04-10T13:00:00Z"),
            ("2099-04-10T11:00:00Z", "2099-04-10T14:00:00Z"),
            ("2099-04-11T09:00:00Z", "2099-04-11T12:00:00Z"),
            ("2099-04-11T10:00:00Z", "2099-04-11T13:00:00Z"),
        ]
        if scale_conferences:
            for i in range(1, 201):
                ev = scale_conferences[i % len(scale_conferences)]
                is_virt = (i % 2 == 0)
                mode = "Virtual" if is_virt else "In-Person"
                st, en = scale_times[i % len(scale_times)]
                sess_id = store.next_id("event")
                slot_id = store.next_id("slot")
                room = "Virtual (Zoom)" if is_virt else f"Room {100 + (i % 20)}"
                signups = []
                if judge_emails and i <= 28:
                    j_email = judge_emails[i % len(judge_emails)]
                    signups.append({
                        "id": store.next_id("signup"),
                        "eventId": sess_id,
                        "userId": user_by_email[j_email],
                        "role": "JUDGE",
                        "approved": True,
                        "timeSlotId": slot_id,
                        "isTeam": False,
                        "teamName": "",
                        "teamMembers": [],
                        "chapter": "",
                        "createdAt": now,
                    })
                day = 10 + (i % 4)
                hour = 8 + (i % 8)
                st = f"2099-04-{day:02d}T{hour:02d}:30:00Z"
                en = f"2099-04-{day:02d}T{hour + 1:02d}:30:00Z"
                tsa_names = [
                    "Animatronics", "Architectural Design", "Audio Podcasting", "Biotechnology Design",
                    "Board Game Design", "CAD Architecture", "CAD Engineering", "Chapter Team",
                    "Children's Stories", "Coding", "Cybersecurity", "Data Science and Analytics",
                    "Debating Technological Issues", "Digital Video Production", "Dragster Design",
                    "Drone Challenge", "Engineering Design", "Essays on Technology",
                    "Extemporaneous Speech", "Fashion Design and Technology", "Flight Endurance",
                    "Forensic Science", "Future Technology Teacher", "Geospatial Technology",
                    "Manufacturing Prototype", "Microcontroller Design", "Music Production",
                    "On Demand Video", "Photographic Technology", "Prepared Presentation",
                    "Promotional Design", "Robotics", "Software Development",
                    "Structural Design and Engineering", "System Control Technology",
                    "Technology Bowl", "Technology Problem Solving", "Transportation Modeling",
                    "Video Game Design", "Webmaster",
                ]
                real_name = tsa_names[(i - 1) % len(tsa_names)]
                store.save_event({
                    "id": sess_id,
                    "conferenceId": ev["id"],
                    "stateId": ev["stateId"],
                    "name": real_name,
                    "description": f"Competitive judging and rubric evaluation for {real_name}.",
                    "location": "Virtual" if is_virt else f"Room {100 + (i % 20)}",
                    "startsAt": st,
                    "endsAt": en,
                    "signupClosesAt": "2099-04-09T23:59:00Z",
                    "eventType": "VIRTUAL" if i % 3 == 0 else ("INTERVIEW" if i % 5 == 0 else "COMPETITION"),
                    "level": "HS" if is_virt else "MS",
                    "participationMode": "BOTH",
                    "maxTeamSize": 4,
                    "timeSlots": [
                        {"id": slot_id, "part": "COMPETITION", "room": room, "startsAt": st, "endsAt": en, "capacity": 25, "judgeCapacity": 4},
                        {"id": store.next_id("slots"), "part": "INTERVIEW", "room": f"{room}B", "startsAt": st, "endsAt": en, "capacity": 15, "judgeCapacity": 3},
                        {"id": store.next_id("slots"), "part": "VIRTUAL", "room": "Virtual", "startsAt": st, "endsAt": en, "capacity": 30, "judgeCapacity": 3},
                    ],
                    "status": "OPEN",
                    "signups": signups,
                    "assignments": [],
                    "isSample": True,
                })

        # Seed sample documents for each conference across GENERAL, SEARCH_CONFERENCES, and PORTAL
        for ev in conference_by_name.values():
            ev_name = ev.get("name", f"Conference {ev['id']}")
            slug = ev_name.lower().replace(" ", "-")[:24]
            for title, fname, repo, vis, body in [
                (f"{ev_name} — Rules & Overview", f"{slug}-rules.txt", "GENERAL", "PUBLIC",
                 f"{ev_name}\n\nGeneral rules, check-in, and schedule overview.\n".encode()),
                (f"{ev_name} — Judge Rubric", f"{slug}-judge-rubric.txt", "GENERAL", "JUDGE_SIGNED_UP",
                 f"{ev_name}\n\nConfidential judge scoring rubric and tie-breaker criteria.\n".encode()),
                (f"{ev_name} — Protected Prompts", f"{slug}-portal-prompts.txt", "PORTAL", "JUDGE_SIGNED_UP",
                 f"{ev_name}\n\nProtected competition prompts released at portal unlock time.\n".encode()),
            ]:
                store.save_document({
                    "scope": "CONFERENCE",
                    "conferenceId": ev["id"],
                    "eventId": None,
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
        # Delete sample events
        for sess in store.list_events():
            if sess.get("isSample", False):
                store.delete_event(sess["id"])
                removed += 1

        # Delete sample conferences
        for conference in store.list_conferences():
            if conference.get("isSample", False):
                store.delete_conference(conference["id"])
                removed += 1

        # Delete sample users
        for user in store.list_users():
            if user.get("isSample", False):
                store.delete_user(user["id"])
                removed += 1

        # Delete sample states
        for state in store.list_states():
            if state.get("isSample", False) and not any(
                e["stateId"] == state["id"] for e in store.list_conferences() if not e.get("isSample", False)
            ) and not any(
                u["stateId"] == state["id"] for u in store.list_users() if not u.get("isSample", False)
            ):
                store.delete_state(state["id"])
                removed += 1

    return {"ok": True, "removed": removed, **get_sample_data_status(store)}
