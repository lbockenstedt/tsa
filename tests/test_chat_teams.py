from __future__ import annotations
import json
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
    assert channel_calls[0]["json"]["message"]["body"]["content"] == "Help with my signup"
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
    assert webhook_calls[0]["json"]["attachments"][0]["content"]["body"][0]["text"] == "Question via webhook"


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