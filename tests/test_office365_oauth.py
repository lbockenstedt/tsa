from __future__ import annotations
import json
from typing import Any, Dict, List, Optional

import pytest
from fastapi.testclient import TestClient

from tests.conftest import login_as


class _FakeResponse:
    """Minimal httpx.Response stand-in used by the mocked Graph client."""

    def __init__(self, status_code: int = 200, payload: Optional[Dict[str, Any]] = None, text: str = "") -> None:
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self.text = text if text else (json.dumps(self._payload) if payload is not None else "")

    def json(self) -> Dict[str, Any]:
        return self._payload


class _FakeHttpx:
    """Records outbound calls and replays canned token/Graph responses."""

    def __init__(self) -> None:
        self.calls: List[Dict[str, Any]] = []
        self.token_response = _FakeResponse(200, {"access_token": "tok-123", "expires_in": 3599, "token_type": "Bearer"})
        self.sendmail_response = _FakeResponse(202, {})
        self.messages_response = _FakeResponse(200, {"value": []})
        self.users_response = _FakeResponse(200, {"value": []})

    def post(self, url: str, data: Optional[dict] = None, json: Optional[dict] = None,
             headers: Optional[dict] = None, timeout: Any = None) -> _FakeResponse:
        self.calls.append({"method": "POST", "url": url, "data": data, "json": json, "headers": headers})
        if "login.microsoftonline.com" in url:
            return self.token_response
        return self.sendmail_response

    def get(self, url: str, headers: Optional[dict] = None, timeout: Any = None) -> _FakeResponse:
        self.calls.append({"method": "GET", "url": url, "headers": headers})
        if "/messages" in url:
            return self.messages_response
        return self.users_response


@pytest.fixture
def super_admin(client: TestClient) -> TestClient:
    login_as(client, "admin@tsa.local", "password")
    return client


@pytest.fixture
def fake_httpx(monkeypatch: pytest.MonkeyPatch) -> _FakeHttpx:
    fake = _FakeHttpx()
    monkeypatch.setattr("tsa.services.notifications.httpx", fake)
    return fake


OAUTH_SMTP = {
    "enabled": True,
    "host": "smtp.office365.com",
    "port": 587,
    "security": "starttls",
    "username": "tsa@contoso.org",
    "authType": "oauth2",
    "tenantId": "contoso.onmicrosoft.com",
    "clientId": "client-abc-123",
    "clientSecret": "sec-secret-456",
    "fromAddress": "TSA <tsa@contoso.org>",
}

OAUTH_IMAP = {
    "enabled": True,
    "host": "outlook.office365.com",
    "port": 993,
    "security": "ssl",
    "username": "tsa@contoso.org",
    "authType": "oauth2",
    "tenantId": "contoso.onmicrosoft.com",
    "clientId": "client-abc-123",
    "clientSecret": "sec-secret-456",
}


