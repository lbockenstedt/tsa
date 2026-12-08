from __future__ import annotations
import os
from pathlib import Path
from typing import Generator
import pytest
from fastapi.testclient import TestClient
from tsa.app import create_app

@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[TestClient, None, None]:
    state_dir = tmp_path / "state"
    os.environ["TSA_STATE_DIR"] = str(state_dir)
    os.environ["SESSION_SECRET"] = "test-session-secret-at-least-32-chars"
    os.environ["SMTP_HOST"] = ""
    os.environ.pop("TSA_FERNET_KEY", None)
    os.environ.pop("AZURE_KEYVAULT_URL", None)
    os.environ.pop("OCI_VAULT_OCID", None)

    app = create_app(data_dir=tmp_path / "data", seed=True)
    yield TestClient(app)

def login_as(client: TestClient, email: str, password: str = "password") -> dict:
    response = client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200
    return response.json()
