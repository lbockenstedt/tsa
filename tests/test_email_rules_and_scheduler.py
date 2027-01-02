from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from tests.conftest import login_as
from tsa.services.email_scheduler import process_due_email_rules


def _create_state_and_users(client: TestClient, name: str, code: str) -> dict:
    st = client.post("/api/states", json={"name": name, "code": code}).json()
    st_id = st["id"]
    prefix = code.lower()

    admin_res = client.post(
        "/api/admin/users",
        json={"email": f"admin@{prefix}.local", "password": "password123", "name": f"{code} Admin", "role": "ADMIN", "stateId": st_id},
    )
    assert admin_res.status_code == 201
    judge1 = client.post(
        "/api/admin/users",
        json={"email": f"judge1@{prefix}.local", "password": "password123", "name": f"{code} Judge One", "role": "JUDGE", "stateId": st_id},
    )
    assert judge1.status_code == 201
    judge2 = client.post(
        "/api/admin/users",
        json={"email": f"judge2@{prefix}.local", "password": "password123", "name": f"{code} Judge Two", "role": "JUDGE", "stateId": st_id},
    )
    assert judge2.status_code == 201
    student1 = client.post(
        "/api/admin/users",
        json={"email": f"student1@{prefix}.local", "password": "password123", "name": f"{code} Student One", "role": "COMPETITOR", "stateId": st_id},
    )
    assert student1.status_code == 201
    return {
        "stateId": st_id,
        "adminEmail": f"admin@{prefix}.local",
        "judge1Email": f"judge1@{prefix}.local",
        "judge2Email": f"judge2@{prefix}.local",
        "student1Email": f"student1@{prefix}.local",
    }


def _create_conference_with_event(client: TestClient, state_id: int, start_dt: datetime, end_dt: datetime, name: str = "State Conference") -> tuple[int, int, int]:
    ev_res = client.post(
        "/api/conferences",
        json={
            "stateId": state_id,
            "name": name,
            "level": "STATE",
            "description": "Short conference overview",
            "details": "Detailed instructions: Arrive at 8 AM in Hall B.",
            "location": "Convention Center",
            "startsAt": start_dt.isoformat().replace("+00:00", "Z"),
            "endsAt": end_dt.isoformat().replace("+00:00", "Z"),
        },
    )
    assert ev_res.status_code == 201
    ev_id = ev_res.json()["id"]

    sess_res = client.post(
        "/api/events",
        json={
            "conferenceId": ev_id,
            "name": "Robotics Challenge",
            "description": "Build and compete",
            "details": "Bring safety glasses.",
            "location": "Room 101",
            "startsAt": start_dt.isoformat().replace("+00:00", "Z"),
            "endsAt": end_dt.isoformat().replace("+00:00", "Z"),
            "signupClosesAt": (start_dt - timedelta(days=1)).isoformat().replace("+00:00", "Z"),
            "eventType": "COMPETITION",
            "participationMode": "BOTH",
            "timeSlots": [
                {
                    "startsAt": start_dt.isoformat().replace("+00:00", "Z"),
                    "endsAt": (start_dt + timedelta(hours=2)).isoformat().replace("+00:00", "Z"),
                    "capacity": 10,
                    "room": "Room 101",
                    "judgeCapacity": 2,
                }
            ],
        },
    )
    assert sess_res.status_code == 201
    sess = sess_res.json()
    return ev_id, sess["id"], sess["timeSlots"][0]["id"]


