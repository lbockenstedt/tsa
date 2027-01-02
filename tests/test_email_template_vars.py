from __future__ import annotations

import base64
import datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.conftest import login_as
from tsa.services.email_scheduler import load_rule_attachments, render_email_rule
from tsa.services.notifications import (
    _build_graph_message,
    _build_mime_message,
    _safe_render,
    ensure_html_body,
    format_readable_dt,
    looks_like_html,
    render_judge_signup_email,
    render_schedule_table_html,
)

SAMPLE_SLOTS: list[dict[str, Any]] = [
    {
        "conferenceName": "Kansas State Conference",
        "eventName": "Software Development",
        "startsAt": "2027-04-15T09:00:00Z",
        "endsAt": "2027-04-15T11:30:00Z",
        "room": "Room 204",
        "location": "Main Hall",
        "stateName": "Kansas",
    },
    {
        "conferenceName": "Kansas Regional Showcase",
        "eventName": "Cybersecurity",
        "startsAt": "2027-04-16T13:00:00Z",
        "endsAt": "2027-04-16T15:00:00Z",
        "room": "Room 102",
        "location": "Topeka",
        "stateName": "Kansas",
    },
]


# ── Template variable resolution ────────────────────────────────────────────

def test_safe_render_supports_single_and_double_braces() -> None:
    values = {"judge_name": "Dana Judge", "judge_email": "dana@example.org"}
    out = _safe_render(
        "Hi {{judge_name}} <{{judge_email}}> / {judge_name} / {unknown} {{stray}}",
        values,
    )
    assert out == "Hi Dana Judge <dana@example.org> / Dana Judge / {unknown} {{stray}}"


def test_judge_signup_template_vars() -> None:
    subject, body = render_judge_signup_email(
        template_subject="Confirm {{judge_name}} ({{judge_email}}) — {{state_name}}",
        template_body="Hello {{judge_name}},\n\n{{schedule_table}}\n\nThanks",
        judge_name="Dana Judge",
        judge_email="dana@example.org",
        slots=SAMPLE_SLOTS,
    )
    assert subject == "Confirm Dana Judge (dana@example.org) — Kansas"
    assert "<table" in body
    for column in ("Conference", "Room", "Day", "Time"):
        assert f"<th>{column}</th>" in body
    assert "Kansas State Conference" in body
    assert "Room 204" in body
    assert "Room 102" in body
    assert "Apr 15, 2027" in body
    assert "9:00 AM - 11:30 AM" in body
    assert "1:00 PM - 3:00 PM" in body


def test_render_judge_signup_email_keeps_legacy_single_brace_vars() -> None:
    subject, body = render_judge_signup_email(
        template_subject="Welcome {judge_name}",
        template_body="{slots_summary}",
        judge_name="Dana Judge",
        judge_email="dana@example.org",
        slots=SAMPLE_SLOTS,
    )
    assert subject == "Welcome Dana Judge"
    assert "Software Development" in body


def test_render_email_rule_supports_new_vars() -> None:
    subject, body = render_email_rule(
        "Reminder for {{judge_name}} ({{state_name}})",
        "{{schedule_table}}",
        {
            "recipientName": "Dana Judge",
            "recipientEmail": "dana@example.org",
            "recipientRole": "JUDGE",
            "stateName": "Kansas",
            "slots": SAMPLE_SLOTS,
        },
    )
    assert subject == "Reminder for Dana Judge (Kansas)"
    assert "<table" in body
    assert "<th>Day</th>" in body
    assert "Room 204" in body


# ── Readable datetime formatting ────────────────────────────────────────────

def test_format_readable_dt() -> None:
    assert format_readable_dt("2027-04-15T09:00:00Z") == "Thu, Apr 15, 2027 9:00 AM"
    assert format_readable_dt("2027-04-16T13:00:00Z") == "Fri, Apr 16, 2027 1:00 PM"
    assert format_readable_dt("2027-12-31T00:00:00Z") == "Fri, Dec 31, 2027 12:00 AM"
    # Unparseable / missing input falls back to the original string
    assert format_readable_dt("not a date") == "not a date"
    assert format_readable_dt("") == ""


# ── Schedule table rendering ────────────────────────────────────────────────

def test_schedule_table_escapes_html() -> None:
    out = render_schedule_table_html([
        {
            "conferenceName": "<script>alert(1)</script>",
            "eventName": "X",
            "startsAt": "",
            "endsAt": "",
            "room": "R & B <main>",
        },
    ])
    assert "<script>" not in out
    assert "&lt;script&gt;" in out
    assert "R &amp; B &lt;main&gt;" in out
    # Unparseable/missing times fall back to TBD placeholders
    assert "TBD" in out


