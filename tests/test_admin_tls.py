from __future__ import annotations
import stat
from types import SimpleNamespace
from pathlib import Path
from typing import List

import pytest
from fastapi.testclient import TestClient

from tests.conftest import login_as
from tsa.routes.admin import _dns_credentials_path


class _FakeRun:
    """Records subprocess.run calls and replays a canned result."""

    def __init__(self, returncode: int = 0, stdout: str = "ok", stderr: str = "") -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr
        self.calls: List[list] = []

    def __call__(self, cmd, *args, **kwargs):
        self.calls.append(list(cmd))
        return SimpleNamespace(returncode=self.returncode, stdout=self.stdout, stderr=self.stderr)


@pytest.fixture
def super_admin(client: TestClient) -> TestClient:
    login_as(client, "admin@tsa.local", "password")
    return client


@pytest.fixture
def fake_run(monkeypatch: pytest.MonkeyPatch) -> _FakeRun:
    run = _FakeRun()
    monkeypatch.setattr("tsa.routes.admin.subprocess.run", run)
    monkeypatch.setattr("tsa.routes.admin._certbot_installed", lambda: True)
    return run


def test_get_tls_status_initial(super_admin: TestClient) -> None:
    response = super_admin.get("/api/admin/tls")
    assert response.status_code == 200
    body = response.json()
    assert body["domain"] == ""
    assert body["email"] == ""
    assert body["dnsProvider"] == "cloudflare"
    assert body["hasCredentials"] is False
    assert body["certExpiresAt"] is None
    assert body["autoRenewEnabled"] is False
    assert body["lastMessage"] == ""
    assert body["apiToken"] == ""


