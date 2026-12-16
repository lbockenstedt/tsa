from __future__ import annotations

import base64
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


def _setup_two_states(client: TestClient) -> dict[str, Any]:
    start_iso, end_iso, closes_iso = _future_window()
    login_as(client, "admin@tsa.local", "password")

    ks_id = client.post("/api/states", json={"name": "Kansas", "code": "KS"}).json()["id"]
    mo_id = client.post("/api/states", json={"name": "Missouri", "code": "MO"}).json()["id"]

    # State Admins
    r = client.post(
        "/api/admin/users",
        json={
            "email": "ksadmin@ks.local",
            "password": "password123",
            "name": "KS State Admin",
            "role": "ADMIN",
            "stateId": ks_id,
        },
    )
    assert r.status_code == 201

    r = client.post(
        "/api/admin/users",
        json={
            "email": "moadmin@mo.local",
            "password": "password123",
            "name": "MO State Admin",
            "role": "ADMIN",
            "stateId": mo_id,
        },
    )
    assert r.status_code == 201

    # Events (Conferences)
    ev_ks_1 = client.post(
        "/api/events",
        json={
            "stateId": ks_id,
            "name": "Kansas State Conference",
            "level": "STATE",
            "location": "Wichita",
            "startsAt": start_iso,
            "endsAt": end_iso,
        },
    ).json()
    ev_ks_2 = client.post(
        "/api/events",
        json={
            "stateId": ks_id,
            "name": "Kansas Regional Showcase",
            "level": "REGIONAL",
            "location": "Topeka",
            "startsAt": start_iso,
            "endsAt": end_iso,
        },
    ).json()
    ev_mo = client.post(
        "/api/events",
        json={
            "stateId": mo_id,
            "name": "Missouri State Conference",
            "level": "STATE",
            "location": "Columbia",
            "startsAt": start_iso,
            "endsAt": end_iso,
        },
    ).json()

    # Sessions (Individual Events)
    sess_ks_1 = client.post(
        "/api/sessions",
        json={
            "eventId": ev_ks_1["id"],
            "name": "Software Development",
            "location": "Room 101",
            "startsAt": start_iso,
            "endsAt": end_iso,
            "signupClosesAt": closes_iso,
            "sessionType": "COMPETITION",
            "participationMode": "TEAM",
            "timeSlots": [
                {"startsAt": start_iso, "endsAt": end_iso, "capacity": 5, "room": "Room 101", "judgeCapacity": 3}
            ],
        },
    ).json()
    sess_ks_2 = client.post(
        "/api/sessions",
        json={
            "eventId": ev_ks_1["id"],
            "name": "Cybersecurity",
            "location": "Room 102",
            "startsAt": start_iso,
            "endsAt": end_iso,
            "signupClosesAt": closes_iso,
            "sessionType": "COMPETITION",
            "participationMode": "INDIVIDUAL",
            "timeSlots": [
                {"startsAt": start_iso, "endsAt": end_iso, "capacity": 5, "room": "Room 102", "judgeCapacity": 3}
            ],
        },
    ).json()
    sess_ks_other_conf = client.post(
        "/api/sessions",
        json={
            "eventId": ev_ks_2["id"],
            "name": "CAD Engineering",
            "location": "Lab A",
            "startsAt": start_iso,
            "endsAt": end_iso,
            "signupClosesAt": closes_iso,
            "sessionType": "COMPETITION",
            "participationMode": "INDIVIDUAL",
            "timeSlots": [
                {"startsAt": start_iso, "endsAt": end_iso, "capacity": 5, "room": "Lab A", "judgeCapacity": 2}
            ],
        },
    ).json()
    sess_mo = client.post(
        "/api/sessions",
        json={
            "eventId": ev_mo["id"],
            "name": "Biotechnology Design",
            "location": "Hall C",
            "startsAt": start_iso,
            "endsAt": end_iso,
            "signupClosesAt": closes_iso,
            "sessionType": "COMPETITION",
            "participationMode": "TEAM",
            "timeSlots": [
                {"startsAt": start_iso, "endsAt": end_iso, "capacity": 5, "room": "Hall C", "judgeCapacity": 2}
            ],
        },
    ).json()

    # Users in KS
    for email, name, role in [
        ("judge1@ks.local", "Judge One", "JUDGE"),
        ("judge2@ks.local", "Judge Two", "JUDGE"),
        ("comp1@ks.local", "Competitor One", "COMPETITOR"),
    ]:
        r = client.post(
            "/api/admin/users",
            json={
                "email": email,
                "password": "password123",
                "name": name,
                "role": role,
                "stateId": ks_id,
            },
        )
        assert r.status_code == 201

    return {
        "ks_id": ks_id,
        "mo_id": mo_id,
        "ev_ks_1": ev_ks_1,
        "ev_ks_2": ev_ks_2,
        "ev_mo": ev_mo,
        "sess_ks_1": sess_ks_1,
        "sess_ks_2": sess_ks_2,
        "sess_ks_other_conf": sess_ks_other_conf,
        "sess_mo": sess_mo,
    }