def test_schedule_table_empty() -> None:
    assert render_schedule_table_html([]) == "<p>(No scheduled events)</p>"


# ── HTML body detection & conversion ────────────────────────────────────────

def test_html_detection_and_newline_conversion() -> None:
    assert looks_like_html("Hello\nWorld") is False
    assert looks_like_html("a < b and c > d") is False
    assert looks_like_html("<p>Hello</p>") is True
    assert looks_like_html("<table><tr><td>x</td></tr></table>") is True

    assert ensure_html_body("Line1\nLine2") == "Line1<br>Line2"
    assert ensure_html_body("R&D <3\nBye") == "R&amp;D &lt;3<br>Bye"
    preserved = "<b>Bold</b>\nsecond line"
    assert ensure_html_body(preserved) == preserved


# ── SMTP MIME & Graph payload builders ──────────────────────────────────────

def test_build_mime_message_html_body_and_attachments() -> None:
    pdf = b"%PDF-1.4 fake rubric content"
    msg = _build_mime_message(
        "judge@example.org",
        "Subject Here",
        "Line1\nLine2",
        "TSA <no-reply@example.org>",
        reply_to="replies@example.org",
        attachments=[{"filename": "rubric.pdf", "content": pdf, "contentType": "application/pdf"}],
    )
    assert msg.get_content_type() == "multipart/mixed"
    assert msg["To"] == "judge@example.org"
    assert msg["From"] == "TSA <no-reply@example.org>"
    assert msg["Reply-To"] == "replies@example.org"
    parts = msg.get_payload()
    assert len(parts) == 2
    assert parts[0].get_content_type() == "text/html"
    assert parts[0].get_payload(decode=True).decode("utf-8") == "Line1<br>Line2"
    assert parts[1].get_content_type() == "application/pdf"
    assert parts[1].get_filename() == "rubric.pdf"
    assert parts[1].get_payload(decode=True) == pdf


def test_build_mime_message_without_attachments_is_html_only() -> None:
    msg = _build_mime_message("a@b.c", "S", "plain body", "f@b.c")
    parts = msg.get_payload()
    assert len(parts) == 1
    assert parts[0].get_content_type() == "text/html"
    assert parts[0].get_payload(decode=True).decode("utf-8") == "plain body"


def test_build_graph_message_html_and_attachments() -> None:
    pdf = b"%PDF-1.4 graph attach"
    msg = _build_graph_message(
        "j@example.org",
        "Sub",
        "Hi\nThere",
        attachments=[{"filename": "x.pdf", "content": pdf, "contentType": "application/pdf; charset=x"}],
    )
    body = msg["message"]["body"]
    assert body["contentType"] == "HTML"
    assert body["content"] == "Hi<br>There"
    att = msg["message"]["attachments"][0]
    assert att["@odata.type"] == "#microsoft.graph.fileAttachment"
    assert att["name"] == "x.pdf"
    assert att["contentType"] == "application/pdf"
    assert base64.b64decode(att["contentBytes"]) == pdf


def test_build_graph_message_without_attachments() -> None:
    msg = _build_graph_message("j@example.org", "Sub", "plain")
    assert "attachments" not in msg["message"]
    assert msg["message"]["body"]["contentType"] == "HTML"


# ── Rule attachment loading ─────────────────────────────────────────────────

class _StubStore:
    def __init__(self, docs: dict[int, dict[str, Any]], blobs: dict[int, bytes]) -> None:
        self._docs = docs
        self._blobs = blobs

    def get_document(self, doc_id: int):
        return self._docs.get(doc_id)

    def read_document_blob(self, doc_id: int):
        return self._blobs.get(doc_id)


def test_load_rule_attachments_skips_missing_and_link_docs() -> None:
    store = _StubStore(
        docs={
            1: {"id": 1, "kind": "FILE", "fileName": "handbook.pdf", "contentType": "application/pdf"},
            2: {"id": 2, "kind": "LINK", "url": "https://example.org"},
        },
        blobs={1: b"%PDF-1.4 content", 3: b"orphan blob"},
    )
    out = load_rule_attachments(store, {"attachmentDocIds": [1, 2, 3]})
    assert out == [
        {"filename": "handbook.pdf", "content": b"%PDF-1.4 content", "contentType": "application/pdf"}
    ]
    assert load_rule_attachments(store, {}) == []
    assert load_rule_attachments(store, {"attachmentDocIds": None}) == []