def test_setup_issues_cert_and_masks_token(super_admin: TestClient, fake_run: _FakeRun) -> None:
    response = super_admin.post(
        "/api/admin/tls/setup",
        json={
            "domain": "TSA.Example.Org",
            "email": "ops@example.org",
            "dnsProvider": "cloudflare",
            "apiToken": "cf-token-123",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["domain"] == "tsa.example.org"

    # certbot was invoked with the DNS-01 plugin and the requested domain.
    certonly_calls = [c for c in fake_run.calls if "certonly" in c]
    assert len(certonly_calls) == 1
    cmd = certonly_calls[0]
    assert cmd[:2] == ["certbot", "certonly"]
    assert "--non-interactive" in cmd
    assert "--agree-tos" in cmd
    assert "--dns-cloudflare" in cmd
    assert "-d" in cmd and cmd[cmd.index("-d") + 1] == "tsa.example.org"
    assert "--email" in cmd and cmd[cmd.index("--email") + 1] == "ops@example.org"
    cred_arg = cmd[cmd.index("--dns-cloudflare-credentials") + 1]

    # Credentials file exists with 0600 permissions and the raw token.
    cred_path = Path(cred_arg)
    assert cred_path.exists()
    assert stat.S_IMODE(cred_path.stat().st_mode) == 0o600
    assert "cf-token-123" in cred_path.read_text()

    # GET masks the token but reports the configured state.
    status = super_admin.get("/api/admin/tls").json()
    assert status["domain"] == "tsa.example.org"
    assert status["apiToken"] == "***"
    assert status["hasCredentials"] is True
    assert status["email"] == "ops@example.org"
    assert "Certificate issued" in status["lastMessage"]


def test_setup_without_email_registers_unsafely(super_admin: TestClient, fake_run: _FakeRun) -> None:
    response = super_admin.post(
        "/api/admin/tls/setup",
        json={"domain": "tsa.example.org", "dnsProvider": "cloudflare", "apiToken": "tok"},
    )
    assert response.status_code == 200
    certonly_calls = [c for c in fake_run.calls if "certonly" in c]
    assert "--register-unsafely-without-email" in certonly_calls[0]


def test_setup_rejects_bad_domain(super_admin: TestClient, fake_run: _FakeRun) -> None:
    response = super_admin.post(
        "/api/admin/tls/setup",
        json={"domain": "not a domain!", "apiToken": "tok"},
    )
    assert response.status_code == 400


def test_setup_preserves_masked_token(super_admin: TestClient, fake_run: _FakeRun) -> None:
    super_admin.post(
        "/api/admin/tls/setup",
        json={"domain": "tsa.example.org", "dnsProvider": "cloudflare", "apiToken": "cf-token-123"},
    )
    # Re-submit with the masked placeholder — the stored token must survive.
    response = super_admin.post(
        "/api/admin/tls/setup",
        json={"domain": "tsa.example.org", "dnsProvider": "cloudflare", "apiToken": "***"},
    )
    assert response.status_code == 200
    store = super_admin.app.state.store
    saved = store.get_tls_config()
    assert saved["apiToken"] == "cf-token-123"
    cred_path = _dns_credentials_path(store)
    assert cred_path.exists()
    assert "cf-token-123" in cred_path.read_text()


def test_setup_he_provider(super_admin: TestClient, fake_run: _FakeRun) -> None:
    response = super_admin.post(
        "/api/admin/tls/setup",
        json={
            "domain": "tsa.example.org",
            "dnsProvider": "he",
            "apiToken": "he-token-123",
        },
    )
    assert response.status_code == 200
    certonly_calls = [c for c in fake_run.calls if "certonly" in c]
    assert len(certonly_calls) == 1
    cmd = certonly_calls[0]
    assert "--dns-he" in cmd
    assert "--dns-he-credentials" in cmd
    cred_arg = cmd[cmd.index("--dns-he-credentials") + 1]

    cred_path = Path(cred_arg)
    assert cred_path.exists()
    assert stat.S_IMODE(cred_path.stat().st_mode) == 0o600
    assert "he-token-123" in cred_path.read_text()

    store = super_admin.app.state.store
    assert store.get_tls_config()["dnsProvider"] == "he"


def test_setup_godaddy_provider(super_admin: TestClient, fake_run: _FakeRun) -> None:
    response = super_admin.post(
        "/api/admin/tls/setup",
        json={
            "domain": "tsa.example.org",
            "dnsProvider": "godaddy",
            "apiToken": "gd-key-123",
        },
    )
    assert response.status_code == 200
    certonly_calls = [c for c in fake_run.calls if "certonly" in c]
    assert len(certonly_calls) == 1
    cmd = certonly_calls[0]
    assert "--dns-godaddy" in cmd
    assert "--dns-godaddy-credentials" in cmd
    cred_arg = cmd[cmd.index("--dns-godaddy-credentials") + 1]

    cred_path = Path(cred_arg)
    assert cred_path.exists()
    assert stat.S_IMODE(cred_path.stat().st_mode) == 0o600
    assert "gd-key-123" in cred_path.read_text()

    store = super_admin.app.state.store
    assert store.get_tls_config()["dnsProvider"] == "godaddy"


def test_setup_rejects_unknown_dns_provider(super_admin: TestClient, fake_run: _FakeRun) -> None:
    response = super_admin.post(
        "/api/admin/tls/setup",
        json={"domain": "tsa.example.org", "dnsProvider": "duckdns", "apiToken": "tok"},
    )
    # The app maps request-validation errors to 400 (see app.py validation_exception_handler).
    assert response.status_code == 400


def test_renew_runs_certbot_and_dry_run(super_admin: TestClient, fake_run: _FakeRun) -> None:
    response = super_admin.post("/api/admin/tls/renew", json={})
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["dryRun"] is False
    renew_calls = [c for c in fake_run.calls if "renew" in c]
    assert renew_calls and renew_calls[0][:3] == ["certbot", "renew", "--non-interactive"]
    assert "--dry-run" not in renew_calls[0]

    fake_run.calls.clear()
    dry = super_admin.post("/api/admin/tls/renew", json={"dryRun": True})
    assert dry.status_code == 200
    assert dry.json()["dryRun"] is True
    dry_calls = [c for c in fake_run.calls if "renew" in c]
    assert "--dry-run" in dry_calls[0]


def test_tls_endpoints_forbid_non_admin(client: TestClient) -> None:
    login_as(client, "admin@tsa.local", "password")
    created = client.post(
        "/api/admin/users",
        json={"email": "judge-tls@tsa.local", "name": "TLS Judge", "password": "password123", "role": "JUDGE"},
    )
    assert created.status_code == 201
    login_as(client, "judge-tls@tsa.local", "password123")

    assert client.get("/api/admin/tls").status_code == 403
    assert client.post("/api/admin/tls/setup", json={"domain": "tsa.example.org"}).status_code == 403
    assert client.post("/api/admin/tls/renew", json={}).status_code == 403