from __future__ import annotations
import pytest
from fastapi.testclient import TestClient

from tests.conftest import login_as


def _register(client: TestClient, email: str, password: str = "password") -> dict:
    response = client.post(
        "/api/auth/register",
        json={"email": email, "password": password, "name": "Change Pw User"},
    )
    assert response.status_code == 201
    return response.json()


def test_change_password_success_and_login_with_new_password(client: TestClient) -> None:
    _register(client, "pwchange@tsa.local", "oldpassword")

    response = client.post(
        "/api/auth/change-password",
        json={"currentPassword": "oldpassword", "newPassword": "brandnewpw"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["message"] == "Password updated."

    # The old password no longer works; the new one does.
    assert client.post("/api/auth/login", json={"email": "pwchange@tsa.local", "password": "oldpassword"}).status_code == 401
    login_as(client, "pwchange@tsa.local", "brandnewpw")

    # The new hash is persisted in the store.
    store = client.app.state.store
    user = store.find_user_by_email("pwchange@tsa.local")
    from tsa.auth import verify_password
    assert verify_password("brandnewpw", user["passwordHash"])


def test_change_password_wrong_current_password(client: TestClient) -> None:
    _register(client, "pwwrong@tsa.local", "oldpassword")
    response = client.post(
        "/api/auth/change-password",
        json={"currentPassword": "not-the-password", "newPassword": "brandnewpw"},
    )
    assert response.status_code == 400


def test_change_password_short_new_password(client: TestClient) -> None:
    # The app maps pydantic validation errors to 400 globally (see app.py
    # validation_exception_handler), so min_length=6 rejects with 400, not 422.
    _register(client, "pwshort@tsa.local", "oldpassword")
    response = client.post(
        "/api/auth/change-password",
        json={"currentPassword": "oldpassword", "newPassword": "abc"},
    )
    assert response.status_code == 400
    assert "at least 6" in response.json()["error"]
    # The password was not changed.
    login_as(client, "pwshort@tsa.local", "oldpassword")


def test_change_password_unauthenticated(client: TestClient) -> None:
    response = client.post(
        "/api/auth/change-password",
        json={"currentPassword": "oldpassword", "newPassword": "brandnewpw"},
    )
    assert response.status_code == 401


def test_admin_reset_user_password_success_and_login(client: TestClient) -> None:
    target = _register(client, "pwtarget@tsa.local", "originalpw")
    login_as(client, "admin@tsa.local", "password")

    response = client.post(
        f"/api/admin/users/{target['id']}/password",
        json={"newPassword": "resetpassword"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["message"] == "User password updated."

    # The old password no longer works; the new one does.
    assert client.post("/api/auth/login", json={"email": "pwtarget@tsa.local", "password": "originalpw"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "pwtarget@tsa.local", "password": "resetpassword"}).status_code == 200

    # The new hash is persisted in the store.
    store = client.app.state.store
    user = store.find_user_by_email("pwtarget@tsa.local")
    from tsa.auth import verify_password
    assert verify_password("resetpassword", user["passwordHash"])


def test_admin_reset_user_password_short_password(client: TestClient) -> None:
    target = _register(client, "pwshorttarget@tsa.local", "originalpw")
    login_as(client, "admin@tsa.local", "password")
    response = client.post(
        f"/api/admin/users/{target['id']}/password",
        json={"newPassword": "abc"},
    )
    assert response.status_code == 400
    # The password was not changed.
    assert client.post("/api/auth/login", json={"email": "pwshorttarget@tsa.local", "password": "originalpw"}).status_code == 200


def test_admin_reset_user_password_non_admin_forbidden(client: TestClient) -> None:
    actor = _register(client, "pwactor@tsa.local", "password")
    target = _register(client, "pwtarget2@tsa.local", "originalpw")
    login_as(client, "pwactor@tsa.local", "password")

    response = client.post(
        f"/api/admin/users/{target['id']}/password",
        json={"newPassword": "resetpassword"},
    )
    assert response.status_code == 403
    # The target's password is unchanged.
    assert client.post("/api/auth/login", json={"email": "pwtarget2@tsa.local", "password": "originalpw"}).status_code == 200


def test_admin_reset_user_password_unknown_user(client: TestClient) -> None:
    login_as(client, "admin@tsa.local", "password")
    response = client.post(
        "/api/admin/users/999999/password",
        json={"newPassword": "resetpassword"},
    )
    assert response.status_code == 404