# ── API-level: attachmentDocIds on email rules ──────────────────────────────

def _future_iso(days: int, hours: int = 0) -> str:
    now = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=days, hours=hours)
    return now.isoformat().replace("+00:00", "Z")


def _create_conference(client: TestClient, state_id: int) -> dict[str, Any]:
    r = client.post(
        "/api/conferences",
        json={
            "stateId": state_id,
            "name": "Attachment Conference",
            "level": "STATE",
            "location": "Hall B",
            "startsAt": _future_iso(14),
            "endsAt": _future_iso(14, hours=6),
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_email_rule_attachment_doc_ids_api(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    login_as(client, "admin@tsa.local", "password")
    st_id = client.post("/api/states", json={"name": "Attachment State", "code": "AS"}).json()["id"]
    ev = _create_conference(client, st_id)

    pdf = b"%PDF-1.4 attach test"
    r_doc = client.post(
        f"/api/documents/conferences/{ev['id']}",
        json={
            "kind": "FILE",
            "title": "Judge Rubric",
            "fileName": "rubric.pdf",
            "contentType": "application/pdf",
            "contentBase64": base64.b64encode(pdf).decode("ascii"),
        },
    )
    assert r_doc.status_code == 201, r_doc.text
    doc_id = r_doc.json()["id"]

    r_link = client.post(
        f"/api/documents/conferences/{ev['id']}",
        json={"kind": "LINK", "title": "Portal", "url": "https://example.org/portal"},
    )
    assert r_link.status_code == 201, r_link.text
    link_id = r_link.json()["id"]

    # Available-documents lists FILE docs only
    r_av = client.get("/api/admin/email-rules/available-documents")
    assert r_av.status_code == 200, r_av.text
    av_ids = [d["id"] for d in r_av.json()["documents"]]
    assert doc_id in av_ids
    assert link_id not in av_ids

    rule_payload = {
        "name": "Rubric Reminder",
        "scope": "CONFERENCE",
        "conferenceId": ev["id"],
        "recipientRoles": ["JUDGE"],
        "recipientScope": "CONFERENCE_SIGNUPS",
        "triggerType": "RELATIVE_TO_CONFERENCE",
        "offsetValue": 1,
        "offsetUnit": "DAYS",
        "offsetDirection": "BEFORE",
        "referencePoint": "CONFERENCE_START",
        "subject": "Rubric for {{judge_name}}",
        "body": "See attached.\n{{schedule_table}}",
        "attachmentDocIds": [doc_id],
    }
    r_rule = client.post("/api/admin/email-rules", json=rule_payload)
    assert r_rule.status_code == 201, r_rule.text
    assert r_rule.json()["attachmentDocIds"] == [doc_id]
    rule_id = r_rule.json()["id"]

    # Unknown document -> 404; external link doc -> 400
    r_missing = client.post("/api/admin/email-rules", json={**rule_payload, "name": "Bad Doc", "attachmentDocIds": [999999]})
    assert r_missing.status_code == 404
    r_link_att = client.post("/api/admin/email-rules", json={**rule_payload, "name": "Link Att", "attachmentDocIds": [link_id]})
    assert r_link_att.status_code == 400

    # Test-send includes the decrypted attachment
    captured: list[dict[str, Any]] = []

    def fake_send(to: str, subject: str, text: str, **kwargs: Any) -> bool:
        captured.append({"to": to, "subject": subject, "text": text, "attachments": kwargs.get("attachments")})
        return True

    monkeypatch.setattr("tsa.routes.email_rules.send_mail", fake_send)
    r_test = client.post(f"/api/admin/email-rules/{rule_id}/test", json={"toEmail": "judge@example.org"})
    assert r_test.status_code == 200, r_test.text
    assert r_test.json()["attachmentCount"] == 1
    assert captured[-1]["attachments"] == [
        {"filename": "rubric.pdf", "content": pdf, "contentType": "application/pdf"}
    ]

    # PATCH without attachmentDocIds preserves them; explicit [] clears them
    r_patch_keep = client.patch(f"/api/admin/email-rules/{rule_id}", json={"name": "Renamed Reminder"})
    assert r_patch_keep.status_code == 200, r_patch_keep.text
    assert r_patch_keep.json()["attachmentDocIds"] == [doc_id]

    r_patch_clear = client.patch(f"/api/admin/email-rules/{rule_id}", json={"attachmentDocIds": []})
    assert r_patch_clear.status_code == 200, r_patch_clear.text
    assert r_patch_clear.json()["attachmentDocIds"] == []