def test_configurable_judge_signup_emails_and_batch(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    sent_emails: list[dict[str, str]] = []

    def fake_send_mail(to: str, subject: str, text: str) -> bool:
        sent_emails.append({"to": to, "subject": subject, "text": text})
        return True

    monkeypatch.setattr("tsa.services.notifications.send_mail", fake_send_mail)
    monkeypatch.setattr("tsa.routes.admin.send_mail", fake_send_mail)

    env = _setup_two_states(client)

    # 1. Default template used immediately on single judge signup
    login_as(client, "judge1@ks.local", "password123")
    r = client.post(
        f"/api/sessions/{env['sess_ks_1']['id']}/signups",
        json={"role": "JUDGE", "timeSlotId": env["sess_ks_1"]["timeSlots"][0]["id"], "phone": "555-444-1234"},
    )
    assert r.status_code == 201, r.text
    assert len(sent_emails) == 1
    assert sent_emails[0]["to"] == "judge1@ks.local"
    assert "Software Development" in sent_emails[0]["text"]
    assert "Kansas State Conference" in sent_emails[0]["subject"]

    # 2. Non-admin cannot view or edit email templates
    assert client.get("/api/admin/email-templates/judge-signup").status_code == 403
    assert client.put(
        "/api/admin/email-templates/judge-signup",
        json={"scope": "global", "subject": "Hi", "body": "Test"},
    ).status_code == 403

    # 3. State Admin cannot edit global or another state's template, but CAN set own state override
    login_as(client, "ksadmin@ks.local", "password123")
    assert client.put(
        "/api/admin/email-templates/judge-signup",
        json={"scope": "global", "subject": "Hack", "body": "Hack"},
    ).status_code == 403
    assert client.put(
        "/api/admin/email-templates/judge-signup",
        json={"scope": "state", "stateId": env["mo_id"], "subject": "Cross", "body": "Cross"},
    ).status_code == 403

    # Super admin customizes global template (including stray braces and unknown placeholder to verify safety)
    login_as(client, "admin@tsa.local", "password")
    r = client.put(
        "/api/admin/email-templates/judge-signup",
        json={
            "scope": "global",
            "subject": "Global Judge Welcome: {event_name}",
            "body": "GLOBAL {judge_name} ({slot_count} slots) {unknown_token} {braces}:\n{slots_summary}",
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["global"]["isCustomized"] is True

    # Preview and test-send endpoints work for admin
    prev = client.post(
        "/api/admin/email-templates/judge-signup/preview",
        json={"subject": "Preview {event_name}", "body": "Hello {judge_name}\n{slots_summary}"},
    )
    assert prev.status_code == 200
    assert "State Conference" in prev.json()["subject"]
    assert "Software Development" in prev.json()["body"]

    sent_before_test = len(sent_emails)
    tst = client.post(
        "/api/admin/email-templates/judge-signup/test",
        json={"toEmail": "preview@tsa.local", "subject": "Test {judge_email}", "body": "Body {portal_url}"},
    )
    assert tst.status_code == 200
    assert len(sent_emails) == sent_before_test + 1
    assert sent_emails[-1]["to"] == "preview@tsa.local"
    assert "preview@tsa.local" in sent_emails[-1]["subject"]

    # KS State Admin sets a custom Kansas override
    login_as(client, "ksadmin@ks.local", "password123")
    r = client.put(
        "/api/admin/email-templates/judge-signup",
        json={
            "scope": "state",
            "subject": "KS Custom: {event_name}",
            "body": "Welcome to Kansas {judge_name}! Slots ({slot_count}):\n{slots_summary}",
        },
    )
    assert r.status_code == 200
    assert r.json()["effective"]["source"] == "state"

    # 4. Batch signup for judge2 in KS sends ONE combined email using the KS override
    sent_emails.clear()
    login_as(client, "judge2@ks.local", "password123")
    r = client.post(
        "/api/sessions/judge-signups/batch",
        json={
            "phone": "555-222-3333",
            "items": [
                {"sessionId": env["sess_ks_1"]["id"], "timeSlotId": env["sess_ks_1"]["timeSlots"][0]["id"]},
                {"sessionId": env["sess_ks_2"]["id"], "timeSlotId": env["sess_ks_2"]["timeSlots"][0]["id"]},
            ],
        },
    )
    assert r.status_code == 201, r.text
    payload = r.json()
    assert len(payload["signups"]) == 2
    assert payload["failed"] == []
    assert payload["emailSent"] is True
    assert len(sent_emails) == 1
    assert sent_emails[0]["subject"] == "KS Custom: Kansas State Conference"
    assert "Welcome to Kansas Judge Two! Slots (2):" in sent_emails[0]["text"]
    assert "Software Development" in sent_emails[0]["text"]
    assert "Cybersecurity" in sent_emails[0]["text"]

    # Duplicate batch fails completely and sends 0 emails
    sent_emails.clear()
    r = client.post(
        "/api/sessions/judge-signups/batch",
        json={
            "phone": "555-222-3333",
            "items": [
                {"sessionId": env["sess_ks_1"]["id"], "timeSlotId": env["sess_ks_1"]["timeSlots"][0]["id"]},
            ],
        },
    )
    assert r.status_code == 409
    assert len(sent_emails) == 0

    # 5. Reset KS override -> falls back to global template; MO already uses global template
    login_as(client, "ksadmin@ks.local", "password123")
    r = client.delete(f"/api/admin/email-templates/judge-signup/state/{env['ks_id']}")
    assert r.status_code == 204

    sent_emails.clear()
    login_as(client, "judge1@ks.local", "password123")
    r = client.post(
        f"/api/sessions/{env['sess_ks_other_conf']['id']}/signups",
        json={"role": "JUDGE", "timeSlotId": env["sess_ks_other_conf"]["timeSlots"][0]["id"]},
    )
    assert r.status_code == 201
    assert len(sent_emails) == 1
    assert sent_emails[0]["subject"] == "Global Judge Welcome: Kansas Regional Showcase"
    assert "GLOBAL Judge One" in sent_emails[0]["text"]


def test_event_document_repository_encryption_and_access_control(client: TestClient) -> None:
    env = _setup_two_states(client)
    app_data_dir = Path(client.app.state.store.data_dir)

    # 1. Unauthenticated requests to document endpoints are blocked, and public endpoints leak no docs
    client.post("/api/auth/logout")
    assert client.get("/api/documents/my").status_code == 401
    assert client.get(f"/api/documents/events/{env['ev_ks_1']['id']}").status_code == 401
    assert client.get(f"/api/documents/sessions/{env['sess_ks_1']['id']}").status_code == 401
    pub_ev = client.get("/api/events/public").json()
    assert all("documents" not in e for e in pub_ev)

    # 2. KS State Admin uploads conference-level file + link and session-level files, cannot access MO
    login_as(client, "ksadmin@ks.local", "password123")
    secret_pdf_bytes = b"%PDF-1.4\nCONFIDENTIAL_RUBRIC_CONTENT_XYZ\n%%EOF"
    r_conf_file = client.post(
        f"/api/documents/events/{env['ev_ks_1']['id']}",
        json={
            "kind": "FILE",
            "title": "General Judge Handbook",
            "description": "Orientation guide",
            "fileName": "handbook.pdf",
            "contentType": "application/pdf",
            "contentBase64": base64.b64encode(secret_pdf_bytes).decode("ascii"),
        },
    )
    assert r_conf_file.status_code == 201, r_conf_file.text
    conf_doc_id = r_conf_file.json()["id"]

    # Verify blob on disk is Fernet-encrypted with 0600 permissions and no plaintext leakage
    blob_path = app_data_dir / "documents" / "blobs" / f"doc_{conf_doc_id}.enc"
    assert blob_path.exists()
    raw_disk = blob_path.read_bytes()
    assert raw_disk.startswith(b"TSA_ENC_V1:")
    assert b"CONFIDENTIAL_RUBRIC_CONTENT_XYZ" not in raw_disk
    assert (blob_path.stat().st_mode & 0o777) == 0o600

    r_conf_link = client.post(
        f"/api/documents/events/{env['ev_ks_1']['id']}",
        json={
            "kind": "LINK",
            "title": "Conference Schedule Portal",
            "url": "https://example.org/ks-schedule",
        },
    )
    assert r_conf_link.status_code == 201, r_conf_link.text

    r_s1_file = client.post(
        f"/api/documents/sessions/{env['sess_ks_1']['id']}",
        json={
            "kind": "FILE",
            "title": "Software Dev Rubric",
            "fileName": "software_rubric.txt",
            "contentType": "text/plain",
            "contentBase64": base64.b64encode(b"Software Rubric Criteria v1").decode("ascii"),
        },
    )
    assert r_s1_file.status_code == 201
    s1_doc_id = r_s1_file.json()["id"]

    r_s2_file = client.post(
        f"/api/documents/sessions/{env['sess_ks_2']['id']}",
        json={
            "kind": "FILE",
            "title": "Cybersecurity Answer Key",
            "fileName": "cyber_key.txt",
            "contentType": "text/plain",
            "contentBase64": base64.b64encode(b"Cyber Answer Key Secret").decode("ascii"),
        },
    )
    assert r_s2_file.status_code == 201
    s2_doc_id = r_s2_file.json()["id"]

    # Validation rejections: unsafe extensions, javascript URL, cross-state admin
    assert client.post(
        f"/api/documents/events/{env['ev_ks_1']['id']}",
        json={
            "kind": "FILE",
            "title": "Bad HTML",
            "fileName": "xss.html",
            "contentBase64": base64.b64encode(b"<script>alert(1)</script>").decode("ascii"),
        },
    ).status_code == 400
    assert client.post(
        f"/api/documents/events/{env['ev_ks_1']['id']}",
        json={"kind": "LINK", "title": "Bad JS Link", "url": "javascript:alert(1)"},
    ).status_code == 400
    assert client.post(
        f"/api/documents/events/{env['ev_mo']['id']}",
        json={"kind": "LINK", "title": "Cross State", "url": "https://example.org"},
    ).status_code == 403
    assert client.get(f"/api/documents/events/{env['ev_mo']['id']}").status_code == 403

    # 3. Competitor is denied access to judge document repositories
    login_as(client, "comp1@ks.local", "password123")
    assert client.get("/api/documents/my").json() == {"conferences": []}
    assert client.get(f"/api/documents/events/{env['ev_ks_1']['id']}").status_code == 403
    assert client.get(f"/api/documents/sessions/{env['sess_ks_1']['id']}").status_code == 403
    assert client.get(f"/api/documents/{conf_doc_id}/download").status_code == 403

    # 4. Judge before signing up for any event cannot see documents
    login_as(client, "judge1@ks.local", "password123")
    assert client.get("/api/documents/my").json() == {"conferences": []}
    assert client.get(f"/api/documents/events/{env['ev_ks_1']['id']}").status_code == 403
    assert client.get(f"/api/documents/sessions/{env['sess_ks_1']['id']}").status_code == 403
    assert client.get(f"/api/documents/{conf_doc_id}/download").status_code == 403

    # 5. Judge signs up for Software Development (sess_ks_1 in ev_ks_1)
    signup_res = client.post(
        f"/api/sessions/{env['sess_ks_1']['id']}/signups",
        json={"role": "JUDGE", "timeSlotId": env["sess_ks_1"]["timeSlots"][0]["id"], "phone": "555-444-1234"},
    )
    assert signup_res.status_code == 201
    signup_id = signup_res.json()["id"]

    # Now Judge1 sees ONLY ev_ks_1 conference docs and sess_ks_1 docs, NOT sess_ks_2 or ev_ks_2
    my_docs = client.get("/api/documents/my").json()
    assert len(my_docs["conferences"]) == 1
    conf_entry = my_docs["conferences"][0]
    assert conf_entry["eventId"] == env["ev_ks_1"]["id"]
    assert {d["title"] for d in conf_entry["documents"]} == {"General Judge Handbook", "Conference Schedule Portal"}
    assert len(conf_entry["sessions"]) == 1
    assert conf_entry["sessions"][0]["sessionId"] == env["sess_ks_1"]["id"]
    assert [d["title"] for d in conf_entry["sessions"][0]["documents"]] == ["Software Dev Rubric"]

    # Direct access checks: allowed for ev_ks_1 & sess_ks_1; forbidden for sess_ks_2 & ev_ks_2
    assert client.get(f"/api/documents/events/{env['ev_ks_1']['id']}").status_code == 200
    assert client.get(f"/api/documents/sessions/{env['sess_ks_1']['id']}?includeEventDocs=true").status_code == 200
    assert client.get(f"/api/documents/sessions/{env['sess_ks_2']['id']}").status_code == 403
    assert client.get(f"/api/documents/events/{env['ev_ks_2']['id']}").status_code == 403
    assert client.get(f"/api/documents/{s2_doc_id}/download").status_code == 403

    # Download decrypted file and verify security headers
    dl = client.get(f"/api/documents/{conf_doc_id}/download")
    assert dl.status_code == 200
    assert dl.content == secret_pdf_bytes
    assert "attachment" in dl.headers.get("content-disposition", "")
    assert dl.headers.get("x-content-type-options") == "nosniff"
    assert "no-store" in dl.headers.get("cache-control", "")

    dl_s1 = client.get(f"/api/documents/{s1_doc_id}/download")
    assert dl_s1.status_code == 200
    assert dl_s1.content == b"Software Rubric Criteria v1"

    # Non-admin cannot upload or delete
    assert client.post(
        f"/api/documents/events/{env['ev_ks_1']['id']}",
        json={"kind": "LINK", "title": "Judge link", "url": "https://example.org"},
    ).status_code == 403
    assert client.delete(f"/api/documents/{conf_doc_id}").status_code == 403

    # 6. Cancelling signup immediately revokes repository access
    del_su = client.delete(f"/api/sessions/{env['sess_ks_1']['id']}/signups/{signup_id}")
    assert del_su.status_code == 204
    assert client.get("/api/documents/my").json() == {"conferences": []}
    assert client.get(f"/api/documents/events/{env['ev_ks_1']['id']}").status_code == 403
    assert client.get(f"/api/documents/sessions/{env['sess_ks_1']['id']}").status_code == 403
    assert client.get(f"/api/documents/{conf_doc_id}/download").status_code == 403
    assert client.get(f"/api/documents/{s1_doc_id}/download").status_code == 403

    # 7. Admin deleting a document and cascade-deleting a conference removes encrypted blobs from disk
    login_as(client, "ksadmin@ks.local", "password123")
    s1_blob = app_data_dir / "documents" / "blobs" / f"doc_{s1_doc_id}.enc"
    s2_blob = app_data_dir / "documents" / "blobs" / f"doc_{s2_doc_id}.enc"
    assert s1_blob.exists() and s2_blob.exists()

    assert client.delete(f"/api/documents/{s1_doc_id}").status_code == 204
    assert not s1_blob.exists()

    assert client.delete(f"/api/events/{env['ev_ks_1']['id']}").status_code == 204
    assert not blob_path.exists()
    assert not s2_blob.exists()


def test_admin_role_updates_and_rbac(client: TestClient) -> None:
    env = _setup_two_states(client)
    login_as(client, "admin@tsa.local", "password")

    # Create a second global admin and an unassigned competitor
    r_global2 = client.post(
        "/api/admin/users",
        json={
            "email": "admin2@tsa.local",
            "password": "password123",
            "name": "Second Global Admin",
            "role": "ADMIN",
            "stateId": None,
        },
    )
    assert r_global2.status_code == 201
    global2_id = r_global2.json()["id"]

    users = client.get("/api/admin/users").json()
    comp_user = next(u for u in users if u["email"] == "comp1@ks.local")
    ks_admin = next(u for u in users if u["email"] == "ksadmin@ks.local")
    mo_admin = next(u for u in users if u["email"] == "moadmin@mo.local")
    super_admin = next(u for u in users if u["email"] == "admin@tsa.local")

    # Super Admin cannot modify own role
    assert client.patch(f"/api/admin/users/{super_admin['id']}/role", json={"role": "JUDGE"}).status_code == 400

    # Super Admin can change COMPETITOR -> JUDGE, State ADMIN -> JUDGE, and another Global ADMIN -> JUDGE
    r1 = client.patch(f"/api/admin/users/{comp_user['id']}/role", json={"role": "JUDGE"})
    assert r1.status_code == 200
    assert r1.json()["role"] == "JUDGE"

    r2 = client.patch(f"/api/admin/users/{mo_admin['id']}/role", json={"role": "JUDGE"})
    assert r2.status_code == 200
    assert r2.json()["role"] == "JUDGE"

    r3 = client.patch(f"/api/admin/users/{global2_id}/role", json={"role": "JUDGE"})
    assert r3.status_code == 200
    assert r3.json()["role"] == "JUDGE"

    # Verify list_users has no duplicate user entries and all updated roles persist
    all_users = client.get("/api/admin/users").json()
    global2_matches = [u for u in all_users if u["id"] == global2_id]
    assert len(global2_matches) == 1
    assert global2_matches[0]["role"] == "JUDGE"
    assert next(u for u in all_users if u["id"] == mo_admin["id"])["role"] == "JUDGE"
    assert next(u for u in all_users if u["id"] == comp_user["id"])["role"] == "JUDGE"

    # State Admin can update in-state non-admin roles, but cannot promote to ADMIN or modify ADMIN/cross-state
    login_as(client, "ksadmin@ks.local", "password123")
    r_ks = client.patch(f"/api/admin/users/{comp_user['id']}/role", json={"role": "COMPETITOR"})
    assert r_ks.status_code == 200
    assert r_ks.json()["role"] == "COMPETITOR"

    assert client.patch(f"/api/admin/users/{comp_user['id']}/role", json={"role": "ADMIN"}).status_code == 403
    assert client.patch(f"/api/admin/users/{super_admin['id']}/role", json={"role": "JUDGE"}).status_code == 403
    assert client.patch(f"/api/admin/users/{mo_admin['id']}/role", json={"role": "COMPETITOR"}).status_code == 403
    assert client.patch(f"/api/admin/users/{ks_admin['id']}/role", json={"role": "JUDGE"}).status_code == 400

    # Verify WebUI admin.js renders selected attribute for each role option
    admin_js = (Path(__file__).resolve().parents[1] / "webui/js/pages/admin.js").read_text(encoding="utf-8")
    for role_name in ("ADMIN", "JUDGE", "COMPETITOR", "CHECKIN"):
        assert f"u.role === '{role_name}' ? 'selected'" in admin_js
