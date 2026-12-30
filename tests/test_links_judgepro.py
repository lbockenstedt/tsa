"""Smoke tests for the JudgePro external-links config (public GET + admin PUT)."""
from __future__ import annotations

from fastapi.testclient import TestClient

from tests.conftest import login_as


def test_public_links_default_empty(client: TestClient) -> None:
    res = client.get("/api/public/links")
    assert res.status_code == 200
    assert res.json() == {"judgeProUrl": ""}


def test_admin_links_put_and_public_read(client: TestClient) -> None:
    login_as(client, "admin@tsa.local")
    res = client.put("/api/admin/links", json={"judgeProUrl": "https://judgepro.example.com"})
    assert res.status_code == 200
    assert res.json()["judgeProUrl"] == "https://judgepro.example.com"

    pub = client.get("/api/public/links")
    assert pub.status_code == 200
    assert pub.json()["judgeProUrl"] == "https://judgepro.example.com"

    # Clearing hides the link again.
    cleared = client.put("/api/admin/links", json={"judgeProUrl": ""})
    assert cleared.status_code == 200
    assert cleared.json()["judgeProUrl"] == ""


def test_admin_links_put_requires_admin(client: TestClient) -> None:
    res = client.put("/api/admin/links", json={"judgeProUrl": "https://evil.example.com"})
    assert res.status_code in (401, 403)