from __future__ import annotations
import json
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from tests.conftest import login_as

TENANT_ID = "contoso.onmicrosoft.com"
CLIENT_ID = "client-abc-123"
CLIENT_SECRET = "sec-secret-456"

ENTRA_CONFIG = {
    "enabled": True,
    "tenantId": TENANT_ID,
    "clientId": CLIENT_ID,
    "clientSecret": CLIENT_SECRET,
}


class _FakeResponse:
    """Minimal httpx.Response stand-in for mocked Entra/Graph calls."""

    def __init__(self, status_code: int = 200, payload: Optional[Dict[str, Any]] = None) -> None:
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self.text = json.dumps(self._payload)

    def json(self) -> Dict[str, Any]:
        return self._payload


class _FakeHttpx:
    """Records outbound calls and replays canned token/profile responses."""

    class HTTPError(Exception):
        """Stands in for httpx.HTTPError so the route's except-clause resolves."""

    def __init__(self) -> None:
        self.calls: List[Dict[str, Any]] = []
        self.token_response = _FakeResponse(200, {"access_token": "tok-123", "expires_in": 3599, "token_type": "Bearer"})
        self.profile_response = _FakeResponse(200, {
            "mail": "judge@contoso.org",
            "userPrincipalName": "judge@contoso.org",
            "displayName": "Judge Person",
        })
        self.member_response = _FakeResponse(200, {"value": []})

    def post(self, url: str, data: Optional[dict] = None, timeout: Any = None) -> _FakeResponse:
        self.calls.append({"method": "POST", "url": url, "data": data})
        return self.token_response

    def get(self, url: str, headers: Optional[dict] = None, timeout: Any = None) -> _FakeResponse:
        self.calls.append({"method": "GET", "url": url, "headers": headers})
        if "memberOf" in url:
            return self.member_response
        return self.profile_response


@pytest.fixture
def super_admin(client: TestClient) -> TestClient:
    login_as(client, "admin@tsa.local", "password")
    return client


@pytest.fixture
def fake_httpx(monkeypatch: pytest.MonkeyPatch) -> _FakeHttpx:
    fake = _FakeHttpx()
    monkeypatch.setattr("tsa.routes.auth.httpx", fake)
    return fake


def _enable_entra(client: TestClient, **overrides: Any) -> dict:
    body = {**ENTRA_CONFIG, **overrides}
    response = client.put("/api/admin/entra", json=body)
    assert response.status_code == 200
    return response.json()


# ── Admin config endpoints ──────────────────────────────────────────────────


def test_entra_config_requires_admin(client: TestClient) -> None:
    assert client.get("/api/admin/entra").status_code == 401
    assert client.put("/api/admin/entra", json=ENTRA_CONFIG).status_code == 401


def test_entra_config_saved_and_masked(super_admin: TestClient) -> None:
    body = _enable_entra(super_admin)
    assert body["enabled"] is True
    assert body["tenantId"] == TENANT_ID
    assert body["clientId"] == CLIENT_ID
    assert body["clientSecret"] == "***"
    assert body["hasClientSecret"] is True

    fetched = super_admin.get("/api/admin/entra").json()
    assert fetched["clientSecret"] == "***"
    assert fetched["hasClientSecret"] is True
    # The real secret must never leak through the API.
    assert CLIENT_SECRET not in json.dumps(fetched)
    # The stored value is intact.
    stored = super_admin.app.state.store.get_entra_config()
    assert stored["clientSecret"] == CLIENT_SECRET


def test_entra_masked_secret_preserved_on_resubmit(super_admin: TestClient) -> None:
    _enable_entra(super_admin)
    resubmit = {**ENTRA_CONFIG, "clientSecret": "***"}
    response = super_admin.put("/api/admin/entra", json=resubmit)
    assert response.status_code == 200
    stored = super_admin.app.state.store.get_entra_config()
    assert stored["clientSecret"] == CLIENT_SECRET


def test_entra_config_defaults_disabled(super_admin: TestClient) -> None:
    body = super_admin.get("/api/admin/entra").json()
    assert body == {
        "enabled": False,
        "tenantId": "",
        "clientId": "",
        "clientSecret": "",
        "hasClientSecret": False,
        "adminGroupId": "",
        "judgeGroupId": "",
        "studentGroupId": "",
        "requireGroupMembership": False,
    }


