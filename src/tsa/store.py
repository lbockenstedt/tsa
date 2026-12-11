from __future__ import annotations
import os
import json
import fcntl
import shutil
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Union
from tsa.auth import hash_password
from tsa.security.crypto import FernetBox, load_fernet_box
from tsa.security.cloud_vault import CloudVault, vault_from_env
from tsa.config import get_settings

class JsonStore:
    def __init__(self, data_dir: Union[str, Path], fernet_box: FernetBox | None = None, vault: CloudVault | None = None):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        (self.data_dir / "users").mkdir(exist_ok=True)
        (self.data_dir / "states").mkdir(exist_ok=True)
        (self.data_dir / "events").mkdir(exist_ok=True)
        (self.data_dir / "sessions").mkdir(exist_ok=True)
        self.lock_file = self.data_dir / ".store.lock"
        self.lock_file.touch(exist_ok=True)
        self._rlock = threading.RLock()
        self._lock_depth = 0
        self.vault = vault or vault_from_env()
        self.crypto = fernet_box or load_fernet_box(self.data_dir, vault=self.vault)
        vault_config_path = self.data_dir / "vault_config.json"
        if vault_config_path.exists():
            saved_cfg = self._read_json(vault_config_path)
            self.vault = CloudVault(saved_cfg)

    def transaction(self):
        return _Transaction(self)

    def _read_json(self, path: Path, default: Any = None) -> Any:
        if path.exists():
            with open(path, "rb") as f:
                raw = f.read()
                return self.crypto.decrypt_json(raw)
        return default

    def _write_json(self, path: Path, data: Any) -> None:
        encrypted_data = self.crypto.encrypt_json(data)
        temp_path = path.with_suffix(".tmp")
        with open(temp_path, "wb") as f:
            f.write(encrypted_data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, path)
        os.chmod(path, 0o600)

    def next_id(self, kind: str) -> int:
        with self.transaction():
            counters_path = self.data_dir / "counters.json"
            counters = self._read_json(counters_path, {"state": 0, "event": 0, "session": 0, "slot": 0, "user": 0, "signup": 0, "assignment": 0, "score": 0, "result": 0, "organization": 0})
            counters[kind] = counters.get(kind, 0) + 1
            self._write_json(counters_path, counters)
            return counters[kind]

    def seed_if_empty(self) -> None:
        with self.transaction():
            users_path = self.data_dir / "users/super_admins.json"
            if not users_path.exists():
                settings = get_settings()
                bootstrap_password = settings.bootstrap_admin_password
                if bootstrap_password.startswith("kv:"):
                    vault_password_secret = bootstrap_password
                    bootstrap_password = self.vault.resolve_ref(bootstrap_password)
                else:
                    vault_password_secret = None
                super_admin = {
                    "id": self.next_id("user"),
                    "email": "admin@tsa.local",
                    "passwordHash": hash_password(bootstrap_password),
                    "name": "Super Admin",
                    "role": "ADMIN",
                    "stateId": None,
                    "judgeRequested": False,
                    "chapter": None,
                    "createdAt": utc_now_iso()
                }
                if vault_password_secret:
                    super_admin["vaultPasswordSecret"] = vault_password_secret
                self._write_json(users_path, [super_admin])

    def list_states(self) -> List[Dict[str, Any]]:
        states = []
        for state_file in (self.data_dir / "states").glob("state_*.json"):
            state = self._read_json(state_file)
            states.append(state)
        return sorted(states, key=lambda s: s["name"])

    def get_state(self, state_id: int) -> Optional[Dict[str, Any]]:
        state_file = self.data_dir / f"states/state_{state_id}.json"
        return self._read_json(state_file)

    def save_state(self, state: Dict[str, Any]) -> Dict[str, Any]:
        state_id = state.get("id")
        if not state_id:
            state_id = self.next_id("state")
            state["id"] = state_id
        state_file = self.data_dir / f"states/state_{state_id}.json"
        self._write_json(state_file, state)
        return state

    def delete_state(self, state_id: int) -> bool:
        state_file = self.data_dir / f"states/state_{state_id}.json"
        if not state_file.exists():
            return False
        state_file.unlink()
        shutil.rmtree(self.data_dir / f"events/state_{state_id}", ignore_errors=True)
        shutil.rmtree(self.data_dir / f"sessions/state_{state_id}", ignore_errors=True)
        (self.data_dir / f"users/state_{state_id}.json").unlink(missing_ok=True)
        return True

    def list_events(self, state_id: Optional[int] = None) -> List[Dict[str, Any]]:
        events = []
        if state_id is not None:
            event_dir = self.data_dir / f"events/state_{state_id}"
            if event_dir.exists():
                for event_file in event_dir.glob("event_*.json"):
                    event = self._read_json(event_file)
                    events.append(event)
        else:
            for event_dir in (self.data_dir / "events").glob("state_*"):
                for event_file in event_dir.glob("event_*.json"):
                    event = self._read_json(event_file)
                    events.append(event)
        return sorted(events, key=lambda e: e["startsAt"])

    def get_event(self, event_id: int) -> Optional[Dict[str, Any]]:
        for event_dir in (self.data_dir / "events").glob("state_*"):
            event_file = event_dir / f"event_{event_id}.json"
            if event_file.exists():
                return self._read_json(event_file)
        return None

    def save_event(self, event: Dict[str, Any]) -> Dict[str, Any]:
        event_id = event.get("id")
        state_id = event.get("stateId")
        if not event_id or not state_id:
            raise ValueError("Event must have 'id' and 'stateId'")
        event_file = self.data_dir / f"events/state_{state_id}/event_{event_id}.json"
        event_file.parent.mkdir(parents=True, exist_ok=True)
        self._write_json(event_file, event)
        return event

    def delete_event(self, event_id: int) -> bool:
        for event_dir in (self.data_dir / "events").glob("state_*"):
            event_file = event_dir / f"event_{event_id}.json"
            if event_file.exists():
                event_file.unlink()
                shutil.rmtree(self.data_dir / "sessions" / event_dir.name / f"event_{event_id}", ignore_errors=True)
                return True
        return False

    def list_organizations(self, state_id: Optional[int] = None) -> List[Dict[str, Any]]:
        orgs = self._read_json(self.data_dir / "organizations.json", [])
        if state_id is not None:
            orgs = [o for o in orgs if o.get("stateId") == state_id]
        return sorted(orgs, key=lambda o: str(o.get("name") or "").lower())

    def get_organization(self, org_id: int) -> Optional[Dict[str, Any]]:
        for org in self._read_json(self.data_dir / "organizations.json", []):
            if org.get("id") == org_id:
                return org
        return None

    def find_organization_by_token(self, token: str) -> Optional[Dict[str, Any]]:
        tok = (token or "").strip()
        if not tok:
            return None
        for org in self._read_json(self.data_dir / "organizations.json", []):
            candidate = str(org.get("token") or "")
            if candidate and candidate == tok:
                return org
        return None

    def save_organization(self, org: Dict[str, Any]) -> Dict[str, Any]:
        if "id" not in org:
            org["id"] = self.next_id("organization")
        orgs = self._read_json(self.data_dir / "organizations.json", [])
        orgs = [o for o in orgs if o.get("id") != org["id"]]
        orgs.append(org)
        self._write_json(self.data_dir / "organizations.json", orgs)
        return org

    def delete_organization(self, org_id: int) -> bool:
        orgs = self._read_json(self.data_dir / "organizations.json", [])
        new_orgs = [o for o in orgs if o.get("id") != org_id]
        if len(new_orgs) == len(orgs):
            return False
        self._write_json(self.data_dir / "organizations.json", new_orgs)
        return True

    def list_sessions(self, state_id: Optional[int] = None, event_id: Optional[int] = None) -> List[Dict[str, Any]]:
        sessions = []
        if state_id is not None and event_id is not None:
            session_dir = self.data_dir / f"sessions/state_{state_id}/event_{event_id}"
            if session_dir.exists():
                for session_file in session_dir.glob("session_*.json"):
                    session = self._read_json(session_file)
                    sessions.append(session)
        else:
            for session_dir in (self.data_dir / "sessions").glob("state_*/event_*"):
                for session_file in session_dir.glob("session_*.json"):
                    session = self._read_json(session_file)
                    sessions.append(session)
        return sorted(sessions, key=lambda s: s["startsAt"])

    def get_session(self, session_id: int) -> Optional[Dict[str, Any]]:
        for session_dir in (self.data_dir / "sessions").glob("state_*/event_*"):
            session_file = session_dir / f"session_{session_id}.json"
            if session_file.exists():
                return self._read_json(session_file)
        return None

    def save_session(self, session: Dict[str, Any]) -> Dict[str, Any]:
        session_id = session.get("id")
        state_id = session.get("stateId")
        event_id = session.get("eventId")
        if not session_id or not state_id or not event_id:
            raise ValueError("Session must have 'id', 'stateId', and 'eventId'")
        session_file = self.data_dir / f"sessions/state_{state_id}/event_{event_id}/session_{session_id}.json"
        session_file.parent.mkdir(parents=True, exist_ok=True)
        self._write_json(session_file, session)
        return session

    def delete_session(self, session_id: int) -> bool:
        for session_dir in (self.data_dir / "sessions").glob("state_*/event_*"):
            session_file = session_dir / f"session_{session_id}.json"
            if session_file.exists():
                session_file.unlink()
                return True
        return False

    def _user_bucket_path(self, user: Dict[str, Any]) -> Path:
        if user.get("stateId") is None and user.get("role") == "ADMIN":
            return self.data_dir / "users/super_admins.json"
        elif user.get("stateId") is None:
            return self.data_dir / "users/unassigned.json"
        else:
            return self.data_dir / f"users/state_{user['stateId']}.json"

    def list_users(self, state_id: Optional[int] = None, include_super_admins: bool = True) -> List[Dict[str, Any]]:
        users = []
        if include_super_admins:
            users.extend(self._read_json(self.data_dir / "users/super_admins.json", []))
        if state_id is not None:
            users.extend(self._read_json(self.data_dir / f"users/state_{state_id}.json", []))
        else:
            for user_file in sorted((self.data_dir / "users").glob("*.json")):
                if user_file.name == "super_admins.json":
                    continue
                users.extend(self._read_json(user_file, []))
        return users

    def get_user(self, user_id: int) -> Optional[Dict[str, Any]]:
        for user_file in (self.data_dir / "users").glob("*.json"):
            users = self._read_json(user_file, [])
            for user in users:
                if user["id"] == user_id:
                    return user
        return None

    def find_user_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        email_lower = email.lower()
        for user_file in (self.data_dir / "users").glob("*.json"):
            users = self._read_json(user_file, [])
            for user in users:
                if user["email"].lower() == email_lower:
                    return user
        return None

    def save_user(self, user: Dict[str, Any]) -> Dict[str, Any]:
        if "id" not in user:
            user["id"] = self.next_id("user")
        for user_file in (self.data_dir / "users").glob("*.json"):
            users = self._read_json(user_file, [])
            users = [u for u in users if u["id"] != user["id"]]
            if users:
                self._write_json(user_file, users)
        new_bucket_path = self._user_bucket_path(user)
        new_users = self._read_json(new_bucket_path, [])
        new_users.append(user)
        self._write_json(new_bucket_path, new_users)
        return user

    def delete_user(self, user_id: int) -> bool:
        for user_file in (self.data_dir / "users").glob("*.json"):
            users = self._read_json(user_file, [])
            for i, user in enumerate(users):
                if user["id"] == user_id:
                    del users[i]
                    self._write_json(user_file, users)
                    return True
        return False

    def get_admin_emails(self, state_id: Optional[int] = None) -> List[str]:
        emails = [u["email"] for u in self._read_json(self.data_dir / "users/super_admins.json", []) if u.get("email")]
        if state_id is not None:
            state_users = self._read_json(self.data_dir / f"users/state_{state_id}.json", [])
            for user in state_users:
                if user["role"] == "ADMIN" and user.get("email"):
                    emails.append(user["email"])
        return sorted(set(emails))

    def get_vault_config(self) -> dict:
        vault_config_path = self.data_dir / "vault_config.json"
        return self._read_json(vault_config_path, {"provider": "none", "azure": {}, "oci": {}})

    def save_vault_config(self, cfg: dict) -> dict:
        if cfg["provider"] not in ("none", "azure", "oci"):
            raise ValueError("Invalid vault provider specified.")
        self._write_json(self.data_dir / "vault_config.json", cfg)
        self.vault = CloudVault(cfg)
        return cfg

def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

class _Transaction:
    def __init__(self, store: JsonStore):
        self.store = store
        self.store._lock_depth += 1
        if self.store._lock_depth == 1:
            self.fd = open(self.store.lock_file, "r+")
            fcntl.flock(self.fd, fcntl.LOCK_EX)

    def __enter__(self):
        pass

    def __exit__(self, exc_type, exc_value, traceback):
        self.store._lock_depth -= 1
        if self.store._lock_depth == 0:
            fcntl.flock(self.fd, fcntl.LOCK_UN)
            self.fd.close()
