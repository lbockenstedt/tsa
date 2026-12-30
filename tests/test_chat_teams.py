from __future__ import annotations
import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import pytest
from fastapi.testclient import TestClient

from tests.conftest import login_as


class _FakeResponse:
    """Minimal httpx.Response stand-in used by the mocked Teams/Graph client."""

    def __init__(self, status_code: int = 200, payload: Optional[Dict[str, Any]] = None, text: str = "") -> None:
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self.text = text if text else (json.dumps(self._payload) if payload is not None else "")

    def json(self) -> Dict[str, Any]:
        return self._payload


class _FakeHttpx:
    """Records outbound calls and replays canned token/Graph/webhook responses."""

    def __init__(self) -> None:
        self.calls: List[Dict[str, Any]] = []
        self.token_response = _FakeResponse(200, {"access_token": "tok-123", "expires_in": 3599, "token_type": "Bearer"})
        self.post_response = _FakeResponse(201, {"id": "msg-1"})

    def post(self, url: str, data: Optional[dict] = None, json: Optional[dict] = None,
             headers: Optional[dict] = None, timeout: Any = None) -> _FakeResponse:
        self.calls.append({"method": "POST", "url": url, "data": data, "json": json, "headers": headers})
        if "login.microsoftonline.com" in url:
            return self.token_response
        return self.post_response


@pytest.fixture
def super_admin(client: TestClient) -> TestClient:
    login_as(client, "admin@tsa.local", "password")
    return client


@pytest.fixture
def fake_httpx(monkeypatch: pytest.MonkeyPatch) -> _FakeHttpx:
    fake = _FakeHttpx()
    monkeypatch.setattr("tsa.routes.chat.httpx", fake)
    monkeypatch.setattr("tsa.services.notifications.httpx", fake)
    return fake


def _register(client: TestClient, email: str, password: str = "password") -> dict:
    response = client.post(
        "/api/auth/register",
        json={"email": email, "password": password, "name": "Chat Student"},
    )
    assert response.status_code == 201
    return response.json()


def _enable_graph_chat(client: TestClient) -> None:
    """Enable live chat with Graph delivery and save OAuth2 email credentials."""
    resp = client.put("/api/admin/chat", json={"enabled": True, "teamId": "team-1", "channelId": "chan-1"})
    assert resp.status_code == 200
    resp = client.put("/api/admin/email-config", json={
        "smtp": {
            "enabled": True,
            "host": "smtp.office365.com",
            "authType": "oauth2",
            "tenantId": "tenant-1",
            "clientId": "client-1",
            "clientSecret": "secret-1",
        },
        "imap": {},
    })
    assert resp.status_code == 200


def test_chat_status_requires_auth_and_reports_disabled(client: TestClient) -> None:
    assert client.get("/api/chat/status").status_code == 401

    login_as(client, "admin@tsa.local", "password")
    body = client.get("/api/chat/status").json()
    assert body == {"enabled": False}


def test_admin_chat_endpoints_are_super_admin_only(client: TestClient) -> None:
    _register(client, "student1@tsa.local")
    # The register call switched the session to the non-admin user.
    assert client.get("/api/admin/chat").status_code == 403
    assert client.put("/api/admin/chat", json={"enabled": True}).status_code == 403

    login_as(client, "admin@tsa.local", "password")
    defaults = client.get("/api/admin/chat").json()
    assert defaults["enabled"] is False
    assert defaults["teamId"] == ""
    assert defaults["channelId"] == ""
    assert defaults["webhookUrl"] == ""
    assert defaults["retentionHours"] == 168

    saved = client.put("/api/admin/chat", json={
        "enabled": True,
        "teamId": "team-9",
        "channelId": "chan-9",
        "webhookUrl": "https://example.test/hooks/abc",
    }).json()
    assert saved["enabled"] is True
    assert saved["teamId"] == "team-9"

    again = client.get("/api/admin/chat").json()
    assert again["channelId"] == "chan-9"
    assert again["webhookUrl"] == "https://example.test/hooks/abc"