def test_entra_group_settings_round_trip(super_admin: TestClient) -> None:
    body = _enable_entra(
        super_admin,
        adminGroupId="grp-admin-1",
        judgeGroupId="grp-judge-1",
        studentGroupId="grp-student-1",
        requireGroupMembership=True,
    )
    assert body["adminGroupId"] == "grp-admin-1"
    assert body["judgeGroupId"] == "grp-judge-1"
    assert body["studentGroupId"] == "grp-student-1"
    assert body["requireGroupMembership"] is True
    fetched = super_admin.get("/api/admin/entra").json()
    assert fetched["adminGroupId"] == "grp-admin-1"
    assert fetched["requireGroupMembership"] is True


# ── Public status endpoint ──────────────────────────────────────────────────


def test_entra_status_public_and_reflects_config(client: TestClient, super_admin: TestClient) -> None:
    assert client.get("/api/auth/entra/status").json() == {"enabled": False}
    _enable_entra(super_admin)
    assert client.get("/api/auth/entra/status").json() == {"enabled": True}


# ── Login redirect ──────────────────────────────────────────────────────────


def test_entra_login_redirects_to_microsoft(super_admin: TestClient) -> None:
    _enable_entra(super_admin)
    response = super_admin.get("/api/auth/entra/login", follow_redirects=False)
    assert response.status_code == 307
    location = response.headers["location"]
    parsed = urlparse(location)
    assert f"{parsed.scheme}://{parsed.netloc}" == "https://login.microsoftonline.com"
    assert parsed.path == f"/{TENANT_ID}/oauth2/v2.0/authorize"
    params = parse_qs(parsed.query)
    assert params["client_id"] == [CLIENT_ID]
    assert params["response_type"] == ["code"]
    assert params["scope"] == ["openid profile email User.Read"]
    assert params["redirect_uri"] == ["http://testserver/api/auth/entra/callback"]
    assert params["state"] and len(params["state"][0]) >= 16


def test_entra_login_requires_enabled_config(super_admin: TestClient) -> None:
    response = super_admin.get("/api/auth/entra/login", follow_redirects=False)
    assert response.status_code == 404


# ── Callback ────────────────────────────────────────────────────────────────


def _start_login_and_get_state(client: TestClient) -> str:
    response = client.get("/api/auth/entra/login", follow_redirects=False)
    assert response.status_code == 307
    return parse_qs(urlparse(response.headers["location"]).query)["state"][0]