def test_email_rules_crud_and_state_rbac(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    ks = _create_state_and_users(client, "Kansas", "KS")
    mo = _create_state_and_users(client, "Missouri", "MO")
    now = datetime.now(timezone.utc)
    ks_ev_id, _, _ = _create_conference_with_event(client, ks["stateId"], now + timedelta(days=10), now + timedelta(days=10, hours=4), "KS State")
    mo_ev_id, _, _ = _create_conference_with_event(client, mo["stateId"], now + timedelta(days=12), now + timedelta(days=12, hours=4), "MO State")

    # Super admin creates GLOBAL, STATE, and CONFERENCE rules
    r_global = client.post(
        "/api/admin/email-rules",
        json={
            "name": "Global Pre-Conference Reminder",
            "scope": "GLOBAL",
            "recipientRoles": ["JUDGE"],
            "triggerType": "RELATIVE_TO_CONFERENCE",
            "offsetValue": 3,
            "offsetUnit": "DAYS",
            "offsetDirection": "BEFORE",
            "referencePoint": "CONFERENCE_START",
            "subject": "Reminder: {conference_name}",
            "body": "Hello {recipient_name}, {conference_name} starts soon!",
        },
    )
    assert r_global.status_code == 201
    global_id = r_global.json()["id"]

    r_mo = client.post(
        "/api/admin/email-rules",
        json={
            "name": "MO Conference Rule",
            "scope": "CONFERENCE",
            "conferenceId": mo_ev_id,
            "recipientRoles": ["STUDENT"],
            "triggerType": "ON_SIGNUP",
            "subject": "Welcome to {conference_name}",
            "body": "Hi {recipient_name}",
        },
    )
    assert r_mo.status_code == 201
    mo_rule_id = r_mo.json()["id"]

    # Validation checks
    bad_rel = client.post(
        "/api/admin/email-rules",
        json={
            "name": "Bad Relative",
            "scope": "CONFERENCE",
            "conferenceId": ks_ev_id,
            "recipientRoles": ["JUDGE"],
            "triggerType": "RELATIVE_TO_CONFERENCE",
            "subject": "Hi",
            "body": "Body",
        },
    )
    assert bad_rel.status_code == 400

    bad_date = client.post(
        "/api/admin/email-rules",
        json={
            "name": "Bad Date",
            "scope": "STATE",
            "stateId": ks["stateId"],
            "recipientRoles": ["ADMIN"],
            "triggerType": "SPECIFIC_DATE",
            "scheduledAt": "not-a-date",
            "subject": "Hi",
            "body": "Body",
        },
    )
    assert bad_date.status_code == 400

    # State admin RBAC checks
    client.post("/api/auth/logout")
    login_as(client, ks["adminEmail"], "password123")

    assert client.post(
        "/api/admin/email-rules",
        json={"name": "Try Global", "scope": "GLOBAL", "recipientRoles": ["JUDGE"], "triggerType": "ON_SIGNUP", "subject": "S", "body": "B"},
    ).status_code == 403
    assert client.post(
        "/api/admin/email-rules",
        json={"name": "Try MO", "scope": "CONFERENCE", "conferenceId": mo_ev_id, "recipientRoles": ["JUDGE"], "triggerType": "ON_SIGNUP", "subject": "S", "body": "B"},
    ).status_code == 403
    assert client.patch(f"/api/admin/email-rules/{global_id}", json={"enabled": False}).status_code == 403
    assert client.patch(f"/api/admin/email-rules/{mo_rule_id}", json={"enabled": False}).status_code == 403
    assert client.delete(f"/api/admin/email-rules/{mo_rule_id}").status_code == 403
    assert client.post(f"/api/admin/email-rules/{mo_rule_id}/send-now").status_code == 403
    assert client.get("/api/admin/email-rules", params={"stateId": mo["stateId"]}).status_code == 403

    ks_list = client.get("/api/admin/email-rules").json()["rules"]
    assert all(r["id"] not in (global_id, mo_rule_id) for r in ks_list)

    # Judge cannot access email rules
    client.post("/api/auth/logout")
    login_as(client, ks["judge1Email"], "password123")
    assert client.get("/api/admin/email-rules").status_code == 403


def test_relative_before_and_after_conference_scheduler_and_dedupe(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    sent: list[tuple[str, str, str]] = []
    monkeypatch.setattr(
        "tsa.services.email_scheduler.send_mail",
        lambda to, subject, text, store=None, smtp_override=None: sent.append((to, subject, text)) or True,
    )

    login_as(client, "admin@tsa.local", "password")
    ks = _create_state_and_users(client, "Kansas", "KS")
    start_dt = datetime(2027, 5, 20, 14, 0, 0, tzinfo=timezone.utc)
    end_dt = datetime(2027, 5, 20, 18, 0, 0, tzinfo=timezone.utc)
    ev_id, sess_id, slot_id = _create_conference_with_event(client, ks["stateId"], start_dt, end_dt, "KS Spring Expo")

    # Sign up judge1 and student1 (judge2 stays unsigned-up)
    client.post("/api/auth/logout")
    login_as(client, ks["judge1Email"], "password123")
    assert client.post(f"/api/events/{sess_id}/signups", json={"role": "JUDGE", "timeSlotId": slot_id, "phone": "555-111-2222"}).status_code == 201

    client.post("/api/auth/logout")
    login_as(client, ks["student1Email"], "password123")
    assert client.post(f"/api/events/{sess_id}/signups", json={"role": "COMPETITOR", "timeSlotId": slot_id}).status_code == 201

    login_as(client, ks["adminEmail"], "password123")
    # Rule 1: 3 days BEFORE conference start -> signed-up JUDGE
    r1 = client.post(
        "/api/admin/email-rules",
        json={
            "name": "3-Day Judge Thank You Reminder",
            "scope": "CONFERENCE",
            "conferenceId": ev_id,
            "recipientRoles": ["JUDGE"],
            "recipientScope": "CONFERENCE_SIGNUPS",
            "triggerType": "RELATIVE_TO_CONFERENCE",
            "offsetValue": 3,
            "offsetUnit": "DAYS",
            "offsetDirection": "BEFORE",
            "referencePoint": "CONFERENCE_START",
            "subject": "Thank you reminder: {conference_name}",
            "body": "Hi {recipient_name}, {conference_description} | {conference_details}",
        },
    )
    assert r1.status_code == 201

    # Rule 2: 2 hours AFTER conference end -> signed-up STUDENT
    r2 = client.post(
        "/api/admin/email-rules",
        json={
            "name": "Post-Conference Student Follow-up",
            "scope": "CONFERENCE",
            "conferenceId": ev_id,
            "recipientRoles": ["STUDENT"],
            "recipientScope": "CONFERENCE_SIGNUPS",
            "triggerType": "RELATIVE_TO_CONFERENCE",
            "offsetValue": 2,
            "offsetUnit": "HOURS",
            "offsetDirection": "AFTER",
            "referencePoint": "CONFERENCE_END",
            "subject": "Thanks for competing in {conference_name}",
            "body": "Great job {recipient_name}!",
        },
    )
    assert r2.status_code == 201

    # Rule 3: 1 day BEFORE conference start (STATE reusable) -> ADMIN
    r3 = client.post(
        "/api/admin/email-rules",
        json={
            "name": "Admin Day-Before Checklist",
            "scope": "STATE",
            "stateId": ks["stateId"],
            "recipientRoles": ["ADMIN"],
            "recipientScope": "STATE_USERS",
            "triggerType": "RELATIVE_TO_CONFERENCE",
            "offsetValue": 1,
            "offsetUnit": "DAYS",
            "offsetDirection": "BEFORE",
            "referencePoint": "CONFERENCE_START",
            "subject": "Admin checklist for {conference_name}",
            "body": "Ready for {conference_name}, {recipient_name}",
        },
    )
    assert r3.status_code == 201

    store = client.app.state.store
    sent.clear()

    # 5 days before -> nothing due
    res_early = process_due_email_rules(store, now=start_dt - timedelta(days=5))
    assert res_early["sentCount"] == 0
    assert sent == []

    # 3 days before (+5 min) -> Rule 1 fires only to judge1 (NOT judge2)
    res_3d = process_due_email_rules(store, now=start_dt - timedelta(days=3) + timedelta(minutes=5))
    assert res_3d["sentCount"] == 1
    assert len(sent) == 1
    assert sent[0][0] == ks["judge1Email"]
    assert "KS Spring Expo" in sent[0][1]
    assert "Short conference overview" in sent[0][2]
    assert "Detailed instructions: Arrive at 8 AM in Hall B." in sent[0][2]

    # Re-run at same time -> deduped
    res_repeat = process_due_email_rules(store, now=start_dt - timedelta(days=3) + timedelta(minutes=5))
    assert res_repeat["sentCount"] == 0
    assert res_repeat["skippedCount"] >= 1

    # 1 day before -> Rule 3 fires to state admin + super admin
    sent.clear()
    res_1d = process_due_email_rules(store, now=start_dt - timedelta(days=1) + timedelta(minutes=1))
    assert res_1d["sentCount"] == 2
    assert {m[0] for m in sent} == {ks["adminEmail"], "admin@tsa.local"}

    # 2 hours after conference end -> Rule 2 fires to student1
    sent.clear()
    res_after = process_due_email_rules(store, now=end_dt + timedelta(hours=2, minutes=1))
    assert res_after["sentCount"] == 1
    assert sent[0][0] == ks["student1Email"]


def test_specific_date_state_users_and_manual_send_now_preview_test(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    sent: list[tuple[str, str, str]] = []
    fake_send = lambda to, subject, text, store=None, smtp_override=None: sent.append((to, subject, text)) or True
    monkeypatch.setattr("tsa.services.email_scheduler.send_mail", fake_send)
    monkeypatch.setattr("tsa.routes.email_rules.send_mail", fake_send)

    login_as(client, "admin@tsa.local", "password")
    ks = _create_state_and_users(client, "Kansas", "KS")

    # Specific date rule in the past targeting all Judges & Students in state
    past_dt = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat().replace("+00:00", "Z")
    rule_res = client.post(
        "/api/admin/email-rules",
        json={
            "name": "All State Judges & Students Invite",
            "scope": "STATE",
            "stateId": ks["stateId"],
            "recipientRoles": ["JUDGE", "STUDENT"],
            "recipientScope": "STATE_USERS",
            "triggerType": "SPECIFIC_DATE",
            "scheduledAt": past_dt,
            "subject": "Join {state_name} TSA!",
            "body": "Hello {recipient_name} ({recipient_role})",
        },
    )
    assert rule_res.status_code == 201
    rule_id = rule_res.json()["id"]

    # Preview
    prev = client.post(
        "/api/admin/email-rules/preview",
        json={"subject": "Hi {recipient_name}", "body": "Conference: {conference_name} ({conference_details})", "stateId": ks["stateId"]},
    )
    assert prev.status_code == 200
    assert "Kansas State Conference" in prev.json()["body"]

    # Test send
    test_res = client.post(f"/api/admin/email-rules/{rule_id}/test", json={"toEmail": "preview@example.org"})
    assert test_res.status_code == 200
    assert test_res.json()["delivered"] is True
    assert sent[-1][0] == "preview@example.org"

    # Run due via API -> sends to judge1, judge2, student1 (all in KS state)
    sent.clear()
    due_res = client.post("/api/admin/email-rules/run-due")
    assert due_res.status_code == 200
    assert due_res.json()["sentCount"] == 3
    assert {m[0] for m in sent} == {ks["judge1Email"], ks["judge2Email"], ks["student1Email"]}

    # Send Now (manual force) sends again even though already delivered
    sent.clear()
    now_res = client.post(f"/api/admin/email-rules/{rule_id}/send-now")
    assert now_res.status_code == 200
    assert now_res.json()["sentCount"] == 3

    deliveries = client.get("/api/admin/email-rules/deliveries", params={"ruleId": rule_id}).json()["deliveries"]
    assert len(deliveries) == 6


def test_on_signup_rules_for_judge_student_and_admin(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    sent_rules: list[tuple[str, str, str]] = []
    monkeypatch.setattr(
        "tsa.services.email_scheduler.send_mail",
        lambda to, subject, text, store=None, smtp_override=None: sent_rules.append((to, subject, text)) or True,
    )

    login_as(client, "admin@tsa.local", "password")
    ks = _create_state_and_users(client, "Kansas", "KS")
    start_dt = datetime.now(timezone.utc) + timedelta(days=7)
    end_dt = start_dt + timedelta(hours=3)
    ev_id, sess_id, slot_id = _create_conference_with_event(client, ks["stateId"], start_dt, end_dt, "KS Nationals Prep")

    # Rule 1: ON_SIGNUP for STUDENT + ADMIN
    assert client.post(
        "/api/admin/email-rules",
        json={
            "name": "Student & Admin Signup Alert",
            "scope": "STATE",
            "stateId": ks["stateId"],
            "recipientRoles": ["STUDENT", "ADMIN"],
            "triggerType": "ON_SIGNUP",
            "subject": "Signup Notice: {conference_name}",
            "body": "Hi {recipient_name}, {signup_user_name} ({signup_user_email}) signed up as {signup_role}.",
        },
    ).status_code == 201

    # Rule 2: ON_SIGNUP for JUDGE
    assert client.post(
        "/api/admin/email-rules",
        json={
            "name": "Judge Custom Welcome",
            "scope": "CONFERENCE",
            "conferenceId": ev_id,
            "recipientRoles": ["JUDGE"],
            "triggerType": "ON_SIGNUP",
            "subject": "Welcome Judge {recipient_name}",
            "body": "Slots:\n{slots_summary}",
        },
    ).status_code == 201

    sent_rules.clear()
    # Student signup triggers Rule 1 for student1 + admins
    client.post("/api/auth/logout")
    login_as(client, ks["student1Email"], "password123")
    assert client.post(f"/api/events/{sess_id}/signups", json={"role": "COMPETITOR", "timeSlotId": slot_id}).status_code == 201

    recipients_after_student = {m[0] for m in sent_rules}
    assert recipients_after_student == {ks["student1Email"], ks["adminEmail"], "admin@tsa.local"}
    assert any("STUDENT" in m[2] and ks["student1Email"] in m[2] for m in sent_rules)

    # Batch judge signup triggers Rule 2 for judge1
    sent_rules.clear()
    client.post("/api/auth/logout")
    login_as(client, ks["judge1Email"], "password123")
    batch = client.post(
        "/api/events/judge-signups/batch",
        json={"items": [{"eventId": sess_id, "timeSlotId": slot_id}], "phone": "555-333-4444"},
    )
    assert batch.status_code == 201
    assert any(m[0] == ks["judge1Email"] and "Welcome Judge" in m[1] for m in sent_rules)

    login_as(client, ks["adminEmail"], "password123")
    deliveries = client.get("/api/admin/email-rules/deliveries").json()["deliveries"]
    assert any(d["triggerType"] == "ON_SIGNUP" for d in deliveries)


def test_cleanup_on_conference_and_state_delete(client: TestClient):
    login_as(client, "admin@tsa.local", "password")
    ks = _create_state_and_users(client, "Kansas", "KS")
    now = datetime.now(timezone.utc)
    ev_id, _, _ = _create_conference_with_event(client, ks["stateId"], now + timedelta(days=5), now + timedelta(days=5, hours=2), "Temp Conference")

    ev_rule = client.post(
        "/api/admin/email-rules",
        json={"name": "Conference Rule", "scope": "CONFERENCE", "conferenceId": ev_id, "recipientRoles": ["JUDGE"], "triggerType": "ON_SIGNUP", "subject": "S", "body": "B"},
    ).json()
    st_rule = client.post(
        "/api/admin/email-rules",
        json={"name": "State Rule", "scope": "STATE", "stateId": ks["stateId"], "recipientRoles": ["ADMIN"], "triggerType": "ON_SIGNUP", "subject": "S", "body": "B"},
    ).json()

    assert client.delete(f"/api/conferences/{ev_id}").status_code == 204
    rules_after_ev = client.get("/api/admin/email-rules").json()["rules"]
    assert all(r["id"] != ev_rule["id"] for r in rules_after_ev)
    assert any(r["id"] == st_rule["id"] for r in rules_after_ev)

    assert client.delete(f"/api/states/{ks['stateId']}").status_code == 204
    rules_after_st = client.get("/api/admin/email-rules").json()["rules"]
    assert all(r["id"] != st_rule["id"] for r in rules_after_st)


def test_unified_judge_signup_rule_sync_pause_and_delivery_log(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    sent: list[tuple[str, str, str]] = []
    monkeypatch.setattr(
        "tsa.services.email_scheduler.send_mail",
        lambda to, subject, text, store=None, smtp_override=None: sent.append((to, subject, text)) or True,
    )

    login_as(client, "admin@tsa.local", "password")
    ks = _create_state_and_users(client, "Kansas", "KS")
    start_dt = datetime.now(timezone.utc) + timedelta(days=6)
    ev_id, sess_id, slot_id = _create_conference_with_event(client, ks["stateId"], start_dt, start_dt + timedelta(hours=3), "KS Unified Conf")

    # Built-in Global Judge Signup Confirmation appears automatically and cannot be deleted
    super_rules = client.get("/api/admin/email-rules").json()["rules"]
    builtin_global = next(r for r in super_rules if r.get("systemKey") == "judge_signup_global")
    assert builtin_global["triggerType"] == "ON_SIGNUP"
    assert builtin_global["recipientRoles"] == ["JUDGE"]
    assert client.delete(f"/api/admin/email-rules/{builtin_global['id']}").status_code == 400

    # State Admin sees it as inherited/read-only until customized
    client.post("/api/auth/logout")
    login_as(client, ks["adminEmail"], "password123")
    ks_rules = client.get("/api/admin/email-rules").json()["rules"]
    inherited = next(r for r in ks_rules if r.get("systemKey") == "judge_signup_global")
    assert inherited["inherited"] is True
    assert inherited["readOnly"] is True

    # State Admin can test the inherited rule, then customize it for Kansas
    assert client.post(f"/api/admin/email-rules/{inherited['id']}/test", json={"toEmail": ks["adminEmail"]}).status_code == 200
    cust = client.post("/api/admin/email-rules/judge-signup/customize", json={})
    assert cust.status_code == 200
    ks_rule_id = cust.json()["id"]
    assert cust.json()["systemKey"] == f"judge_signup_state_{ks['stateId']}"

    upd = client.patch(
        f"/api/admin/email-rules/{ks_rule_id}",
        json={"subject": "Unified KS Welcome: {conference_name}", "body": "Unified Body {judge_name} for {conference_name}"},
    )
    assert upd.status_code == 200

    # Judge signs up -> sends ONLY ONE combined email using the customized rule and logs it in deliveries
    sent.clear()
    client.post("/api/auth/logout")
    login_as(client, ks["judge1Email"], "password123")
    assert client.post(f"/api/events/{sess_id}/signups", json={"role": "JUDGE", "timeSlotId": slot_id, "phone": "555-777-8888"}).status_code == 201
    assert len(sent) == 1
    assert sent[0][1] == "Unified KS Welcome: KS Unified Conf"
    assert "Unified Body KS Judge One" in sent[0][2]

    login_as(client, ks["adminEmail"], "password123")
    deliveries = client.get("/api/admin/email-rules/deliveries", params={"ruleId": ks_rule_id}).json()["deliveries"]
    assert len(deliveries) == 1
    assert deliveries[0]["recipientEmail"] == ks["judge1Email"]

    # Pausing the override suppresses built-in confirmation email on signup
    assert client.patch(f"/api/admin/email-rules/{ks_rule_id}", json={"enabled": False}).status_code == 200
    sent.clear()
    client.post("/api/auth/logout")
    login_as(client, ks["judge2Email"], "password123")
    res_j2 = client.post(f"/api/events/{sess_id}/signups", json={"role": "JUDGE", "timeSlotId": slot_id, "phone": "555-777-9999"})
    assert res_j2.status_code == 201
    assert len(sent) == 0

    # Deleting the state override resets back to Global Default
    login_as(client, ks["adminEmail"], "password123")
    assert client.delete(f"/api/admin/email-rules/{ks_rule_id}").status_code == 204
    ks_rules_after = client.get("/api/admin/email-rules").json()["rules"]
    assert any(r.get("systemKey") == "judge_signup_global" and r.get("inherited") is True for r in ks_rules_after)