def test_oauth2_config_saved_and_masked(super_admin: TestClient) -> None:
    response = super_admin.put(
        "/api/admin/email-config",
        json={"smtp": OAUTH_SMTP, "imap": OAUTH_IMAP},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["smtp"]["authType"] == "oauth2"
    assert body["smtp"]["clientSecret"] == "***"
    assert body["smtp"]["hasClientSecret"] is True
    assert body["imap"]["authType"] == "oauth2"
    assert body["imap"]["clientSecret"] == "***"
    assert body["imap"]["hasClientSecret"] is True
    # Non-secret OAuth fields stay visible.
    assert body["smtp"]["tenantId"] == "contoso.onmicrosoft.com"
    assert body["smtp"]["clientId"] == "client-abc-123"


def test_basic_auth_is_default_and_unmasked_secret_absent(super_admin: TestClient) -> None:
    response = super_admin.put(
        "/api/admin/email-config",
        json={
            "smtp": {"enabled": True, "host": "smtp.example.org", "username": "u", "password": "p"},
            "imap": {"enabled": False},
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["smtp"]["authType"] == "basic"
    assert body["smtp"]["clientSecret"] == ""
    assert body["smtp"]["hasClientSecret"] is False
    assert body["imap"]["authType"] == "basic"


def test_masked_client_secret_preserved_on_resubmit(super_admin: TestClient) -> None:
    super_admin.put("/api/admin/email-config", json={"smtp": OAUTH_SMTP, "imap": OAUTH_IMAP})
    # Resubmit with the masked placeholder — the stored secret must survive.
    resubmit = {**OAUTH_SMTP, "clientSecret": "***"}
    response = super_admin.put("/api/admin/email-config", json={"smtp": resubmit, "imap": {**OAUTH_IMAP, "clientSecret": "***"}})
    assert response.status_code == 200
    saved = super_admin.app.state.store.get_email_config()
    assert saved["smtp"]["clientSecret"] == "sec-secret-456"
    assert saved["imap"]["clientSecret"] == "sec-secret-456"


def test_test_smtp_outbound_uses_graph_sendmail(super_admin: TestClient, fake_httpx: _FakeHttpx) -> None:
    response = super_admin.post(
        "/api/admin/email-config/test-smtp",
        json={"smtp": OAUTH_SMTP, "sendTestTo": "judge@example.org"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["testEmailSent"] is True

    token_calls = [c for c in fake_httpx.calls if "login.microsoftonline.com" in c["url"]]
    assert len(token_calls) == 1
    assert token_calls[0]["url"] == "https://login.microsoftonline.com/contoso.onmicrosoft.com/oauth2/v2.0/token"
    assert token_calls[0]["data"] == {
        "grant_type": "client_credentials",
        "client_id": "client-abc-123",
        "client_secret": "sec-secret-456",
        "scope": "https://graph.microsoft.com/.default",
    }

    send_calls = [c for c in fake_httpx.calls if c["url"].endswith("/sendMail")]
    assert len(send_calls) == 1
    assert send_calls[0]["url"] == "https://graph.microsoft.com/v1.0/users/tsa@contoso.org/sendMail"
    assert send_calls[0]["headers"]["Authorization"] == "Bearer tok-123"
    message = send_calls[0]["json"]["message"]
    assert message["toRecipients"][0]["emailAddress"]["address"] == "judge@example.org"
    assert message["body"]["contentType"] == "Text"


def test_test_imap_inbound_uses_graph_messages(super_admin: TestClient, fake_httpx: _FakeHttpx) -> None:
    fake_httpx.messages_response = _FakeResponse(200, {"value": [
        {"id": "m1", "subject": "First", "isRead": True, "receivedDateTime": "2026-12-28T10:00:00Z",
         "from": {"emailAddress": {"address": "a@example.org"}},
         "toRecipients": [{"emailAddress": {"address": "tsa@contoso.org"}}]},
        {"id": "m2", "subject": "Second", "isRead": False, "receivedDateTime": "2026-12-28T11:00:00Z",
         "from": {"emailAddress": {"address": "b@example.org"}},
         "toRecipients": [{"emailAddress": {"address": "tsa@contoso.org"}}]},
    ]})
    response = super_admin.post("/api/admin/email-config/test-imap", json={"imap": OAUTH_IMAP})
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["totalMessages"] == 2
    assert body["unreadMessages"] == 1

    get_calls = [c for c in fake_httpx.calls if c["method"] == "GET"]
    assert len(get_calls) == 1
    assert get_calls[0]["url"] == "https://graph.microsoft.com/v1.0/users/tsa@contoso.org/messages?$top=10"
    assert get_calls[0]["headers"]["Authorization"] == "Bearer tok-123"


def test_oauth2_token_failure_reports_error(super_admin: TestClient, fake_httpx: _FakeHttpx) -> None:
    fake_httpx.token_response = _FakeResponse(
        401, {"error": "invalid_client", "error_description": "AADSTS7000215: Invalid client secret provided."}
    )
    response = super_admin.post(
        "/api/admin/email-config/test-smtp",
        json={"smtp": OAUTH_SMTP, "sendTestTo": "judge@example.org"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert body["testEmailSent"] is False
    assert "401" in body["message"]
    # No sendMail attempt after the token request failed.
    assert not [c for c in fake_httpx.calls if c["url"].endswith("/sendMail")]


def test_oauth2_missing_credentials_reports_error(super_admin: TestClient, fake_httpx: _FakeHttpx) -> None:
    incomplete = {**OAUTH_IMAP, "clientSecret": ""}
    response = super_admin.post("/api/admin/email-config/test-imap", json={"imap": incomplete})
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert "tenantId, clientId, and clientSecret" in body["message"]
    assert fake_httpx.calls == []


def test_o365_users_endpoint_lists_graph_users(super_admin: TestClient, fake_httpx: _FakeHttpx) -> None:
    # Persist an OAuth2 SMTP config so the route can resolve Graph credentials.
    super_admin.put("/api/admin/email-config", json={"smtp": OAUTH_SMTP, "imap": OAUTH_IMAP})
    fake_httpx.users_response = _FakeResponse(200, {"value": [
        {"displayName": "TSA Admin", "mail": "tsa@contoso.org", "userPrincipalName": "tsa@contoso.org"},
        {"displayName": "Judge One", "mail": "", "userPrincipalName": "judge1@contoso.org"},
    ]})
    response = super_admin.get("/api/admin/email/o365-users")
    assert response.status_code == 200
    users = response.json()
    assert isinstance(users, list)
    assert {"displayName": "TSA Admin", "email": "tsa@contoso.org"} in users
    # Falls back to userPrincipalName when mail is empty.
    assert {"displayName": "Judge One", "email": "judge1@contoso.org"} in users

    user_calls = [c for c in fake_httpx.calls if c["method"] == "GET" and "/users?" in c["url"]]
    assert len(user_calls) == 1
    assert "$select=displayName,mail,userPrincipalName" in user_calls[0]["url"]
    assert "$top=100" in user_calls[0]["url"]
    assert user_calls[0]["headers"]["Authorization"] == "Bearer tok-123"


def test_o365_users_endpoint_requires_oauth2(super_admin: TestClient) -> None:
    # No OAuth2 config saved → the route rejects before touching Graph.
    response = super_admin.get("/api/admin/email/o365-users")
    assert response.status_code == 400
    assert "OAuth2" in response.json()["error"]


def test_sendmail_prefers_default_from_user(super_admin: TestClient, fake_httpx: _FakeHttpx) -> None:
    smtp_cfg = {**OAUTH_SMTP, "defaultFromUser": "sender@contoso.org"}
    response = super_admin.post(
        "/api/admin/email-config/test-smtp",
        json={"smtp": smtp_cfg, "sendTestTo": "judge@example.org"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    send_calls = [c for c in fake_httpx.calls if c["url"].endswith("/sendMail")]
    assert len(send_calls) == 1
    # defaultFromUser overrides the SMTP username for the sendMail mailbox.
    assert "/users/sender@contoso.org/sendMail" in send_calls[0]["url"]


def test_sendmail_falls_back_to_username_without_default(super_admin: TestClient, fake_httpx: _FakeHttpx) -> None:
    # OAUTH_SMTP has no defaultFromUser → sendMail uses the SMTP username.
    response = super_admin.post(
        "/api/admin/email-config/test-smtp",
        json={"smtp": OAUTH_SMTP, "sendTestTo": "judge@example.org"},
    )
    assert response.status_code == 200
    send_calls = [c for c in fake_httpx.calls if c["url"].endswith("/sendMail")]
    assert len(send_calls) == 1
    assert "/users/tsa@contoso.org/sendMail" in send_calls[0]["url"]