def test_entra_callback_creates_user_and_sets_session(super_admin: TestClient, fake_httpx: _FakeHttpx) -> None:
    _enable_entra(super_admin)
    state = _start_login_and_get_state(super_admin)
    response = super_admin.get(f"/api/auth/entra/callback?code=auth-code-1&state={state}", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "/"
    assert "tsa_session" in response.cookies or "tsa_session" in super_admin.cookies

    token_calls = [c for c in fake_httpx.calls if c["method"] == "POST"]
    assert len(token_calls) == 1
    assert token_calls[0]["url"] == f"https://login.microsoftonline.com/{TENANT_ID}/oauth2/v2.0/token"
    assert token_calls[0]["data"]["grant_type"] == "authorization_code"
    assert token_calls[0]["data"]["code"] == "auth-code-1"
    assert token_calls[0]["data"]["client_id"] == CLIENT_ID
    assert token_calls[0]["data"]["client_secret"] == CLIENT_SECRET

    profile_calls = [c for c in fake_httpx.calls if c["method"] == "GET"]
    assert len(profile_calls) == 1
    assert profile_calls[0]["url"] == "https://graph.microsoft.com/v1.0/me"
    assert profile_calls[0]["headers"]["Authorization"] == "Bearer tok-123"

    store = super_admin.app.state.store
    user = store.find_user_by_email("judge@contoso.org")
    assert user is not None
    assert user["name"] == "Judge Person"
    assert user["role"] == "COMPETITOR"
    assert len([u for u in store.list_users() if u["email"] == "judge@contoso.org"]) == 1


def test_entra_callback_existing_user_not_duplicated(super_admin: TestClient, fake_httpx: _FakeHttpx) -> None:
    _enable_entra(super_admin)
    fake_httpx.profile_response = _FakeResponse(200, {
        "mail": "admin@tsa.local",
        "userPrincipalName": "admin@tsa.local",
        "displayName": "Super Admin",
    })
    state = _start_login_and_get_state(super_admin)
    response = super_admin.get(f"/api/auth/entra/callback?code=auth-code-2&state={state}", follow_redirects=False)
    assert response.status_code == 307
    store = super_admin.app.state.store
    assert len([u for u in store.list_users() if u["email"] == "admin@tsa.local"]) == 1


def test_entra_callback_rejects_bad_state(super_admin: TestClient, fake_httpx: _FakeHttpx) -> None:
    _enable_entra(super_admin)
    _start_login_and_get_state(super_admin)
    response = super_admin.get("/api/auth/entra/callback?code=auth-code-3&state=tampered-state", follow_redirects=False)
    assert response.status_code == 400
    assert fake_httpx.calls == []


def test_entra_callback_token_failure_reports_error(super_admin: TestClient, fake_httpx: _FakeHttpx) -> None:
    _enable_entra(super_admin)
    fake_httpx.token_response = _FakeResponse(
        400, {"error": "invalid_grant", "error_description": "AADSTS7000215: Invalid client secret provided."}
    )
    state = _start_login_and_get_state(super_admin)
    response = super_admin.get(f"/api/auth/entra/callback?code=auth-code-4&state={state}", follow_redirects=False)
    assert response.status_code == 502
    assert "400" in response.json()["error"]
    # No Graph profile fetch after the token exchange failed.
    assert not [c for c in fake_httpx.calls if c["method"] == "GET"]


# ── Group-to-role mapping ───────────────────────────────────────────────────


GROUP_CONFIG = {
    "adminGroupId": "grp-admin-1",
    "judgeGroupId": "grp-judge-1",
    "studentGroupId": "grp-student-1",
}


def _seed_local_user(client: TestClient, email: str, role: str) -> None:
    """Insert a local (password) account directly into the store."""
    from tsa.auth import hash_password
    store = client.app.state.store
    store.save_user({
        "id": store.next_id("user"),
        "email": email,
        "passwordHash": hash_password("password"),
        "name": "Local User",
        "role": role,
        "stateId": None,
        "judgeRequested": False,
        "chapter": None,
    })


def test_entra_callback_admin_group_maps_to_admin_role(super_admin: TestClient, fake_httpx: _FakeHttpx) -> None:
    _enable_entra(super_admin, **GROUP_CONFIG)
    fake_httpx.member_response = _FakeResponse(200, {"value": [{"id": "grp-admin-1"}, {"id": "grp-other"}]})
    state = _start_login_and_get_state(super_admin)
    response = super_admin.get(f"/api/auth/entra/callback?code=auth-code-5&state={state}", follow_redirects=False)
    assert response.status_code == 307

    member_calls = [c for c in fake_httpx.calls if c["method"] == "GET" and "memberOf" in c["url"]]
    assert len(member_calls) == 1
    assert member_calls[0]["url"] == "https://graph.microsoft.com/v1.0/me/memberOf?$select=id"
    assert member_calls[0]["headers"]["Authorization"] == "Bearer tok-123"

    store = super_admin.app.state.store
    user = store.find_user_by_email("judge@contoso.org")
    assert user is not None
    assert user["role"] == "ADMIN"


def test_entra_callback_judge_group_maps_to_judge_role(super_admin: TestClient, fake_httpx: _FakeHttpx) -> None:
    _enable_entra(super_admin, **GROUP_CONFIG)
    fake_httpx.member_response = _FakeResponse(200, {"value": [{"id": "grp-judge-1"}]})
    state = _start_login_and_get_state(super_admin)
    response = super_admin.get(f"/api/auth/entra/callback?code=auth-code-6&state={state}", follow_redirects=False)
    assert response.status_code == 307
    store = super_admin.app.state.store
    user = store.find_user_by_email("judge@contoso.org")
    assert user is not None
    assert user["role"] == "JUDGE"


def test_entra_callback_student_group_maps_to_competitor_role(super_admin: TestClient, fake_httpx: _FakeHttpx) -> None:
    _enable_entra(super_admin, **GROUP_CONFIG)
    fake_httpx.member_response = _FakeResponse(200, {"value": [{"id": "grp-student-1"}]})
    state = _start_login_and_get_state(super_admin)
    response = super_admin.get(f"/api/auth/entra/callback?code=auth-code-7&state={state}", follow_redirects=False)
    assert response.status_code == 307
    store = super_admin.app.state.store
    user = store.find_user_by_email("judge@contoso.org")
    assert user is not None
    assert user["role"] == "COMPETITOR"


def test_entra_callback_links_existing_local_user_and_updates_role(super_admin: TestClient, fake_httpx: _FakeHttpx) -> None:
    _enable_entra(super_admin, **GROUP_CONFIG)
    _seed_local_user(super_admin, "judge@contoso.org", "COMPETITOR")
    fake_httpx.member_response = _FakeResponse(200, {"value": [{"id": "grp-judge-1"}]})
    state = _start_login_and_get_state(super_admin)
    response = super_admin.get(f"/api/auth/entra/callback?code=auth-code-8&state={state}", follow_redirects=False)
    assert response.status_code == 307
    store = super_admin.app.state.store
    matches = [u for u in store.list_users() if u["email"] == "judge@contoso.org"]
    assert len(matches) == 1
    assert matches[0]["role"] == "JUDGE"


def test_entra_callback_require_membership_denies_user_without_group(super_admin: TestClient, fake_httpx: _FakeHttpx) -> None:
    _enable_entra(super_admin, **GROUP_CONFIG, requireGroupMembership=True)
    fake_httpx.member_response = _FakeResponse(200, {"value": [{"id": "grp-unrelated"}]})
    state = _start_login_and_get_state(super_admin)
    response = super_admin.get(f"/api/auth/entra/callback?code=auth-code-9&state={state}", follow_redirects=False)
    assert response.status_code == 403
    store = super_admin.app.state.store
    assert store.find_user_by_email("judge@contoso.org") is None


def test_entra_callback_require_membership_allows_group_member(super_admin: TestClient, fake_httpx: _FakeHttpx) -> None:
    _enable_entra(super_admin, **GROUP_CONFIG, requireGroupMembership=True)
    fake_httpx.member_response = _FakeResponse(200, {"value": [{"id": "grp-student-1"}]})
    state = _start_login_and_get_state(super_admin)
    response = super_admin.get(f"/api/auth/entra/callback?code=auth-code-10&state={state}", follow_redirects=False)
    assert response.status_code == 307
    store = super_admin.app.state.store
    user = store.find_user_by_email("judge@contoso.org")
    assert user is not None
    assert user["role"] == "COMPETITOR"


def test_entra_callback_no_groups_configured_skips_membership_fetch(super_admin: TestClient, fake_httpx: _FakeHttpx) -> None:
    _enable_entra(super_admin)
    state = _start_login_and_get_state(super_admin)
    response = super_admin.get(f"/api/auth/entra/callback?code=auth-code-11&state={state}", follow_redirects=False)
    assert response.status_code == 307
    assert not [c for c in fake_httpx.calls if "memberOf" in c["url"]]
    store = super_admin.app.state.store
    user = store.find_user_by_email("judge@contoso.org")
    assert user is not None
    assert user["role"] == "COMPETITOR"


def test_entra_callback_membership_fetch_failure_reports_error(super_admin: TestClient, fake_httpx: _FakeHttpx) -> None:
    _enable_entra(super_admin, **GROUP_CONFIG)
    fake_httpx.member_response = _FakeResponse(403, {"error": {"code": "Authorization_RequestDenied"}})
    state = _start_login_and_get_state(super_admin)
    response = super_admin.get(f"/api/auth/entra/callback?code=auth-code-12&state={state}", follow_redirects=False)
    assert response.status_code == 502
    assert "403" in response.json()["error"]