def test_send_via_graph_posts_channel_message_and_stores_teams_id(
    client: TestClient, super_admin: TestClient, fake_httpx: _FakeHttpx
) -> None:
    _enable_graph_chat(client)
    student = _register(client, "graphstudent@tsa.local")
    login_as(client, "graphstudent@tsa.local", "password")

    resp = client.post("/api/chat/send", json={"text": "Help with my signup"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["delivered"] is True
    assert body["message"]["sender"] == "user"
    assert body["message"]["text"] == "Help with my signup"

    token_calls = [c for c in fake_httpx.calls if "login.microsoftonline.com" in c["url"]]
    channel_calls = [c for c in fake_httpx.calls if "/teams/team-1/channels/chan-1/messages" in c["url"]]
    assert token_calls, "expected an OAuth2 token request"
    assert channel_calls, "expected a Graph channel message POST"
    # chat_send prefixes a sender label; the raw text must survive at the end.
    assert channel_calls[0]["json"]["message"]["body"]["content"].endswith("Help with my signup")
    assert channel_calls[0]["headers"]["Authorization"] == "Bearer tok-123"

    messages = client.get("/api/chat/messages").json()["messages"]
    assert len(messages) == 1
    assert messages[0]["teamsMessageId"] == "msg-1"
    assert student  # registered user payload sanity


def test_send_webhook_fallback_when_no_team_channel(client: TestClient, super_admin: TestClient, fake_httpx: _FakeHttpx) -> None:
    resp = client.put("/api/admin/chat", json={"enabled": True, "webhookUrl": "https://example.test/hooks/xyz"})
    assert resp.status_code == 200
    _register(client, "webhookstudent@tsa.local")
    login_as(client, "webhookstudent@tsa.local", "password")

    resp = client.post("/api/chat/send", json={"text": "Question via webhook"})
    assert resp.status_code == 200
    assert resp.json()["delivered"] is True

    webhook_calls = [c for c in fake_httpx.calls if c["url"] == "https://example.test/hooks/xyz"]
    assert webhook_calls, "expected a POST to the configured webhook URL"
    assert webhook_calls[0]["json"]["type"] == "message"
    # chat_send prefixes a sender label; the raw text must survive at the end.
    assert webhook_calls[0]["json"]["attachments"][0]["content"]["body"][0]["text"].endswith("Question via webhook")


def test_send_rejected_when_disabled_or_empty(client: TestClient, super_admin: TestClient) -> None:
    assert client.post("/api/chat/send", json={"text": "hello"}).status_code == 403

    client.put("/api/admin/chat", json={"enabled": True, "webhookUrl": "https://example.test/hooks/xyz"})
    assert client.post("/api/chat/send", json={"text": "   "}).status_code == 400


def test_teams_webhook_appends_reply_and_rejects_unknown_user(
    client: TestClient, super_admin: TestClient
) -> None:
    _register(client, "replystudent@tsa.local")

    resp = client.post("/api/chat/teams-webhook", json={
        "threadId": "t-1",
        "text": "Reply from Teams",
        "from": "replystudent@tsa.local",
    })
    assert resp.status_code == 200
    assert resp.json() == {"ok": True}

    login_as(client, "replystudent@tsa.local", "password")
    messages = client.get("/api/chat/messages").json()["messages"]
    assert len(messages) == 1
    assert messages[0]["sender"] == "teams"
    assert messages[0]["text"] == "Reply from Teams"
    assert messages[0]["teamsMessageId"] == "t-1"

    unknown = client.post("/api/chat/teams-webhook", json={
        "threadId": "t-2",
        "text": "Nobody here",
        "from": "ghost@tsa.local",
    })
    assert unknown.status_code == 404


def test_admin_chat_threads_list_and_reply(client: TestClient) -> None:
    _register(client, "inboxstudent@tsa.local")  # session switches to the non-admin user
    assert client.get("/api/admin/chat/threads").status_code == 403
    assert client.post("/api/admin/chat/threads/1/reply", json={"text": "hi"}).status_code == 403

    login_as(client, "admin@tsa.local", "password")
    assert client.get("/api/admin/chat/threads").json() == {"threads": []}

    # Seed a user message through the Teams bridge.
    seeded = client.post("/api/chat/teams-webhook", json={
        "text": "Need help with my signup",
        "from": "inboxstudent@tsa.local",
    })
    assert seeded.status_code == 200

    threads = client.get("/api/admin/chat/threads").json()["threads"]
    assert len(threads) == 1
    thread = threads[0]
    assert thread["userName"] == "Chat Student"
    assert thread["userEmail"] == "inboxstudent@tsa.local"
    assert thread["lastMessage"] == "Need help with my signup"
    assert thread["updatedAt"]
    assert len(thread["messages"]) == 1
    assert thread["messages"][0]["sender"] == "teams"
    user_id = thread["userId"]

    reply = client.post(f"/api/admin/chat/threads/{user_id}/reply", json={"text": "On it — check your email."})
    assert reply.status_code == 200
    body = reply.json()
    assert body["ok"] is True
    assert body["message"]["sender"] == "Super Admin"
    assert body["message"]["text"] == "On it — check your email."

    threads = client.get("/api/admin/chat/threads").json()["threads"]
    assert len(threads) == 1
    assert [m["sender"] for m in threads[0]["messages"]] == ["teams", "Super Admin"]

    # Empty reply is rejected; unknown user is 404.
    assert client.post(f"/api/admin/chat/threads/{user_id}/reply", json={"text": "   "}).status_code == 400
    assert client.post("/api/admin/chat/threads/9999/reply", json={"text": "hello"}).status_code == 404


def test_bot_messages_routes_activity_reply_to_matching_thread(
    client: TestClient, super_admin: TestClient, fake_httpx: _FakeHttpx
) -> None:
    _enable_graph_chat(client)
    _register(client, "botstudent@tsa.local")
    login_as(client, "botstudent@tsa.local", "password")
    send = client.post("/api/chat/send", json={"text": "Question for the bot"})
    assert send.status_code == 200
    messages = client.get("/api/chat/messages").json()["messages"]
    assert messages[0]["teamsMessageId"] == "msg-1"

    # Bot Framework activity with a matching replyToId.
    resp = client.post("/api/chat/bot-messages", json={
        "type": "message",
        "text": "<at>Judge Support Bot</at>Here is the answer",
        "from": {"id": "bot-1", "name": "Judge Support Bot"},
        "conversation": {"id": "conv-1"},
        "replyToId": "msg-1",
        "serviceUrl": "https://svc.example.test",
        "channelData": {"team": {"id": "team-1"}},
    })
    assert resp.status_code == 200
    assert resp.json() == {"ok": True}

    messages = client.get("/api/chat/messages").json()["messages"]
    assert len(messages) == 2
    assert messages[1]["sender"] == "Judge Support Bot"
    assert messages[1]["text"] == "Here is the answer"

    # Non-message activities are accepted but not appended.
    ignored = client.post("/api/chat/bot-messages", json={"type": "typing", "text": "..."})
    assert ignored.status_code == 200
    assert len(client.get("/api/chat/messages").json()["messages"]) == 2

    # Without a matching replyToId, falls back to the most recent active thread.
    fallback = client.post("/api/chat/bot-messages", json={
        "type": "message",
        "text": "Follow-up without a reply id",
        "from": {"name": "Judge Support Bot"},
    })
    assert fallback.status_code == 200
    messages = client.get("/api/chat/messages").json()["messages"]
    assert len(messages) == 3
    assert messages[2]["text"] == "Follow-up without a reply id"


def test_send_after_bot_message_reuses_teams_conversation_thread(
    client: TestClient, super_admin: TestClient, fake_httpx: _FakeHttpx
) -> None:
    _enable_graph_chat(client)
    _register(client, "threadstudent@tsa.local")
    login_as(client, "threadstudent@tsa.local", "password")

    first = client.post("/api/chat/send", json={"text": "first question"})
    assert first.status_code == 200
    assert first.json()["delivered"] is True
    messages = client.get("/api/chat/messages").json()["messages"]
    assert messages[0]["teamsMessageId"] == "msg-1"

    # The bot reply establishes the Teams conversation for this user's thread.
    activity = client.post("/api/chat/bot-messages", json={
        "type": "message",
        "text": "answer from bot",
        "from": {"id": "bot-1", "name": "Judge Support Bot"},
        "conversation": {"id": "conv-42"},
        "replyToId": "msg-1",
        "serviceUrl": "https://svc.example.test",
    })
    assert activity.status_code == 200
    assert activity.json() == {"ok": True}

    # A follow-up from the same user must land in the SAME Teams thread via the
    # Bot Framework conversation API — no Graph channel post, no webhook.
    fake_httpx.calls.clear()
    follow_up = client.post("/api/chat/send", json={"text": "follow-up in same thread"})
    assert follow_up.status_code == 200
    assert follow_up.json()["delivered"] is True

    token_calls = [c for c in fake_httpx.calls if "login.microsoftonline.com" in c["url"]]
    conv_calls = [c for c in fake_httpx.calls
                  if c["url"] == "https://svc.example.test/v3/conversations/conv-42/activities"]
    graph_calls = [c for c in fake_httpx.calls if "/teams/team-1/channels/chan-1/messages" in c["url"]]
    webhook_calls = [c for c in fake_httpx.calls if "attachments" in (c.get("json") or {})]
    assert token_calls, "expected a Bot Framework token request"
    assert token_calls[0]["data"]["scope"] == "https://api.botframework.com/.default"
    assert conv_calls, "expected an activity POST to the established Teams conversation"
    # chat_send prefixes the sender label before delivery; the raw text must survive.
    assert conv_calls[0]["json"]["type"] == "message"
    assert conv_calls[0]["json"]["text"].endswith("follow-up in same thread")
    assert conv_calls[0]["headers"]["Authorization"] == "Bearer tok-123"
    assert not graph_calls, "thread-aware delivery must not also post to the Graph channel"
    assert not webhook_calls, "thread-aware delivery must not fall back to the webhook"

    messages = client.get("/api/chat/messages").json()["messages"]
    assert len(messages) == 3
    assert messages[2]["text"] == "follow-up in same thread"


def test_admin_chat_threads_requires_super_admin(client: TestClient) -> None:
    _register(client, "plainstudent@tsa.local")
    assert client.get("/api/admin/chat/threads").status_code == 403
    assert client.post("/api/admin/chat/threads/1/reply", json={"text": "hi"}).status_code == 403
    assert client.delete("/api/admin/chat/threads/1").status_code == 403


def test_clear_chat_messages_requires_auth(client: TestClient) -> None:
    assert client.delete("/api/chat/messages").status_code == 401


def test_user_and_admin_can_clear_chat_messages(client: TestClient, super_admin: TestClient) -> None:
    student = _register(client, "clearstudent@tsa.local")  # session switches to the student
    user_id = student["id"]
    seeded = client.post("/api/chat/teams-webhook", json={
        "text": "Question before clear",
        "from": "clearstudent@tsa.local",
    })
    assert seeded.status_code == 200
    assert len(client.get("/api/chat/messages").json()["messages"]) == 1
    store = client.app.state.store
    # Establish thread meta so the clear also removes it.
    store.set_chat_thread_meta(user_id, "conv-clear", "https://svc.example.test")
    assert store.get_chat_thread_meta(user_id)["teamsConversationId"] == "conv-clear"

    # The student clears their own thread.
    cleared = client.delete("/api/chat/messages")
    assert cleared.status_code == 200
    assert cleared.json() == {"ok": True}
    assert client.get("/api/chat/messages").json()["messages"] == []
    assert store.get_chat_thread_meta(2) == {}

    # Re-seed the thread for the admin-side clear.
    client.post("/api/chat/teams-webhook", json={"text": "Second question", "from": "clearstudent@tsa.local"})
    login_as(client, "admin@tsa.local", "password")
    threads = client.get("/api/admin/chat/threads").json()["threads"]
    assert len(threads) == 1
    admin_user_id = threads[0]["userId"]

    admin_clear = client.delete(f"/api/admin/chat/threads/{admin_user_id}")
    assert admin_clear.status_code == 200
    assert admin_clear.json() == {"ok": True}
    assert client.get("/api/admin/chat/threads").json() == {"threads": []}

    # Unknown user is 404.
    assert client.delete("/api/admin/chat/threads/9999").status_code == 404


def test_chat_retention_hours_default_persisted_and_validated(client: TestClient, super_admin: TestClient) -> None:
    assert client.get("/api/admin/chat").json()["retentionHours"] == 168

    saved = client.put("/api/admin/chat", json={"enabled": True, "retentionHours": 24}).json()
    assert saved["retentionHours"] == 24
    assert client.get("/api/admin/chat").json()["retentionHours"] == 24

    never = client.put("/api/admin/chat", json={"enabled": True, "retentionHours": 0}).json()
    assert never["retentionHours"] == 0

    # Negative retention is rejected by the request model (app maps validation errors to 400).
    assert client.put("/api/admin/chat", json={"enabled": True, "retentionHours": -1}).status_code == 400


def test_expired_chat_messages_are_pruned(client: TestClient, super_admin: TestClient) -> None:
    store = client.app.state.store
    now = datetime.now(timezone.utc)
    old_ts = (now - timedelta(hours=30)).isoformat().replace("+00:00", "Z")
    fresh_ts = (now - timedelta(hours=1)).isoformat().replace("+00:00", "Z")
    store._write_json(store.data_dir / "chat_threads.json", {
        "7": [
            {"sender": "user", "text": "old question", "createdAt": old_ts, "teamsMessageId": None},
            {"sender": "user", "text": "fresh question", "createdAt": fresh_ts, "teamsMessageId": None},
        ],
        "8": [
            {"sender": "user", "text": "ancient thread", "createdAt": old_ts, "teamsMessageId": None},
        ],
    })

    # Default retention is one week: nothing is pruned yet.
    assert store.get_chat_config()["retentionHours"] == 168
    assert len(store.list_chat_messages(7)) == 2
    assert len(store.list_chat_threads()) == 2

    # 24-hour retention prunes the 30-hour-old message, in listings and on disk.
    store.save_chat_config({"retentionHours": 24})
    assert [m["text"] for m in store.list_chat_messages(7)] == ["fresh question"]
    stored = store._read_json(store.data_dir / "chat_threads.json", {})
    assert [m["text"] for m in stored["7"]] == ["fresh question"]
    assert "8" not in stored  # fully expired thread is dropped

    # The admin inbox listing prunes as well.
    threads = client.get("/api/admin/chat/threads").json()["threads"]
    assert len(threads) == 1
    assert threads[0]["userId"] == "7"
    assert [m["text"] for m in threads[0]["messages"]] == ["fresh question"]

    # Retention 0 = never: expired messages survive.
    store.save_chat_config({"retentionHours": 0})
    store._write_json(store.data_dir / "chat_threads.json", {
        "7": [{"sender": "user", "text": "old question", "createdAt": old_ts, "teamsMessageId": None}],
    })
    assert [m["text"] for m in store.list_chat_messages(7)] == ["old question"]
    assert len(store.list_chat_threads()) == 1


def test_admin_purge_chat_messages_clears_every_thread(client: TestClient, super_admin: TestClient) -> None:
    store = client.app.state.store

    # Non-admin sessions cannot purge.
    student = _register(client, "purgestudent@tsa.local")  # session switches to the student
    assert client.post("/api/admin/chat/purge").status_code == 403

    # Seed the student's thread with a message and thread meta.
    login_as(client, "admin@tsa.local", "password")
    seeded = client.post("/api/chat/teams-webhook", json={
        "text": "Question before purge",
        "from": "purgestudent@tsa.local",
    })
    assert seeded.status_code == 200
    store.set_chat_thread_meta(student["id"], "conv-purge", "https://svc.example.test")
    assert len(store.list_chat_threads()) == 1

    purged = client.post("/api/admin/chat/purge")
    assert purged.status_code == 200
    assert purged.json() == {"ok": True, "cleared": 1}

    assert client.get("/api/admin/chat/threads").json() == {"threads": []}
    assert store.get_chat_thread_meta(student["id"]) == {}

    # A second purge with nothing stored clears zero messages.
    assert client.post("/api/admin/chat/purge").json() == {"ok": True, "cleared": 0}