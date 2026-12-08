from __future__ import annotations
import os
from dataclasses import dataclass
from typing import Any

from tsa.security.cloud_vault import vault_from_env

def load_env_file(file_path: str) -> None:
    if os.path.exists(file_path):
        with open(file_path, 'r') as file:
            for line in file:
                line = line.strip()
                if line and not line.startswith('#'):
                    key, value = line.split('=', 1)
                    key = key.strip()
                    value = value.strip().strip('"').strip("'")
                    os.environ.setdefault(key, value)

def load_env() -> None:
    load_env_file('.env')
    load_env_file('../.env')

@dataclass
class Settings:
    port: int = int(os.environ.setdefault('PORT', '3001'))
    host: str = os.environ.setdefault('HOST', '0.0.0.0')
    data_dir: str = os.environ.setdefault('DATA_DIR', './data')
    state_dir: str = os.environ.setdefault('TSA_STATE_DIR', '/var/lib/tsa/state')
    session_secret: str = os.environ.setdefault('SESSION_SECRET', os.environ.setdefault('JWT_SECRET', 'dev-insecure-session-secret-change-me'))
    session_ttl_seconds: int = int(os.environ.setdefault('SESSION_TTL_DAYS', '7')) * 86400
    cookie_secure: bool = os.environ.setdefault('COOKIE_SECURE', 'false').lower() == 'true'
    smtp_host: str = os.environ.setdefault('SMTP_HOST', '')
    smtp_port: int = int(os.environ.setdefault('SMTP_PORT', '587'))
    smtp_user: str = os.environ.setdefault('SMTP_USER', '')
    smtp_pass: str = os.environ.setdefault('SMTP_PASS', '')
    smtp_from: str = os.environ.setdefault('SMTP_FROM', 'TSA <no-reply@example.org>')
    app_base_url: str = os.environ.setdefault('APP_BASE_URL', 'http://localhost:3001')
    vault_provider: str = os.environ.setdefault('TSA_VAULT_PROVIDER', 'none')
    fernet_key_ref: str = os.environ.setdefault('TSA_FERNET_KEY', '')
    bootstrap_admin_password: str = os.environ.setdefault('TSA_ADMIN_PASSWORD', 'password')

def get_settings() -> Settings:
    load_env()
    vault = vault_from_env()
    settings = Settings()
    for attr in ['session_secret', 'smtp_pass', 'bootstrap_admin_password']:
        value = getattr(settings, attr)
        if value.startswith("kv:"):
            resolved_value = vault.resolve_ref(value)
            if resolved_value is not None:
                setattr(settings, attr, resolved_value)
    return settings
