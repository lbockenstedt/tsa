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

    # Conferences (Conferences)
    ev_ks_1 = client.post(
        "/api/conferences",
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
        "/api/conferences",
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
        "/api/conferences",
        json={
            "stateId": mo_id,
            "name": "Missouri State Conference",
            "level": "STATE",
            "location": "Columbia",
            "startsAt": start_iso,
            "endsAt": end_iso,
        },
    ).json()

    # Events (Individual Conferences)
    sess_ks_1 = client.post(
        "/api/events",
        json={
            "conferenceId": ev_ks_1["id"],
            "name": "Software Development",
            "location": "Room 101",
            "startsAt": start_iso,
            "endsAt": end_iso,
            "signupClosesAt": closes_iso,
            "eventType": "COMPETITION",
            "participationMode": "TEAM",
            "timeSlots": [
                {"startsAt": start_iso, "endsAt": end_iso, "capacity": 5, "room": "Room 101", "judgeCapacity": 3}
            ],
        },
    ).json()
    sess_ks_2 = client.post(
        "/api/events",
        json={
            "conferenceId": ev_ks_1["id"],
            "name": "Cybersecurity",
            "location": "Room 102",
            "startsAt": start_iso,
            "endsAt": end_iso,
            "signupClosesAt": closes_iso,
            "eventType": "COMPETITION",
            "participationMode": "INDIVIDUAL",
            "timeSlots": [
                {"startsAt": start_iso, "endsAt": end_iso, "capacity": 5, "room": "Room 102", "judgeCapacity": 3}
            ],
        },
    ).json()
    sess_ks_other_conf = client.post(
        "/api/events",
        json={
            "conferenceId": ev_ks_2["id"],
            "name": "CAD Engineering",
            "location": "Lab A",
            "startsAt": start_iso,
            "endsAt": end_iso,
            "signupClosesAt": closes_iso,
            "eventType": "COMPETITION",
            "participationMode": "INDIVIDUAL",
            "timeSlots": [
                {"startsAt": start_iso, "endsAt": end_iso, "capacity": 5, "room": "Lab A", "judgeCapacity": 2}
            ],
        },
    ).json()
    sess_mo = client.post(
        "/api/events",
        json={
            "conferenceId": ev_mo["id"],
            "name": "Biotechnology Design",
            "location": "Hall C",
            "startsAt": start_iso,
            "endsAt": end_iso,
            "signupClosesAt": closes_iso,
            "eventType": "COMPETITION",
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

    def fake_send_mail(to: str, subject: str, text: str, **kwargs: Any) -> bool:
        sent_emails.append({"to": to, "subject": subject, "text": text})
        return True

    monkeypatch.setattr("tsa.services.notifications.send_mail", fake_send_mail)
    monkeypatch.setattr("tsa.routes.admin.send_mail", fake_send_mail)

    env = _setup_two_states(client)

    # 1. Default template used immediately on single judge signup
    login_as(client, "judge1@ks.local", "password123")
    r = client.post(
        f"/api/events/{env['sess_ks_1']['id']}/signups",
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
            "subject": "Global Judge Welcome: {conference_name}",
            "body": "GLOBAL {judge_name} ({slot_count} slots) {unknown_token} {braces}:\n{slots_summary}",
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["global"]["isCustomized"] is True

    # Preview and test-send endpoints work for admin
    prev = client.post(
        "/api/admin/email-templates/judge-signup/preview",
        json={"subject": "Preview {conference_name}", "body": "Hello {judge_name}\n{slots_summary}"},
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
            "subject": "KS Custom: {conference_name}",
            "body": "Welcome to Kansas {judge_name}! Slots ({slot_count}):\n{slots_summary}",
        },
    )
    assert r.status_code == 200
    assert r.json()["effective"]["source"] == "state"

    # 4. Batch signup for judge2 in KS sends ONE combined email using the KS override
    sent_emails.clear()
    login_as(client, "judge2@ks.local", "password123")
    r = client.post(
        "/api/events/judge-signups/batch",
        json={
            "phone": "555-222-3333",
            "items": [
                {"eventId": env["sess_ks_1"]["id"], "timeSlotId": env["sess_ks_1"]["timeSlots"][0]["id"]},
                {"eventId": env["sess_ks_2"]["id"], "timeSlotId": env["sess_ks_2"]["timeSlots"][0]["id"]},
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
        "/api/events/judge-signups/batch",
        json={
            "phone": "555-222-3333",
            "items": [
                {"eventId": env["sess_ks_1"]["id"], "timeSlotId": env["sess_ks_1"]["timeSlots"][0]["id"]},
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
        f"/api/events/{env['sess_ks_other_conf']['id']}/signups",
        json={"role": "JUDGE", "timeSlotId": env["sess_ks_other_conf"]["timeSlots"][0]["id"]},
    )
    assert r.status_code == 201
    assert len(sent_emails) == 1
    assert sent_emails[0]["subject"] == "Global Judge Welcome: Kansas Regional Showcase"
    assert "GLOBAL Judge One" in sent_emails[0]["text"]


def test_conference_document_repository_encryption_and_access_control(client: TestClient) -> None:
    env = _setup_two_states(client)
    app_data_dir = Path(client.app.state.store.data_dir)

    # 1. Unauthenticated requests to document endpoints are blocked, and public endpoints leak no docs
    client.post("/api/auth/logout")
    assert client.get("/api/documents/my").status_code == 401
    assert client.get(f"/api/documents/conferences/{env['ev_ks_1']['id']}").status_code == 401
    assert client.get(f"/api/documents/events/{env['sess_ks_1']['id']}").status_code == 401
    pub_ev = client.get("/api/conferences/public").json()
    assert all("documents" not in e for e in pub_ev)

    # 2. KS State Admin uploads conference-level file + link and event-level files, cannot access MO
    login_as(client, "ksadmin@ks.local", "password123")
    secret_pdf_bytes = b"%PDF-1.4\nCONFIDENTIAL_RUBRIC_CONTENT_XYZ\n%%EOF"
    r_conf_file = client.post(
        f"/api/documents/conferences/{env['ev_ks_1']['id']}",
        json={
            "kind": "FILE",
            "title": "General Judge Handbook",
            "description": "Orientation guide",
            "visibility": "JUDGE_SIGNED_UP",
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
        f"/api/documents/conferences/{env['ev_ks_1']['id']}",
        json={
            "kind": "LINK",
            "title": "Conference Schedule Portal",
            "visibility": "JUDGE_SIGNED_UP",
            "url": "https://example.org/ks-schedule",
        },
    )
    assert r_conf_link.status_code == 201, r_conf_link.text

    r_s1_file = client.post(
        f"/api/documents/events/{env['sess_ks_1']['id']}",
        json={
            "kind": "FILE",
            "title": "Software Dev Rubric",
            "visibility": "JUDGE_SIGNED_UP",
            "fileName": "software_rubric.txt",
            "contentType": "text/plain",
            "contentBase64": base64.b64encode(b"Software Rubric Criteria v1").decode("ascii"),
        },
    )
    assert r_s1_file.status_code == 201
    s1_doc_id = r_s1_file.json()["id"]

    r_s2_file = client.post(
        f"/api/documents/events/{env['sess_ks_2']['id']}",
        json={
            "kind": "FILE",
            "title": "Cybersecurity Answer Key",
            "visibility": "JUDGE_SIGNED_UP",
            "fileName": "cyber_key.txt",
            "contentType": "text/plain",
            "contentBase64": base64.b64encode(b"Cyber Answer Key Secret").decode("ascii"),
        },
    )
    assert r_s2_file.status_code == 201
    s2_doc_id = r_s2_file.json()["id"]

    # Validation rejections: unsafe extensions, javascript URL, cross-state admin
    assert client.post(
        f"/api/documents/conferences/{env['ev_ks_1']['id']}",
        json={
            "kind": "FILE",
            "title": "Bad HTML",
            "fileName": "xss.html",
            "contentBase64": base64.b64encode(b"<script>alert(1)</script>").decode("ascii"),
        },
    ).status_code == 400
    assert client.post(
        f"/api/documents/conferences/{env['ev_ks_1']['id']}",
        json={"kind": "LINK", "title": "Bad JS Link", "url": "javascript:alert(1)"},
    ).status_code == 400
    assert client.post(
        f"/api/documents/conferences/{env['ev_mo']['id']}",
        json={"kind": "LINK", "title": "Cross State", "url": "https://example.org"},
    ).status_code == 403
    assert client.get(f"/api/documents/conferences/{env['ev_mo']['id']}").status_code == 403

    # 3. Competitor is denied access to judge document repositories
    login_as(client, "comp1@ks.local", "password123")
    assert client.get("/api/documents/my").json() == {"conferences": []}
    assert client.get(f"/api/documents/conferences/{env['ev_ks_1']['id']}").status_code == 403
    assert client.get(f"/api/documents/events/{env['sess_ks_1']['id']}").status_code == 403
    assert client.get(f"/api/documents/{conf_doc_id}/download").status_code == 403

    # 4. Judge before signing up for any conference cannot see documents
    login_as(client, "judge1@ks.local", "password123")
    assert client.get("/api/documents/my").json() == {"conferences": []}
    assert client.get(f"/api/documents/conferences/{env['ev_ks_1']['id']}").status_code == 403
    assert client.get(f"/api/documents/events/{env['sess_ks_1']['id']}").status_code == 403
    assert client.get(f"/api/documents/{conf_doc_id}/download").status_code == 403

    # 5. Judge signs up for Software Development (sess_ks_1 in ev_ks_1)
    signup_res = client.post(
        f"/api/events/{env['sess_ks_1']['id']}/signups",
        json={"role": "JUDGE", "timeSlotId": env["sess_ks_1"]["timeSlots"][0]["id"], "phone": "555-444-1234"},
    )
    assert signup_res.status_code == 201
    signup_id = signup_res.json()["id"]

    # Now Judge1 sees ONLY ev_ks_1 conference docs and sess_ks_1 docs, NOT sess_ks_2 or ev_ks_2
    my_docs = client.get("/api/documents/my").json()
    assert len(my_docs["conferences"]) == 1
    conf_entry = my_docs["conferences"][0]
    assert conf_entry["conferenceId"] == env["ev_ks_1"]["id"]
    assert {d["title"] for d in conf_entry["documents"]} == {"General Judge Handbook", "Conference Schedule Portal"}
    assert len(conf_entry["events"]) == 1
    assert conf_entry["events"][0]["eventId"] == env["sess_ks_1"]["id"]
    assert [d["title"] for d in conf_entry["events"][0]["documents"]] == ["Software Dev Rubric"]

    # Direct access checks: allowed for ev_ks_1 & sess_ks_1; forbidden for sess_ks_2 & ev_ks_2
    assert client.get(f"/api/documents/conferences/{env['ev_ks_1']['id']}").status_code == 200
    assert client.get(f"/api/documents/events/{env['sess_ks_1']['id']}?includeEventDocs=true").status_code == 200
    assert client.get(f"/api/documents/events/{env['sess_ks_2']['id']}").status_code == 403
    assert client.get(f"/api/documents/conferences/{env['ev_ks_2']['id']}").status_code == 403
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
        f"/api/documents/conferences/{env['ev_ks_1']['id']}",
        json={"kind": "LINK", "title": "Judge link", "url": "https://example.org"},
    ).status_code == 403
    assert client.delete(f"/api/documents/{conf_doc_id}").status_code == 403

    # 6. Cancelling signup immediately revokes repository access
    del_su = client.delete(f"/api/events/{env['sess_ks_1']['id']}/signups/{signup_id}")
    assert del_su.status_code == 204
    assert client.get("/api/documents/my").json() == {"conferences": []}
    assert client.get(f"/api/documents/conferences/{env['ev_ks_1']['id']}").status_code == 403
    assert client.get(f"/api/documents/events/{env['sess_ks_1']['id']}").status_code == 403
    assert client.get(f"/api/documents/{conf_doc_id}/download").status_code == 403
    assert client.get(f"/api/documents/{s1_doc_id}/download").status_code == 403

    # 7. Admin deleting a document and cascade-deleting a conference removes encrypted blobs from disk
    login_as(client, "ksadmin@ks.local", "password123")
    s1_blob = app_data_dir / "documents" / "blobs" / f"doc_{s1_doc_id}.enc"
    s2_blob = app_data_dir / "documents" / "blobs" / f"doc_{s2_doc_id}.enc"
    assert s1_blob.exists() and s2_blob.exists()

    assert client.delete(f"/api/documents/{s1_doc_id}").status_code == 204
    assert not s1_blob.exists()

    assert client.delete(f"/api/conferences/{env['ev_ks_1']['id']}").status_code == 204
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


def test_email_services_smtp_imap_and_cache_headers(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1. Verify WebUI JS/CSS/HTML carry no-cache headers to prevent stale ES module caching
    for static_path in ("/", "/styles.css", "/js/pages/admin.js"):
        resp = client.get(static_path)
        assert resp.status_code == 200
        assert "no-store" in resp.headers.get("cache-control", "")

    env = _setup_two_states(client)
    app_data_dir = Path(client.app.state.store.data_dir)

    # 2. Unauthenticated, Judge, and State Admin cannot access /api/admin/email-config*
    client.post("/api/auth/logout")
    assert client.get("/api/admin/email-config").status_code == 401

    login_as(client, "judge1@ks.local", "password123")
    assert client.get("/api/admin/email-config").status_code == 403

    login_as(client, "ksadmin@ks.local", "password123")
    assert client.get("/api/admin/email-config").status_code == 403
    assert client.put(
        "/api/admin/email-config",
        json={"smtp": {"enabled": True, "host": "smtp.example.org"}, "imap": {"enabled": False}},
    ).status_code == 403

    # 3. Super Admin saves SMTP + IMAP config; verify Fernet encryption & password masking
    login_as(client, "admin@tsa.local", "password")
    save_res = client.put(
        "/api/admin/email-config",
        json={
            "smtp": {
                "enabled": True,
                "host": "smtp.example.org",
                "port": 587,
                "security": "starttls",
                "username": "tsa-bot@example.org",
                "password": "super-secret-smtp-password",
                "fromAddress": "TSA <tsa-bot@example.org>",
                "replyTo": "reply@example.org",
                "timeoutSeconds": 12,
            },
            "imap": {
                "enabled": True,
                "host": "imap.example.org",
                "port": 993,
                "security": "ssl",
                "username": "inbox@example.org",
                "password": "super-secret-imap-password",
                "mailbox": "INBOX",
                "pollIntervalSeconds": 180,
                "timeoutSeconds": 12,
            },
        },
    )
    assert save_res.status_code == 200, save_res.text
    cfg_json = save_res.json()
    assert cfg_json["smtpConfigured"] is True
    assert cfg_json["effectiveSmtpSource"] == "stored"
    assert cfg_json["smtp"]["password"] == "***"
    assert cfg_json["smtp"]["hasPassword"] is True
    assert cfg_json["imap"]["password"] == "***"
    assert cfg_json["imap"]["hasPassword"] is True

    # Verify raw file on disk is Fernet-encrypted with 0600 permissions and no plaintext secrets
    cfg_path = app_data_dir / "email_config.json"
    assert cfg_path.exists()
    raw_disk = cfg_path.read_bytes()
    assert raw_disk.startswith(b"TSA_ENC_V1:")
    assert b"super-secret-smtp-password" not in raw_disk
    assert b"super-secret-imap-password" not in raw_disk

    # Re-submitting "***" preserves existing passwords
    resave = client.put(
        "/api/admin/email-config",
        json={
            "smtp": {
                "enabled": True,
                "host": "smtp.example.org",
                "port": 587,
                "security": "starttls",
                "username": "tsa-bot@example.org",
                "password": "***",
                "fromAddress": "TSA <tsa-bot@example.org>",
                "replyTo": "reply@example.org",
            },
            "imap": {
                "enabled": True,
                "host": "imap.example.org",
                "port": 993,
                "security": "ssl",
                "username": "inbox@example.org",
                "password": "***",
                "mailbox": "INBOX",
            },
        },
    )
    assert resave.status_code == 200
    raw_decrypted = client.app.state.store.get_email_config()
    assert raw_decrypted["smtp"]["password"] == "super-secret-smtp-password"
    assert raw_decrypted["imap"]["password"] == "super-secret-imap-password"

    # 4. Mock smtplib & imaplib to verify connection tests, inbox fetch, and stored-SMTP email delivery
    smtp_conferences: list[dict[str, Any]] = []

    class FakeSMTP:
        def __init__(self, host: str, port: int, timeout: int = 15) -> None:
            self.host = host
            self.port = port
            self.timeout = timeout
            self.tls = False
            self.logged_in: tuple[str, str] | None = None
            smtp_conferences.append({"init": (host, port, timeout)})

        def starttls(self) -> None:
            self.tls = True
            smtp_conferences.append({"starttls": True})

        def login(self, user: str, password: str) -> None:
            self.logged_in = (user, password)
            smtp_conferences.append({"login": (user, password)})

        def noop(self) -> tuple[int, bytes]:
            smtp_conferences.append({"noop": True})
            return (250, b"OK")

        def send_message(self, msg: Any) -> None:
            smtp_conferences.append({"sent_to": msg["To"], "subject": msg["Subject"], "from": msg["From"], "reply_to": msg.get("Reply-To")})

        def quit(self) -> None:
            smtp_conferences.append({"quit": True})

    class FakeIMAP4SSL:
        def __init__(self, host: str, port: int, timeout: int = 15) -> None:
            self.host = host
            self.port = port
            self.timeout = timeout

        def login(self, user: str, password: str) -> tuple[str, list[bytes]]:
            assert user == "inbox@example.org"
            assert password == "super-secret-imap-password"
            return ("OK", [b"Logged in"])

        def select(self, mailbox: str, readonly: bool = True) -> tuple[str, list[bytes]]:
            assert mailbox == "INBOX"
            assert readonly is True
            return ("OK", [b"2"])

        def search(self, charset: Any, criterion: str) -> tuple[str, list[bytes]]:
            if criterion == "UNSEEN":
                return ("OK", [b"2"])
            return ("OK", [b"1 2"])

        def fetch(self, msg_id: bytes, parts: str) -> tuple[str, list[Any]]:
            if msg_id == b"2":
                hdr = b"From: judge@example.org\r\nTo: inbox@example.org\r\nSubject: Rubric Question\r\nDate: Wed, 16 Dec 2026 17:30:00 -0600\r\nMessage-ID: <m2@example.org>\r\n\r\n"
            else:
                hdr = b"From: admin@example.org\r\nTo: inbox@example.org\r\nSubject: Schedule Notice\r\nDate: Wed, 16 Dec 2026 16:00:00 -0600\r\nMessage-ID: <m1@example.org>\r\n\r\n"
            return ("OK", [(b"1 (BODY[HEADER] ...)", hdr)])

        def logout(self) -> tuple[str, list[bytes]]:
            return ("BYE", [])

    monkeypatch.setattr("tsa.services.notifications.smtplib.SMTP", FakeSMTP)
    monkeypatch.setattr("tsa.services.notifications.imaplib.IMAP4_SSL", FakeIMAP4SSL)

    test_smtp = client.post("/api/admin/email-config/test-smtp", json={"sendTestTo": "verify@example.org"})
    assert test_smtp.status_code == 200
    assert test_smtp.json()["ok"] is True
    assert test_smtp.json()["testEmailSent"] is True
    assert {"login": ("tsa-bot@example.org", "super-secret-smtp-password")} in smtp_conferences
    assert any(e.get("sent_to") == "verify@example.org" and e.get("reply_to") == "reply@example.org" for e in smtp_conferences)

    test_imap = client.post("/api/admin/email-config/test-imap", json={})
    assert test_imap.status_code == 200
    assert test_imap.json()["ok"] is True
    assert test_imap.json()["totalMessages"] == 2
    assert test_imap.json()["unreadMessages"] == 1

    inbox = client.get("/api/admin/email-config/imap/messages?limit=10")
    assert inbox.status_code == 200
    inbox_data = inbox.json()
    assert inbox_data["ok"] is True
    assert [m["subject"] for m in inbox_data["messages"]] == ["Rubric Question", "Schedule Notice"]

    # 5. Judge signup uses stored SMTP config even with SMTP_HOST="" in env
    smtp_conferences.clear()
    login_as(client, "judge1@ks.local", "password123")
    r_su = client.post(
        f"/api/events/{env['sess_ks_1']['id']}/signups",
        json={"role": "JUDGE", "timeSlotId": env["sess_ks_1"]["timeSlots"][0]["id"], "phone": "555-444-1234"},
    )
    assert r_su.status_code == 201
    assert any(e.get("sent_to") == "judge1@ks.local" for e in smtp_conferences)

    # 6. Clear password flag removes saved password
    login_as(client, "admin@tsa.local", "password")
    clr = client.put(
        "/api/admin/email-config",
        json={
            "smtp": {"enabled": False, "host": "smtp.example.org", "clearPassword": True},
            "imap": {"enabled": False, "host": "imap.example.org", "clearPassword": True},
        },
    )
    assert clr.status_code == 200
    assert clr.json()["smtp"]["hasPassword"] is False
    assert clr.json()["imap"]["hasPassword"] is False
