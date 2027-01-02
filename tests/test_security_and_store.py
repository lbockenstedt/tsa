from __future__ import annotations
import os
import re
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
        "/api/conferences",
        "/api/events",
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

    conference_data = {
        "stateId": state_id,
        "name": "Kansas State Conference",
        "level": "STATE",
        "startsAt": "2099-04-10T08:00:00Z",
        "endsAt": "2099-04-11T17:00:00Z"
    }
    response = client.post("/api/conferences", json=conference_data)
    assert response.status_code == 201
    conference_id = response.json()["id"]

    event_data = {
        "conferenceId": conference_id,
        "name": "Robotics",
        "eventType": "COMPETITION",
        "participationMode": "BOTH",
        "startsAt": "2099-04-10T09:00:00Z",
        "endsAt": "2099-04-10T12:00:00Z",
        "signupClosesAt": "2099-04-09T23:59:00Z",
        "timeSlots": [{"startsAt": "2099-04-10T09:00:00Z", "endsAt": "2099-04-10T10:00:00Z", "capacity": 4, "room": "Room 101"}],
    }
    response = client.post("/api/events", json=event_data)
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

def test_logo_static_mount(client: TestClient) -> None:
    response = client.get("/img/TSA_logo.png")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/png")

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

def test_updater_ls_remote_detects_new_commit(client: TestClient, monkeypatch) -> None:
    import tsa.services.updater as updater_mod

    calls = []

    def fake_git(args, cwd):
        calls.append(args)
        if args == ["rev-parse", "--abbrev-ref", "HEAD"]:
            return "main"
        if args == ["rev-parse", "HEAD"]:
            return "b" * 40
        if args == ["ls-remote", "origin", "refs/heads/main"]:
            return f"{'a' * 40}\trefs/heads/main"
        raise RuntimeError(f"unexpected git call: {args}")

    monkeypatch.setattr(updater_mod, "_git", fake_git)

    result = updater_mod.get_update_status(fetch=True)
    assert "fetch" not in [c[0] for c in calls], "fetch must never be called"
    assert result["updateAvailable"] is True
    assert result["remoteCommit"] == "a" * 40
    assert result["localCommit"] == "b" * 40
    assert result["checkError"] == ""

    login_as(client, "admin@tsa.local")
    monkeypatch.setattr(updater_mod, "_git", fake_git)
    response = client.get("/api/admin/update/status?fetch=true")
    assert response.status_code == 200
    data = response.json()
    assert data["updateAvailable"] is True
    assert data["remoteCommit"] == "a" * 40

def test_webui_static_files_served(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "TSA" in response.text

    response = client.get("/styles.css")
    assert response.status_code == 200
    assert "min-height: 100vh" in response.text

    response = client.get("/js/app.js")
    assert response.status_code == 200

def test_webui_es_module_imports_and_exports_valid(client: TestClient) -> None:
    webui_js_dir = Path("webui/js").resolve()
    for root, _, files in os.walk(webui_js_dir):
        for file in files:
            if file.endswith(".js"):
                file_path = (Path(root) / file).resolve()
                with open(file_path, "r") as f:
                    content = f.read()
                    import_statements = [line.strip() for line in content.splitlines() if line.strip().startswith("import")]
                    for import_statement in import_statements:
                        parts = import_statement.split("from")
                        if len(parts) != 2:
                            continue
                        imports, module_path = parts
                        module_path = module_path.strip().rstrip(";").strip("'\"")
                        if not (module_path.startswith("./") or module_path.startswith("../")):
                            continue
                        target_path = (file_path.parent / module_path).resolve()
                        assert target_path.is_file(), f"Imported module {module_path} does not exist in {file_path}"
                        assert str(target_path).startswith(str(webui_js_dir)), f"Imported module {module_path} escapes webui/js/ directory from {file_path}"
                        rel_url = target_path.relative_to(webui_js_dir).as_posix()
                        response = client.get(f"/js/{rel_url}")
                        assert response.status_code == 200, f"GET /js/{rel_url} failed"
                        assert "javascript" in response.headers["content-type"], f"GET /js/{rel_url} did not return javascript content-type"
                        with open(target_path, "r") as target_file:
                            target_content = target_file.read()
                            # Extract named imports from { ... }
                            brace_match = re.search(r"\{([^}]*)\}", imports)
                            if brace_match:
                                symbols = [s.strip().split(" as ")[0].strip() for s in brace_match.group(1).split(",") if s.strip()]
                            else:
                                # Default import (no braces) — skip symbol check
                                continue
                            for sym in symbols:
                                pattern = rf"^\s*export\s+(?:async\s+function|function|const|let|class)\s+{re.escape(sym)}\b"
                                assert re.search(pattern, target_content, re.M), f"Imported name {sym} not found in exports of {target_path}"

def test_sample_data_load_and_selective_purge(client: TestClient, tmp_path: Path) -> None:
    login_as(client, "admin@tsa.local")
    response = client.get("/api/admin/sample-data")
    assert response.status_code == 200
    sample_data = response.json()
    assert not sample_data["loaded"]

    response = client.get("/api/states")
    assert response.status_code == 200
    assert response.json() == []

    state_data = {"name": "Nebraska", "code": "NE"}
    response = client.post("/api/states", json=state_data)
    assert response.status_code == 201

    response = client.post("/api/admin/sample-data/load")
    assert response.status_code == 200
    sample_data = response.json()
    assert sample_data["loaded"]
    assert sample_data["counts"]["states"] == 2
    assert sample_data["counts"]["conferences"] == 4
    assert sample_data["counts"]["events"] == 6
    assert sample_data["counts"]["users"] == 9

    response = client.post("/api/admin/sample-data/load")
    assert response.status_code == 200
    sample_data = response.json()
    assert sample_data["alreadyLoaded"]

    response = client.get("/api/states")
    assert response.status_code == 200
    states = response.json()
    assert len(states) == 3
    assert any(state["name"] == "Nebraska" for state in states)
    assert any(state["name"] == "Kansas" for state in states)
    assert any(state["name"] == "Missouri" for state in states)

    response = client.get("/api/events?q=Graphics+Design&onlyOpenJudgeSlots=true")
    assert response.status_code == 200
    events = response.json()
    assert any(event["name"] == "Graphics Design" for event in events)

    data_dir = tmp_path / "data"
    for root, _, files in os.walk(data_dir):
        for file in files:
            if file.endswith(".json"):
                file_path = Path(root) / file
                with open(file_path, "rb") as f:
                    content = f.read()
                    assert content.startswith(b"TSA_ENC_V1:")

    response = client.post("/api/admin/sample-data/purge")
    assert response.status_code == 200
    sample_data = response.json()
    assert not sample_data["loaded"]

    response = client.get("/api/states")
    assert response.status_code == 200
    states = response.json()
    assert len(states) == 1
    assert states[0]["name"] == "Nebraska"

    response = client.get("/api/conferences")
    assert response.status_code == 200
    assert response.json() == []

    response = client.get("/api/events")
    assert response.status_code == 200
    assert response.json() == []

    login_as(client, "admin@tsa.local")

    with open("webui/js/app.js", "r") as f:
        content = f.read()
        assert "Encrypted At-Rest Storage" not in content
