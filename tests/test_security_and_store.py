from __future__ import annotations
import os
from pathlib import Path
from typing import Any, Dict
import pytest
from fastapi.testclient import TestClient
from tsa.security.crypto import FernetBox, generate_fernet_key
from tsa.security.cloud_vault import CloudVault

def login_as(client, email, password="password"):
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()

def test_login_required_for_everything(client: TestClient) -> None:
    endpoints = [
        "/api/states",
        "/api/events",
        "/api/sessions",
        "/api/admin/users",
        "/api/admin/vault",
        "/api/admin/update/status",
    ]
    for endpoint in endpoints:
        response = client.get(endpoint)
        assert response.status_code == 401

    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True
    assert "bootId" in data and data["bootId"]

def test_no_preseeded_states_and_fernet_pii_encryption_on_disk(
    client: TestClient, tmp_path: Path
) -> None:
    login_as(client, "admin@tsa.local")
    response = client.get("/api/states")
    assert response.status_code == 200
    assert response.json() == []

    state_data = {"name": "Kansas", "code": "KS"}
    response = client.post("/api/states", json=state_data)
    assert response.status_code == 201
    state_id = response.json()["id"]

    event_data = {
        "stateId": state_id,
        "name": "Kansas State Event",
        "level": "STATE",
        "startsAt": "2099-04-10T08:00:00Z",
        "endsAt": "2099-04-11T17:00:00Z"
    }
    response = client.post("/api/events", json=event_data)
    assert response.status_code == 201
    event_id = response.json()["id"]

    session_data = {
        "eventId": event_id,
        "name": "Robotics",
        "sessionType": "COMPETITION",
        "participationMode": "BOTH",
        "startsAt": "2099-04-10T09:00:00Z",
        "endsAt": "2099-04-10T12:00:00Z",
        "signupClosesAt": "2099-04-09T23:59:00Z",
        "timeSlots": [{"startsAt": "2099-04-10T09:00:00Z", "endsAt": "2099-04-10T10:00:00Z", "capacity": 4, "room": "Room 101"}],
    }
    response = client.post("/api/sessions", json=session_data)
    assert response.status_code == 201

    data_dir = tmp_path / "data"
    for root, _, files in os.walk(data_dir):
        for file in files:
            if file.endswith(".json"):
                file_path = Path(root) / file
                with open(file_path, "rb") as f:
                    content = f.read()
                    assert content.startswith(b"TSA_ENC_V1:")
                    assert b"admin@tsa.local" not in content
                    assert b"Kansas" not in content
                    assert b"Robotics" not in content

def test_fernet_key_rotation() -> None:
    old_key = generate_fernet_key()
    new_key = generate_fernet_key()
    fernet_box = FernetBox(new_key, previous_keys=[old_key])

    original_data = {"key": "value"}
    encrypted = fernet_box.encrypt_json(original_data)
    decrypted = fernet_box.decrypt_json(encrypted)
    assert decrypted == original_data

def test_cloud_vault_dispatcher_and_config_exclusivity(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    login_as(client, "admin@tsa.local")
    response = client.get("/api/admin/vault")
    assert response.status_code == 200
    data = response.json()
    assert data["activeProvider"] == "none"
    assert data["encryptionActive"] is True

    azure_config = {
        "provider": "azure",
        "vault_url": "https://example.vault.azure.net",
        "tenant_id": "tenant-id",
        "client_id": "client-id",
        "client_secret": "client-secret",
    }
    response = client.put("/api/admin/vault", json=azure_config)
    assert response.status_code == 200

    response = client.get("/api/admin/vault")
    assert response.status_code == 200
    data = response.json()
    assert data["activeProvider"] == "azure"
    assert "client_secret" not in data

    vault = CloudVault(azure_config)
    assert vault.resolve_ref("literal") == "literal"
    assert CloudVault({"provider": "none"}).resolve_ref("kv:secret") is None

def test_super_admin_update_endpoints(client: TestClient) -> None:
    login_as(client, "admin@tsa.local")
    response = client.get("/api/admin/update/status")
    assert response.status_code == 200
    data = response.json()
    assert "branch" in data
    assert "localCommit" in data
    assert "watchdogActive" in data

    response = client.post("/api/admin/update/apply", json={"force": True})
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True

    response = client.post("/api/admin/update/check")
    assert response.status_code == 200
    data = response.json()
    assert "localCommit" in data
    assert "remoteCommit" in data
    assert "branch" in data
    assert "updateAvailable" in data

    # Assert that scripts include safe.directory
    scripts = [
        "scripts/install-tsa-watchdog.sh",
        "scripts/tsa-update-restart",
        "deploy/vm-setup.sh"
    ]
    for script in scripts:
        with open(script, "r") as f:
            content = f.read()
            assert "safe.directory" in content

    # Assert that webui/js/pages/admin.js compares .bootId strings
    with open("webui/js/pages/admin.js", "r") as f:
        content = f.read()
        assert ".bootId" in content
        assert "healthResponse" not in content

def test_webui_static_files_served(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "TSA" in response.text

    response = client.get("/styles.css")
    assert response.status_code == 200
    assert "min-height: 100vh" in response.text

    response = client.get("/js/app.js")
    assert response.status_code == 200
