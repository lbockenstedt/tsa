from __future__ import annotations
import os
from dataclasses import dataclass
from typing import Any

from tsa.security.cloud_vault import vault_from_env

def _env(key: str, default: str = "") -> str:
    val = os.environ.get(key)
    return val.strip() if val and val.strip() else default

def load_env_file(file_path: str) -> None:
    if os.path.exists(file_path):
        with open(file_path, 'r') as file:
            for line in file:
                line = line.strip()
                if line and not line.startswith('#'):
                    key, value = line.split('=', 1)
                    key = key.strip()
                    value = value.strip().strip('"').strip("'")
                    os.environ[key] = value

def load_env() -> None:
    load_env_file('.env')
    load_env_file('../.env')

@dataclass
class Settings:
    port: int
    host: str
    data_dir: str
    state_dir: str
    session_secret: str
    session_ttl_seconds: int
    cookie_secure: bool
    smtp_host: str
    smtp_port: int
    smtp_user: str
    smtp_pass: str
    smtp_from: str
    app_base_url: str
    vault_provider: str
    fernet_key_ref: str
    bootstrap_admin_password: str

def get_settings() -> Settings:
    load_env()
    vault = vault_from_env()
    settings = Settings(
        port=int(_env("PORT", _env("APP_PORT", "3001"))),
        host=_env("HOST", "0.0.0.0"),
        data_dir=_env("DATA_DIR", "./data"),
        state_dir=_env("TSA_STATE_DIR", _env("STATE_DIR", "/var/lib/tsa/state")),
        session_secret=_env("SESSION_SECRET", _env("JWT_SECRET", "dev-insecure-session-secret-change-me")),
        session_ttl_seconds=int(_env("SESSION_TTL_DAYS", "7")) * 86400,
        cookie_secure=_env("COOKIE_SECURE", "false").lower() == "true",
        smtp_host=_env("SMTP_HOST", ""),
        smtp_port=int(_env("SMTP_PORT", "587")),
        smtp_user=_env("SMTP_USER", ""),
        smtp_pass=_env("SMTP_PASS", ""),
        smtp_from=_env("SMTP_FROM", "TSA <no-reply@example.org>"),
        app_base_url=_env("APP_BASE_URL", "http://localhost:3001"),
        vault_provider=_env("TSA_VAULT_PROVIDER", "none"),
        fernet_key_ref=_env("TSA_FERNET_KEY", ""),
        bootstrap_admin_password=_env("TSA_ADMIN_PASSWORD", "password")
    )
    for attr in ['session_secret', 'smtp_pass', 'bootstrap_admin_password']:
        value = getattr(settings, attr)
        if value.startswith("kv:"):
            resolved_value = vault.resolve_ref(value)
            if resolved_value is not None:
                setattr(settings, attr, resolved_value)
    return settings
