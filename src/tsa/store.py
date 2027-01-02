from __future__ import annotations
import os
import json
import fcntl
import shutil
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union
from tsa.auth import hash_password
from tsa.security.crypto import FernetBox, load_fernet_box
from tsa.security.cloud_vault import CloudVault, vault_from_env
from tsa.config import get_settings

class JsonStore:
    MODULE_KEYS = ("membership", "registration", "cms", "rubricScore", "examCenter")

    def __init__(self, data_dir: Union[str, Path], fernet_box: FernetBox | None = None, vault: CloudVault | None = None):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        (self.data_dir / "users").mkdir(exist_ok=True)
        (self.data_dir / "states").mkdir(exist_ok=True)
        (self.data_dir / "conferences").mkdir(exist_ok=True)
        (self.data_dir / "events").mkdir(exist_ok=True)
        (self.data_dir / "documents" / "conferences").mkdir(parents=True, exist_ok=True)
        (self.data_dir / "documents" / "events").mkdir(parents=True, exist_ok=True)
        (self.data_dir / "documents" / "blobs").mkdir(parents=True, exist_ok=True)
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
            counters = self._read_json(counters_path, {"state": 0, "conference": 0, "event": 0, "slot": 0, "user": 0, "signup": 0, "assignment": 0, "score": 0, "result": 0, "organization": 0, "document": 0, "chapter": 0, "member": 0, "registration": 0, "rubric": 0, "submission": 0})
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
        conference_dir = self.data_dir / f"conferences/state_{state_id}"
        if conference_dir.exists():
            for ef in conference_dir.glob("conference_*.json"):
                try:
                    eid = int(ef.stem.split("_", 1)[1])
                    self._remove_doc_list_and_blobs(self._conference_docs_path(eid))
                except (IndexError, ValueError):
                    pass
        events_state_dir = self.data_dir / f"events/state_{state_id}"
        if events_state_dir.exists():
            for sf in events_state_dir.glob("conference_*/event_*.json"):
                try:
                    sid = int(sf.stem.split("_", 1)[1])
                    self._remove_doc_list_and_blobs(self._event_docs_path(sid))
                except (IndexError, ValueError):
                    pass
        self.delete_state_email_template(state_id)
        self.delete_state_email_rules(state_id)
        state_file.unlink()
        shutil.rmtree(conference_dir, ignore_errors=True)
        shutil.rmtree(events_state_dir, ignore_errors=True)
        (self.data_dir / f"users/state_{state_id}.json").unlink(missing_ok=True)
        return True

    def list_conferences(self, state_id: Optional[int] = None) -> List[Dict[str, Any]]:
        conferences = []
        if state_id is not None:
            conference_dir = self.data_dir / f"conferences/state_{state_id}"
            if conference_dir.exists():
                for conference_file in conference_dir.glob("conference_*.json"):
                    conference = self._read_json(conference_file)
                    conferences.append(conference)
        else:
            for conference_dir in (self.data_dir / "conferences").glob("state_*"):
                for conference_file in conference_dir.glob("conference_*.json"):
                    conference = self._read_json(conference_file)
                    conferences.append(conference)
        return sorted(conferences, key=lambda e: e["startsAt"])

    def get_conference(self, conference_id: int) -> Optional[Dict[str, Any]]:
        for conference_dir in (self.data_dir / "conferences").glob("state_*"):
            conference_file = conference_dir / f"conference_{conference_id}.json"
            if conference_file.exists():
                return self._read_json(conference_file)
        return None

    def save_conference(self, conference: Dict[str, Any]) -> Dict[str, Any]:
        conference_id = conference.get("id")
        state_id = conference.get("stateId")
        if not conference_id or not state_id:
            raise ValueError("Conference must have 'id' and 'stateId'")
        conference_file = self.data_dir / f"conferences/state_{state_id}/conference_{conference_id}.json"
        conference_file.parent.mkdir(parents=True, exist_ok=True)
        self._write_json(conference_file, conference)
        return conference

    def delete_conference(self, conference_id: int) -> bool:
        for conference_dir in (self.data_dir / "conferences").glob("state_*"):
            conference_file = conference_dir / f"conference_{conference_id}.json"
            if conference_file.exists():
                events_conference_dir = self.data_dir / "events" / conference_dir.name / f"conference_{conference_id}"
                if events_conference_dir.exists():
                    for sf in events_conference_dir.glob("event_*.json"):
                        try:
                            sid = int(sf.stem.split("_", 1)[1])
                            self._remove_doc_list_and_blobs(self._event_docs_path(sid))
                        except (IndexError, ValueError):
                            pass
                self._remove_doc_list_and_blobs(self._conference_docs_path(conference_id))
                self.delete_conference_email_rules(conference_id)
                conference_file.unlink()
                shutil.rmtree(events_conference_dir, ignore_errors=True)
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

    def list_events(self, state_id: Optional[int] = None, conference_id: Optional[int] = None) -> List[Dict[str, Any]]:
        events = []
        if state_id is not None and conference_id is not None:
            event_dir = self.data_dir / f"events/state_{state_id}/conference_{conference_id}"
            if event_dir.exists():
                for event_file in event_dir.glob("event_*.json"):
                    event = self._read_json(event_file)
                    events.append(event)
        else:
            for event_dir in (self.data_dir / "events").glob("state_*/conference_*"):
                for event_file in event_dir.glob("event_*.json"):
                    event = self._read_json(event_file)
                    events.append(event)
        return sorted(events, key=lambda s: s["startsAt"])

    def get_event(self, event_id: int) -> Optional[Dict[str, Any]]:
        for event_dir in (self.data_dir / "events").glob("state_*/conference_*"):
            event_file = event_dir / f"event_{event_id}.json"
            if event_file.exists():
                return self._read_json(event_file)
        return None

    def save_event(self, event: Dict[str, Any]) -> Dict[str, Any]:
        event_id = event.get("id")
        state_id = event.get("stateId")
        conference_id = event.get("conferenceId")
        if not event_id or not state_id or not conference_id:
            raise ValueError("Event must have 'id', 'stateId', and 'conferenceId'")
        event_file = self.data_dir / f"events/state_{state_id}/conference_{conference_id}/event_{event_id}.json"
        event_file.parent.mkdir(parents=True, exist_ok=True)
        self._write_json(event_file, event)
        return event

    def delete_event(self, event_id: int) -> bool:
        for event_dir in (self.data_dir / "events").glob("state_*/conference_*"):
            event_file = event_dir / f"event_{event_id}.json"
            if event_file.exists():
                self._remove_doc_list_and_blobs(self._event_docs_path(event_id))
                event_file.unlink()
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
        """Persist a user in their target state/role bucket atomically."""
        with self.transaction():
            if "id" not in user:
                user["id"] = self.next_id("user")
            for user_file in (self.data_dir / "users").glob("*.json"):
                users = self._read_json(user_file, [])
                filtered = [u for u in users if u["id"] != user["id"]]
                if len(filtered) != len(users):
                    self._write_json(user_file, filtered)
            new_bucket_path = self._user_bucket_path(user)
            new_users = self._read_json(new_bucket_path, [])
            new_users.append(user)
            self._write_json(new_bucket_path, new_users)
            return user

    def delete_user(self, user_id: int) -> bool:
        with self.transaction():
            deleted = False
            for user_file in (self.data_dir / "users").glob("*.json"):
                users = self._read_json(user_file, [])
                for i, user in enumerate(users):
                    if user["id"] == user_id:
                        del users[i]
                        self._write_json(user_file, users)
                        deleted = True
                        break
                if deleted:
                    break
            if deleted:
                for event in self.list_events():
                    signups = event.get("signups") or []
                    filtered = [s for s in signups if s.get("userId") != user_id]
                    if len(filtered) != len(signups):
                        event["signups"] = filtered
                        self.save_event(event)
            return deleted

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

    # ── Email Services Config (SMTP & IMAP) ───────────────────────────────

    def _default_email_config(self) -> Dict[str, Any]:
        return {
            "smtp": {
                "enabled": False,
                "host": "",
                "port": 587,
                "security": "starttls",
                "username": "",
                "password": "",
                "authType": "basic",
                "tenantId": "",
                "clientId": "",
                "clientSecret": "",
                "fromAddress": "TSA <no-reply@example.org>",
                "replyTo": "",
                "timeoutSeconds": 15,
            },
            "imap": {
                "enabled": False,
                "host": "",
                "port": 993,
                "security": "ssl",
                "username": "",
                "password": "",
                "authType": "basic",
                "tenantId": "",
                "clientId": "",
                "clientSecret": "",
                "mailbox": "INBOX",
                "pollIntervalSeconds": 300,
                "timeoutSeconds": 15,
            },
            "updatedAt": None,
            "updatedBy": None,
        }

    def get_email_config(self) -> Dict[str, Any]:
        """Return Fernet-decrypted SMTP and IMAP email service configuration."""
        defaults = self._default_email_config()
        saved = self._read_json(self.data_dir / "email_config.json", {})
        if not isinstance(saved, dict):
            return defaults
        smtp = {**defaults["smtp"], **(saved.get("smtp") if isinstance(saved.get("smtp"), dict) else {})}
        imap = {**defaults["imap"], **(saved.get("imap") if isinstance(saved.get("imap"), dict) else {})}
        return {
            "smtp": smtp,
            "imap": imap,
            "updatedAt": saved.get("updatedAt"),
            "updatedBy": saved.get("updatedBy"),
        }

    def save_email_config(self, cfg: Dict[str, Any], updated_by: str = "admin") -> Dict[str, Any]:
        """Persist SMTP and IMAP email service configuration encrypted at rest."""
        with self.transaction():
            defaults = self._default_email_config()
            smtp = {**defaults["smtp"], **(cfg.get("smtp") if isinstance(cfg.get("smtp"), dict) else {})}
            imap = {**defaults["imap"], **(cfg.get("imap") if isinstance(cfg.get("imap"), dict) else {})}
            payload = {
                "smtp": smtp,
                "imap": imap,
                "updatedAt": utc_now_iso(),
                "updatedBy": updated_by,
            }
            self._write_json(self.data_dir / "email_config.json", payload)
            return payload

    # ── TLS / Let's Encrypt (DNS-01) Config ────────────────────────────────

    def _default_tls_config(self) -> Dict[str, Any]:
        return {
            "domain": "",
            "email": "",
            "dnsProvider": "cloudflare",
            "apiToken": "",
            "lastMessage": "",
            "updatedAt": None,
            "updatedBy": None,
        }

    def get_tls_config(self) -> Dict[str, Any]:
        """Return the persisted DNS-01 TLS configuration (token unmasked; callers must mask)."""
        defaults = self._default_tls_config()
        saved = self._read_json(self.data_dir / "tls_config.json", {})
        if not isinstance(saved, dict):
            return defaults
        return {**defaults, **saved}

    def save_tls_config(self, cfg: Dict[str, Any], updated_by: str = "admin") -> Dict[str, Any]:
        """Persist the DNS-01 TLS configuration."""
        with self.transaction():
            payload = {**self.get_tls_config(), **(cfg or {})}
            payload["updatedAt"] = utc_now_iso()
            payload["updatedBy"] = updated_by
            self._write_json(self.data_dir / "tls_config.json", payload)
            return payload

    # ── Microsoft Entra ID (Azure AD) SSO Config ──────────────────────────

    def _default_entra_config(self) -> Dict[str, Any]:
        return {
            "enabled": False,
            "tenantId": "",
            "clientId": "",
            "clientSecret": "",
            "adminGroupId": "",
            "judgeGroupId": "",
            "studentGroupId": "",
            "requireGroupMembership": False,
            "updatedAt": None,
            "updatedBy": None,
        }

    def get_entra_config(self) -> Dict[str, Any]:
        """Return the persisted Entra ID SSO configuration (secret unmasked; callers must mask)."""
        defaults = self._default_entra_config()
        saved = self._read_json(self.data_dir / "entra_config.json", {})
        if not isinstance(saved, dict):
            return defaults
        return {**defaults, **saved}

    def save_entra_config(self, cfg: Dict[str, Any], updated_by: str = "admin") -> Dict[str, Any]:
        """Persist the Entra ID SSO configuration."""
        with self.transaction():
            payload = {**self.get_entra_config(), **(cfg or {})}
            payload["updatedAt"] = utc_now_iso()
            payload["updatedBy"] = updated_by
            self._write_json(self.data_dir / "entra_config.json", payload)
            return payload

    # ── Teams Live Chat Config ─────────────────────────────────────────────

    def _default_chat_config(self) -> Dict[str, Any]:
        return {
            "enabled": False,
            "teamId": "",
            "channelId": "",
            "webhookUrl": "",
            "retentionHours": 168,
            "updatedAt": None,
            "updatedBy": None,
        }

    def get_chat_config(self) -> Dict[str, Any]:
        """Return the persisted Teams Live Chat configuration."""
        defaults = self._default_chat_config()
        saved = self._read_json(self.data_dir / "chat_config.json", {})
        if not isinstance(saved, dict):
            return defaults
        return {**defaults, **saved}

    @staticmethod
    def _sanitize_retention_hours(value: Any) -> int:
        """Coerce a retention value to whole hours; 0 (or anything invalid) means never prune."""
        try:
            hours = int(value)
        except (TypeError, ValueError):
            return 0
        return hours if hours > 0 else 0

    def save_chat_config(self, cfg: Dict[str, Any], updated_by: str = "admin") -> Dict[str, Any]:
        """Persist the Teams Live Chat configuration."""
        with self.transaction():
            payload = {**self.get_chat_config(), **(cfg or {})}
            payload["retentionHours"] = self._sanitize_retention_hours(payload.get("retentionHours"))
            payload["updatedAt"] = utc_now_iso()
            payload["updatedBy"] = updated_by
            self._write_json(self.data_dir / "chat_config.json", payload)
            return payload

    # ── Chat Threads (in-app live support ↔ Teams bridge) ──────────────────

    @staticmethod
    def _parse_iso_timestamp(value: Any) -> Optional[datetime]:
        """Parse an ISO-8601 timestamp (trailing Z or offset); None when missing/unparseable."""
        if not isinstance(value, str) or not value.strip():
            return None
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed

    def _prune_expired_chat_messages(self, threads: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        """Drop messages older than the configured retention; returns (threads, changed).

        Retention of 0 (or less) disables pruning. Messages with a missing or
        unparseable createdAt are kept so age-unknown history is never deleted.
        """
        retention_hours = self._sanitize_retention_hours(self.get_chat_config().get("retentionHours", 168))
        if retention_hours <= 0:
            return threads, False
        cutoff = datetime.now(timezone.utc) - timedelta(hours=retention_hours)
        changed = False
        pruned: Dict[str, Any] = {}
        for user_id, messages in threads.items():
            if not isinstance(messages, list) or not messages:
                pruned[user_id] = messages
                continue
            kept: List[Dict[str, Any]] = []
            for message in messages:
                created = self._parse_iso_timestamp(message.get("createdAt")) if isinstance(message, dict) else None
                if created is not None and created < cutoff:
                    changed = True
                    continue
                kept.append(message)
            if kept or not messages:
                pruned[user_id] = kept
            else:
                changed = True  # every message in this thread expired
        return pruned, changed

    def _prune_chat_threads_file(self) -> Dict[str, Any]:
        """Prune expired chat messages on disk; returns the (possibly rewritten) threads map."""
        with self.transaction():
            threads_path = self.data_dir / "chat_threads.json"
            threads = self._read_json(threads_path, {})
            if not isinstance(threads, dict):
                return {}
            pruned, changed = self._prune_expired_chat_messages(threads)
            if changed:
                self._write_json(threads_path, pruned)
            return pruned

    def list_chat_messages(self, user_id: Union[int, str]) -> List[Dict[str, Any]]:
        """Return the persisted chat messages for one user (oldest first), pruned by retention."""
        threads = self._prune_chat_threads_file()
        messages = threads.get(str(user_id))
        return messages if isinstance(messages, list) else []

    def list_chat_threads(self) -> List[Dict[str, Any]]:
        """Return every user's live chat thread joined with user identity, newest activity first."""
        threads = self._prune_chat_threads_file()
        if not threads:
            return []
        users = {str(u["id"]): u for u in self.list_users(include_super_admins=True)}
        result: List[Dict[str, Any]] = []
        for user_id, messages in threads.items():
            if not isinstance(messages, list) or not messages:
                continue
            user = users.get(str(user_id), {})
            last = messages[-1] if isinstance(messages[-1], dict) else {}
            result.append({
                "userId": user_id,
                "userName": user.get("name") or f"User {user_id}",
                "userEmail": user.get("email") or "",
                "lastMessage": last.get("text") or "",
                "updatedAt": last.get("createdAt") or "",
                "messages": messages,
            })
        result.sort(key=lambda t: t["updatedAt"] or "", reverse=True)
        return result

    def add_chat_message(self, user_id: Union[int, str], sender: str, text: str,
                         teams_message_id: Optional[str] = None) -> Dict[str, Any]:
        """Append one message to a user's chat thread and return the stored message."""
        with self.transaction():
            threads_path = self.data_dir / "chat_threads.json"
            threads = self._read_json(threads_path, {})
            if not isinstance(threads, dict):
                threads = {}
            key = str(user_id)
            messages = threads.get(key)
            if not isinstance(messages, list):
                messages = []
            message = {
                "sender": sender,
                "text": text,
                "createdAt": utc_now_iso(),
                "teamsMessageId": teams_message_id,
            }
            messages.append(message)
            threads[key] = messages
            self._write_json(threads_path, threads)
            return message

    def update_chat_message_teams_id(self, user_id: Union[int, str], index: int,
                                     teams_message_id: str) -> bool:
        """Stamp the Teams message id onto a stored chat message; True when applied."""
        with self.transaction():
            threads_path = self.data_dir / "chat_threads.json"
            threads = self._read_json(threads_path, {})
            if not isinstance(threads, dict):
                return False
            messages = threads.get(str(user_id))
            if not isinstance(messages, list) or not (0 <= index < len(messages)):
                return False
            messages[index]["teamsMessageId"] = teams_message_id
            self._write_json(threads_path, threads)
            return True

    def set_chat_thread_meta(self, user_id: Union[int, str], conversation_id: str,
                             service_url: str) -> None:
        """Persist the Bot Framework conversation coordinates for one user's chat thread."""
        with self.transaction():
            meta_path = self.data_dir / "chat_thread_meta.json"
            meta = self._read_json(meta_path, {})
            if not isinstance(meta, dict):
                meta = {}
            meta[str(user_id)] = {
                "teamsConversationId": str(conversation_id or "").strip(),
                "teamsServiceUrl": str(service_url or "").strip(),
            }
            self._write_json(meta_path, meta)

    def get_chat_thread_meta(self, user_id: Union[int, str]) -> Dict[str, Any]:
        """Return the stored Bot Framework thread meta for one user ({} when absent)."""
        meta = self._read_json(self.data_dir / "chat_thread_meta.json", {})
        if not isinstance(meta, dict):
            return {}
        stored = meta.get(str(user_id))
        return stored if isinstance(stored, dict) else {}

    def purge_chat_messages(self) -> int:
        """Delete every user's chat messages and Bot Framework thread meta; returns the number of messages cleared."""
        with self.transaction():
            threads_path = self.data_dir / "chat_threads.json"
            threads = self._read_json(threads_path, {})
            cleared = 0
            if isinstance(threads, dict):
                cleared = sum(len(messages) for messages in threads.values()
                              if isinstance(messages, list))
            if cleared or threads_path.exists():
                self._write_json(threads_path, {})
            meta_path = self.data_dir / "chat_thread_meta.json"
            if meta_path.exists():
                self._write_json(meta_path, {})
            return cleared

    def clear_chat_messages(self, user_id: Union[int, str]) -> bool:
        """Delete one user's chat messages and Bot Framework thread meta; True when something was removed."""
        with self.transaction():
            cleared = False
            key = str(user_id)
            threads_path = self.data_dir / "chat_threads.json"
            threads = self._read_json(threads_path, {})
            if isinstance(threads, dict) and key in threads:
                threads.pop(key)
                self._write_json(threads_path, threads)
                cleared = True
            meta_path = self.data_dir / "chat_thread_meta.json"
            meta = self._read_json(meta_path, {})
            if isinstance(meta, dict) and key in meta:
                meta.pop(key)
                self._write_json(meta_path, meta)
                cleared = True
            return cleared

    # ── App Settings (public base URL used in emails) ─────────────────────

    def get_app_base_url(self) -> str:
        """Return the admin-configured public base URL for email links, falling back to env settings."""
        saved = self._read_json(self.data_dir / "app_config.json", {})
        if isinstance(saved, dict):
            url = str(saved.get("appBaseUrl") or "").strip()
            if url:
                return url
        return str(get_settings().app_base_url or "").strip()

    def save_app_base_url(self, url: str, updated_by: str = "admin") -> Dict[str, Any]:
        """Persist the public base URL used in emails; an empty value resets to the env default."""
        with self.transaction():
            payload = {
                "appBaseUrl": str(url or "").strip().rstrip("/"),
                "updatedAt": utc_now_iso(),
                "updatedBy": updated_by,
            }
            self._write_json(self.data_dir / "app_config.json", payload)
            return payload

    # ── Email Templates & Built-in Judge Signup Rule Sync ─────────────────

    def _sync_legacy_template_from_rule(self, rule: Dict[str, Any]) -> None:
        """Keep email_templates.json mirrored when a built-in judge_signup_* rule changes."""
        sys_key = str(rule.get("systemKey") or "")
        if not sys_key.startswith("judge_signup_"):
            return
        data = self.get_email_templates()
        entry = {
            "judgeSignupSubject": rule.get("subject", ""),
            "judgeSignupBody": rule.get("body", ""),
            "updatedAt": rule.get("updatedAt") or utc_now_iso(),
            "updatedBy": rule.get("updatedBy") or "admin",
        }
        if sys_key == "judge_signup_global":
            data["global"] = entry
        elif sys_key.startswith("judge_signup_state_"):
            state_key = sys_key.split("judge_signup_state_", 1)[1]
            data.setdefault("states", {})[state_key] = entry
        self._write_json(self.data_dir / "email_templates.json", data)

    def ensure_default_judge_signup_rule(self) -> Dict[str, Any]:
        """Ensure built-in Judge Signup Confirmation rule(s) exist in email_rules.json."""
        from tsa.services.notifications import DEFAULT_JUDGE_SIGNUP_BODY, DEFAULT_JUDGE_SIGNUP_SUBJECT

        rules = self._read_json(self.data_dir / "email_rules.json", [])
        if not isinstance(rules, list):
            rules = []
        templates = self.get_email_templates()
        states_map = templates.get("states", {}) or {}
        has_global = any(r.get("systemKey") == "judge_signup_global" for r in rules)
        missing_states = [
            sk for sk in states_map
            if not any(r.get("systemKey") == f"judge_signup_state_{sk}" for r in rules)
        ]
        sys_keys = ["new_user_password", "judge_removed", "user_unregistered"]
        missing_sys = [sk for sk in sys_keys if not any(r.get("systemKey") == sk for r in rules)]
        if has_global and not missing_states and not missing_sys:
            return next(r for r in rules if r.get("systemKey") == "judge_signup_global")

        with self.transaction():
            rules = self._read_json(self.data_dir / "email_rules.json", [])
            if not isinstance(rules, list):
                rules = []
            now_iso = utc_now_iso()
            global_tpl = templates.get("global", {}) or {}
            global_rule = next((r for r in rules if r.get("systemKey") == "judge_signup_global"), None)
            if global_rule is None:
                global_rule = {
                    "id": self.next_id("email_rule"),
                    "systemKey": "judge_signup_global",
                    "name": "Judge Signup Confirmation (Global Default)",
                    "enabled": True,
                    "scope": "GLOBAL",
                    "stateId": None,
                    "conferenceId": None,
                    "recipientRoles": ["JUDGE"],
                    "recipientScope": "CONFERENCE_SIGNUPS",
                    "triggerType": "ON_SIGNUP",
                    "offsetValue": None,
                    "offsetUnit": None,
                    "offsetDirection": None,
                    "referencePoint": None,
                    "scheduledAt": None,
                    "subject": str(global_tpl.get("judgeSignupSubject") or "").strip() or DEFAULT_JUDGE_SIGNUP_SUBJECT,
                    "body": str(global_tpl.get("judgeSignupBody") or "").strip() or DEFAULT_JUDGE_SIGNUP_BODY,
                    "createdAt": now_iso,
                    "updatedAt": global_tpl.get("updatedAt") or now_iso,
                    "updatedBy": global_tpl.get("updatedBy") or "system",
                }
                rules.append(global_rule)
            for sk, rname, rtrig, rroles, rsubj, rbody in [
                (
                    "new_user_password",
                    "New User Temporary Password",
                    "ON_NEW_USER_PASSWORD",
                    ["JUDGE", "COMPETITOR", "ADMIN"],
                    "Your TSA Account Temporary Password",
                    "Hello {{name}},\n\nAn account has been created for you at {{base_url}}.\nEmail: {{email}}\nTemporary Password: {{password}}\n\nYou will be required to change this password when you first log in.\n",
                ),
                (
                    "judge_removed",
                    "Judge Removed from Conference",
                    "ON_JUDGE_REMOVED",
                    ["JUDGE"],
                    "Removed from {{event_name}} ({{conference_name}})",
                    "Hello {{name}},\n\nAn administrator has removed you as a judge from {{event_name}} ({{conference_name}}).\nIf you have questions, please contact your conference administrator.\n",
                ),
                (
                    "user_unregistered",
                    "User Unregistered from Conference",
                    "ON_UNREGISTER",
                    ["JUDGE", "COMPETITOR"],
                    "Unregistered from {{event_name}} ({{conference_name}})",
                    "Hello {{name}},\n\nYou have been unregistered from {{event_name}} ({{conference_name}}).\nIf this was a mistake, you can sign up again at {{base_url}}.\n",
                ),
            ]:
                if not any(r.get("systemKey") == sk for r in rules):
                    rules.append({
                        "id": self.next_id("email_rule"),
                        "systemKey": sk,
                        "name": rname,
                        "enabled": True,
                        "scope": "GLOBAL",
                        "stateId": None,
                        "conferenceId": None,
                        "recipientRoles": rroles,
                        "recipientScope": "CONFERENCE_SIGNUPS",
                        "triggerType": rtrig,
                        "offsetValue": None,
                        "offsetUnit": None,
                        "offsetDirection": None,
                        "referencePoint": None,
                        "scheduledAt": None,
                        "subject": rsubj,
                        "body": rbody,
                        "createdAt": now_iso,
                        "updatedAt": now_iso,
                        "updatedBy": "system",
                    })

            for sk, st_tpl in states_map.items():
                sys_key = f"judge_signup_state_{sk}"
                if any(r.get("systemKey") == sys_key for r in rules):
                    continue
                try:
                    st_id_int: Optional[int] = int(sk)
                except ValueError:
                    continue
                rules.append({
                    "id": self.next_id("email_rule"),
                    "systemKey": sys_key,
                    "name": "Judge Signup Confirmation (State Override)",
                    "enabled": True,
                    "scope": "STATE",
                    "stateId": st_id_int,
                    "conferenceId": None,
                    "recipientRoles": ["JUDGE"],
                    "recipientScope": "CONFERENCE_SIGNUPS",
                    "triggerType": "ON_SIGNUP",
                    "offsetValue": None,
                    "offsetUnit": None,
                    "offsetDirection": None,
                    "referencePoint": None,
                    "scheduledAt": None,
                    "subject": str(st_tpl.get("judgeSignupSubject") or "").strip() or global_rule["subject"],
                    "body": str(st_tpl.get("judgeSignupBody") or "").strip() or global_rule["body"],
                    "createdAt": now_iso,
                    "updatedAt": st_tpl.get("updatedAt") or now_iso,
                    "updatedBy": st_tpl.get("updatedBy") or "system",
                })
            self._write_json(self.data_dir / "email_rules.json", rules)
            return global_rule

    def get_email_templates(self) -> Dict[str, Any]:
        """Return persisted email template configuration (global and per-state)."""
        data = self._read_json(self.data_dir / "email_templates.json", {"global": {}, "states": {}, "systemTemplates": {}})
        if not isinstance(data, dict):
            return {"global": {}, "states": {}, "systemTemplates": {}}
        return {
            "global": data.get("global") if isinstance(data.get("global"), dict) else {},
            "states": data.get("states") if isinstance(data.get("states"), dict) else {},
            "systemTemplates": data.get("systemTemplates") if isinstance(data.get("systemTemplates"), dict) else {},
        }

    def get_system_email_templates(self) -> Dict[str, Any]:
        """Return persisted system email templates (e.g. newUserPassword, judgeRemoved)."""
        return self.get_email_templates().get("systemTemplates", {})

    def save_system_email_template(self, template_key: str, subject: str, body: str, updated_by: str) -> Dict[str, Any]:
        """Persist a system email template override."""
        with self.transaction():
            data = self.get_email_templates()
            sys_tpls = data.get("systemTemplates") if isinstance(data.get("systemTemplates"), dict) else {}
            entry = {
                "subject": subject,
                "body": body,
                "updatedAt": utc_now_iso(),
                "updatedBy": updated_by,
            }
            sys_tpls[template_key] = entry
            data["systemTemplates"] = sys_tpls
            self._write_json(self.data_dir / "email_templates.json", data)
            return entry

    def save_global_email_template(self, subject: str, body: str, updated_by: str) -> Dict[str, Any]:
        """Persist the global default judge signup email template and sync its automation rule."""
        with self.transaction():
            data = self.get_email_templates()
            entry = {
                "judgeSignupSubject": subject,
                "judgeSignupBody": body,
                "updatedAt": utc_now_iso(),
                "updatedBy": updated_by,
            }
            data["global"] = entry
            self._write_json(self.data_dir / "email_templates.json", data)
            global_rule = self.ensure_default_judge_signup_rule()
            global_rule["subject"] = subject
            global_rule["body"] = body
            global_rule["updatedBy"] = updated_by
            self.save_email_rule(global_rule)
            return entry

    def save_state_email_template(self, state_id: int, subject: str, body: str, updated_by: str) -> Dict[str, Any]:
        """Persist a per-state judge signup email template override and sync its automation rule."""
        with self.transaction():
            data = self.get_email_templates()
            entry = {
                "judgeSignupSubject": subject,
                "judgeSignupBody": body,
                "updatedAt": utc_now_iso(),
                "updatedBy": updated_by,
            }
            data.setdefault("states", {})[str(state_id)] = entry
            self._write_json(self.data_dir / "email_templates.json", data)
            self.ensure_default_judge_signup_rule()
            sys_key = f"judge_signup_state_{state_id}"
            existing = next((r for r in self._read_json(self.data_dir / "email_rules.json", []) if r.get("systemKey") == sys_key), None)
            rule_payload = dict(existing) if existing else {
                "systemKey": sys_key,
                "name": "Judge Signup Confirmation (State Override)",
                "enabled": True,
                "scope": "STATE",
                "stateId": state_id,
                "conferenceId": None,
                "recipientRoles": ["JUDGE"],
                "recipientScope": "CONFERENCE_SIGNUPS",
                "triggerType": "ON_SIGNUP",
                "offsetValue": None,
                "offsetUnit": None,
                "offsetDirection": None,
                "referencePoint": None,
                "scheduledAt": None,
            }
            rule_payload["subject"] = subject
            rule_payload["body"] = body
            rule_payload["updatedBy"] = updated_by
            self.save_email_rule(rule_payload)
            return entry

    def delete_state_email_template(self, state_id: int) -> bool:
        """Remove a state-level email template override and its synced automation rule."""
        with self.transaction():
            data = self.get_email_templates()
            states_map = data.get("states", {})
            key = str(state_id)
            existed = key in states_map
            if existed:
                del states_map[key]
                data["states"] = states_map
                self._write_json(self.data_dir / "email_templates.json", data)
            sys_key = f"judge_signup_state_{state_id}"
            rules = self._read_json(self.data_dir / "email_rules.json", [])
            if isinstance(rules, list):
                filtered = [r for r in rules if r.get("systemKey") != sys_key]
                if len(filtered) != len(rules):
                    self._write_json(self.data_dir / "email_rules.json", filtered)
                    existed = True
            return existed

    # ── Scheduled & Conference Email Rules / Deliveries ────────────────────────

    def list_email_rules(
        self,
        state_id: Optional[int] = None,
        conference_id: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Return persisted email automation rules, optionally filtered by stateId/conferenceId."""
        self.ensure_default_judge_signup_rule()
        rules = self._read_json(self.data_dir / "email_rules.json", [])
        if not isinstance(rules, list):
            return []
        if state_id is not None:
            rules = [r for r in rules if r.get("stateId") == state_id]
        if conference_id is not None:
            rules = [r for r in rules if r.get("conferenceId") == conference_id]
        return sorted(rules, key=lambda r: int(r.get("id") or 0))

    def get_email_rule(self, rule_id: int) -> Optional[Dict[str, Any]]:
        """Return a single email automation rule by ID."""
        for rule in self.list_email_rules():
            if rule.get("id") == rule_id:
                return rule
        return None

    def save_email_rule(self, rule: Dict[str, Any]) -> Dict[str, Any]:
        """Create or update an email automation rule encrypted at rest."""
        with self.transaction():
            rules = self._read_json(self.data_dir / "email_rules.json", [])
            if not isinstance(rules, list):
                rules = []
            now_iso = utc_now_iso()
            entry = dict(rule)
            if not entry.get("id"):
                entry["id"] = self.next_id("email_rule")
                entry.setdefault("createdAt", now_iso)
            else:
                existing = next((r for r in rules if r.get("id") == entry["id"]), None)
                entry.setdefault("createdAt", existing.get("createdAt", now_iso) if existing else now_iso)
            entry["updatedAt"] = now_iso
            rules = [r for r in rules if r.get("id") != entry["id"]]
            rules.append(entry)
            self._write_json(self.data_dir / "email_rules.json", rules)
            self._sync_legacy_template_from_rule(entry)
            return entry

    def delete_email_rule(self, rule_id: int) -> bool:
        """Delete an email automation rule by ID."""
        with self.transaction():
            rules = self._read_json(self.data_dir / "email_rules.json", [])
            if not isinstance(rules, list):
                return False
            target = next((r for r in rules if r.get("id") == rule_id), None)
            if target is None:
                return False
            filtered = [r for r in rules if r.get("id") != rule_id]
            self._write_json(self.data_dir / "email_rules.json", filtered)
            sys_key = str(target.get("systemKey") or "")
            if sys_key.startswith("judge_signup_state_"):
                state_key = sys_key.split("judge_signup_state_", 1)[1]
                data = self.get_email_templates()
                states_map = data.get("states", {})
                if state_key in states_map:
                    del states_map[state_key]
                    data["states"] = states_map
                    self._write_json(self.data_dir / "email_templates.json", data)
            return True

    def delete_state_email_rules(self, state_id: int) -> int:
        """Remove all STATE/CONFERENCE email rules belonging to a deleted state."""
        with self.transaction():
            rules = self._read_json(self.data_dir / "email_rules.json", [])
            if not isinstance(rules, list):
                return 0
            filtered = [r for r in rules if r.get("stateId") != state_id]
            removed = len(rules) - len(filtered)
            if removed:
                self._write_json(self.data_dir / "email_rules.json", filtered)
            return removed

    def delete_conference_email_rules(self, conference_id: int) -> int:
        """Remove all CONFERENCE-scoped email rules belonging to a deleted conference."""
        with self.transaction():
            rules = self._read_json(self.data_dir / "email_rules.json", [])
            if not isinstance(rules, list):
                return 0
            filtered = [r for r in rules if not (r.get("scope") == "CONFERENCE" and r.get("conferenceId") == conference_id)]
            removed = len(rules) - len(filtered)
            if removed:
                self._write_json(self.data_dir / "email_rules.json", filtered)
            return removed

    def list_email_deliveries(
        self,
        rule_id: Optional[int] = None,
        state_id: Optional[int] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        """Return recent email automation delivery entries (newest first)."""
        items = self._read_json(self.data_dir / "email_deliveries.json", [])
        if not isinstance(items, list):
            return []
        if rule_id is not None:
            items = [d for d in items if d.get("ruleId") == rule_id]
        if state_id is not None:
            items = [d for d in items if d.get("stateId") == state_id]
        return list(reversed(items))[:limit]

    def has_email_delivery(self, dedupe_key: str) -> bool:
        """Return True if an automated delivery with dedupe_key was already recorded."""
        items = self._read_json(self.data_dir / "email_deliveries.json", [])
        if not isinstance(items, list):
            return False
        return any(d.get("dedupeKey") == dedupe_key for d in items)

    def record_email_delivery(self, entry: Dict[str, Any]) -> Dict[str, Any]:
        """Record a sent automated email delivery (capped at 2000 newest entries)."""
        with self.transaction():
            items = self._read_json(self.data_dir / "email_deliveries.json", [])
            if not isinstance(items, list):
                items = []
            record = dict(entry)
            if not record.get("id"):
                record["id"] = self.next_id("email_delivery")
            record.setdefault("sentAt", utc_now_iso())
            items.append(record)
            if len(items) > 2000:
                items = items[-2000:]
            self._write_json(self.data_dir / "email_deliveries.json", items)
            return record

    # ── Conference & Event Document Repository ───────────────────────────────

    def _conference_docs_path(self, conference_id: int) -> Path:
        return self.data_dir / f"documents/conferences/conference_{conference_id}.json"

    def _event_docs_path(self, event_id: int) -> Path:
        return self.data_dir / f"documents/events/event_{event_id}.json"

    def _doc_blob_path(self, doc_id: int) -> Path:
        return self.data_dir / f"documents/blobs/doc_{doc_id}.enc"

    def _write_encrypted_blob(self, path: Path, raw_bytes: bytes) -> None:
        encrypted = self.crypto.encrypt_bytes(raw_bytes)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = path.with_suffix(".tmp")
        with open(temp_path, "wb") as f:
            f.write(encrypted)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, path)
        os.chmod(path, 0o600)

    def _remove_doc_list_and_blobs(self, meta_path: Path) -> None:
        if not meta_path.exists():
            return
        docs = self._read_json(meta_path, [])
        for d in docs or []:
            doc_id = d.get("id")
            if doc_id is not None:
                self._doc_blob_path(int(doc_id)).unlink(missing_ok=True)
        meta_path.unlink(missing_ok=True)

    def list_conference_documents(self, conference_id: int) -> List[Dict[str, Any]]:
        """List metadata entries for documents attached to a conference/conference."""
        docs = self._read_json(self._conference_docs_path(conference_id), [])
        return sorted(docs, key=lambda d: d.get("createdAt", ""), reverse=True)

    def list_event_documents(self, event_id: int) -> List[Dict[str, Any]]:
        """List metadata entries for documents attached to an individual conference/event."""
        docs = self._read_json(self._event_docs_path(event_id), [])
        return sorted(docs, key=lambda d: d.get("createdAt", ""), reverse=True)

    def list_all_documents(self) -> List[Dict[str, Any]]:
        """List metadata entries for every document across conference and event repositories."""
        docs: List[Dict[str, Any]] = []
        for folder in ("documents/conferences", "documents/events"):
            for meta_file in (self.data_dir / folder).glob("*.json"):
                docs.extend(self._read_json(meta_file, []))
        return sorted(docs, key=lambda d: d.get("createdAt", ""), reverse=True)

    def list_documents_by_repo(self, repo: str) -> List[Dict[str, Any]]:
        """List metadata entries tagged for one document repository (e.g. 'SEARCH_CONFERENCES').

        Legacy records without a repo tag default to 'GENERAL'.
        """
        return [d for d in self.list_all_documents() if (d.get("repo") or "GENERAL") == repo]

    def get_document(self, doc_id: int) -> Optional[Dict[str, Any]]:
        """Locate a document metadata entry by ID across conference and event repositories."""
        for folder in ("documents/conferences", "documents/events"):
            for meta_file in (self.data_dir / folder).glob("*.json"):
                docs = self._read_json(meta_file, [])
                for d in docs:
                    if d.get("id") == doc_id:
                        return d
        return None

    def save_document(self, doc: Dict[str, Any], raw_bytes: bytes | None = None) -> Dict[str, Any]:
        """Save document metadata and optionally write its Fernet-encrypted binary blob."""
        with self.transaction():
            if not doc.get("id"):
                doc["id"] = self.next_id("document")
            doc.setdefault("visibility", "PUBLIC")
            doc.setdefault("repo", "GENERAL")
            doc_id = int(doc["id"])
            if raw_bytes is not None:
                self._write_encrypted_blob(self._doc_blob_path(doc_id), raw_bytes)
            scope = doc.get("scope")
            if scope == "CONFERENCE":
                meta_path = self._conference_docs_path(int(doc["conferenceId"]))
            elif scope == "EVENT":
                meta_path = self._event_docs_path(int(doc["eventId"]))
            elif scope == "GLOBAL":
                meta_path = self.data_dir / "documents" / "global.json"
            else:
                raise ValueError("Document scope must be 'CONFERENCE', 'EVENT', or 'GLOBAL'")
            meta_path.parent.mkdir(parents=True, exist_ok=True)
            docs = self._read_json(meta_path, [])
            docs = [d for d in docs if d.get("id") != doc_id]
            docs.append(doc)
            self._write_json(meta_path, docs)
            return doc

    def read_document_blob(self, doc_id: int) -> Optional[bytes]:
        """Decrypt and return raw bytes for a stored file document, or None if missing."""
        blob_path = self._doc_blob_path(doc_id)
        if not blob_path.exists():
            return None
        with open(blob_path, "rb") as f:
            return self.crypto.decrypt_bytes(f.read())

    def delete_document(self, doc_id: int) -> bool:
        """Delete a document metadata entry and any associated encrypted file blob."""
        with self.transaction():
            for folder in ("documents/conferences", "documents/events"):
                for meta_file in (self.data_dir / folder).glob("*.json"):
                    docs = self._read_json(meta_file, [])
                    new_docs = [d for d in docs if d.get("id") != doc_id]
                    if len(new_docs) != len(docs):
                        if new_docs:
                            self._write_json(meta_file, new_docs)
                        else:
                            meta_file.unlink(missing_ok=True)
                        self._doc_blob_path(doc_id).unlink(missing_ok=True)
                        return True
            return False

    # ── Feature Modules Config ─────────────────────────────────────────────

    def _default_modules_config(self) -> Dict[str, Any]:
        """All feature modules ship disabled; admins opt in per deployment."""
        return {key: False for key in self.MODULE_KEYS}

    def get_modules_config(self) -> Dict[str, Any]:
        """Return the persisted feature-module toggles merged over the all-off defaults."""
        defaults = self._default_modules_config()
        saved = self._read_json(self.data_dir / "modules_config.json", {})
        if not isinstance(saved, dict):
            return {**defaults, "updatedAt": None, "updatedBy": None}
        cfg = {key: bool(saved.get(key, defaults[key])) for key in self.MODULE_KEYS}
        cfg["updatedAt"] = saved.get("updatedAt")
        cfg["updatedBy"] = saved.get("updatedBy")
        return cfg

    def save_modules_config(self, cfg: Dict[str, Any], updated_by: str = "admin") -> Dict[str, Any]:
        """Persist feature-module toggles; unknown keys and non-bool values are ignored."""
        with self.transaction():
            current = self.get_modules_config()
            updates = cfg or {}
            payload = {
                key: bool(updates[key]) if isinstance(updates.get(key), bool) else current[key]
                for key in self.MODULE_KEYS
            }
            payload["updatedAt"] = utc_now_iso()
            payload["updatedBy"] = updated_by
            self._write_json(self.data_dir / "modules_config.json", payload)
            return payload

    # ── Conference Portal & Timed Document Release Config ───────────────────────

    def _default_portal_config(self) -> Dict[str, Any]:
        """Public conference portal gates protected documents behind a release time and password."""
        return {
            "releaseAt": "",
            "accessPasswordHash": "",
            "updatedAt": None,
            "updatedBy": None,
        }

    def get_portal_config(self) -> Dict[str, Any]:
        """Return the persisted portal configuration (password stored only as a hash)."""
        defaults = self._default_portal_config()
        saved = self._read_json(self.data_dir / "portal_config.json", {})
        if not isinstance(saved, dict):
            return {**defaults, "updatedAt": None, "updatedBy": None}
        cfg = {
            "releaseAt": str(saved.get("releaseAt") or ""),
            "accessPasswordHash": str(saved.get("accessPasswordHash") or ""),
        }
        cfg["updatedAt"] = saved.get("updatedAt")
        cfg["updatedBy"] = saved.get("updatedBy")
        return cfg

    def save_portal_config(self, cfg: Dict[str, Any], updated_by: str = "admin") -> Dict[str, Any]:
        """Persist the portal release time and/or hashed access password."""
        with self.transaction():
            current = self.get_portal_config()
            payload = {
                "releaseAt": str(cfg.get("releaseAt", current["releaseAt"]) or ""),
                "accessPasswordHash": str(cfg.get("accessPasswordHash", current["accessPasswordHash"]) or ""),
                "updatedAt": utc_now_iso(),
                "updatedBy": updated_by,
            }
            self._write_json(self.data_dir / "portal_config.json", payload)
            return payload

    # ── External Links Config (JudgePro navbar link) ────────────────────────

    def get_links_config(self) -> Dict[str, Any]:
        """Return the persisted external links config (JudgePro URL shown in the top navbar)."""
        saved = self._read_json(self.data_dir / "links_config.json", {})
        if not isinstance(saved, dict):
            return {"judgeProUrl": "", "updatedAt": None, "updatedBy": None}
        return {
            "judgeProUrl": str(saved.get("judgeProUrl") or "").strip(),
            "updatedAt": saved.get("updatedAt"),
            "updatedBy": saved.get("updatedBy"),
        }

    def save_links_config(self, cfg: Dict[str, Any], updated_by: str = "admin") -> Dict[str, Any]:
        """Persist external links config; an empty judgeProUrl removes the navbar link."""
        with self.transaction():
            payload = {
                "judgeProUrl": str(cfg.get("judgeProUrl", "") or "").strip(),
                "updatedAt": utc_now_iso(),
                "updatedBy": updated_by,
            }
            self._write_json(self.data_dir / "links_config.json", payload)
            return payload

    # ── Chapters / Members / Registrations (Phase 1 feature modules) ───────

    def list_chapters(self, state_id: Optional[int] = None) -> List[Dict[str, Any]]:
        chapters = self._read_json(self.data_dir / "chapters.json", [])
        if not isinstance(chapters, list):
            return []
        if state_id is not None:
            chapters = [c for c in chapters if c.get("stateId") == state_id]
        return sorted(chapters, key=lambda c: str(c.get("name") or "").lower())

    def get_chapter(self, chapter_id: int) -> Optional[Dict[str, Any]]:
        for chapter in self._read_json(self.data_dir / "chapters.json", []):
            if chapter.get("id") == chapter_id:
                return chapter
        return None

    def save_chapter(self, chapter: Dict[str, Any]) -> Dict[str, Any]:
        with self.transaction():
            if not chapter.get("id"):
                chapter["id"] = self.next_id("chapter")
            chapters = self._read_json(self.data_dir / "chapters.json", [])
            if not isinstance(chapters, list):
                chapters = []
            chapter["updatedAt"] = utc_now_iso()
            chapter.setdefault("createdAt", chapter["updatedAt"])
            chapters = [c for c in chapters if c.get("id") != chapter["id"]]
            chapters.append(chapter)
            self._write_json(self.data_dir / "chapters.json", chapters)
            return chapter

    def delete_chapter(self, chapter_id: int) -> bool:
        with self.transaction():
            chapters = self._read_json(self.data_dir / "chapters.json", [])
            if not isinstance(chapters, list):
                return False
            kept = [c for c in chapters if c.get("id") != chapter_id]
            if len(kept) == len(chapters):
                return False
            self._write_json(self.data_dir / "chapters.json", kept)
            return True

    def list_members(self, state_id: Optional[int] = None, chapter_id: Optional[int] = None) -> List[Dict[str, Any]]:
        members = self._read_json(self.data_dir / "members.json", [])
        if not isinstance(members, list):
            return []
        if state_id is not None:
            members = [m for m in members if m.get("stateId") == state_id]
        if chapter_id is not None:
            members = [m for m in members if m.get("chapterId") == chapter_id]
        return sorted(members, key=lambda m: str(m.get("name") or "").lower())

    def get_member(self, member_id: int) -> Optional[Dict[str, Any]]:
        for member in self._read_json(self.data_dir / "members.json", []):
            if member.get("id") == member_id:
                return member
        return None

    def find_member_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        email_lower = str(email or "").strip().lower()
        if not email_lower:
            return None
        for member in self._read_json(self.data_dir / "members.json", []):
            if str(member.get("email") or "").strip().lower() == email_lower:
                return member
        return None

    def save_member(self, member: Dict[str, Any]) -> Dict[str, Any]:
        with self.transaction():
            if not member.get("id"):
                member["id"] = self.next_id("member")
            members = self._read_json(self.data_dir / "members.json", [])
            if not isinstance(members, list):
                members = []
            member["updatedAt"] = utc_now_iso()
            member.setdefault("createdAt", member["updatedAt"])
            members = [m for m in members if m.get("id") != member["id"]]
            members.append(member)
            self._write_json(self.data_dir / "members.json", members)
            return member

    def delete_member(self, member_id: int) -> bool:
        with self.transaction():
            members = self._read_json(self.data_dir / "members.json", [])
            if not isinstance(members, list):
                return False
            kept = [m for m in members if m.get("id") != member_id]
            if len(kept) == len(members):
                return False
            self._write_json(self.data_dir / "members.json", kept)
            return True

    def list_registrations(self) -> List[Dict[str, Any]]:
        registrations = self._read_json(self.data_dir / "registrations.json", [])
        if not isinstance(registrations, list):
            return []
        return sorted(registrations, key=lambda r: int(r.get("id") or 0))

    def get_registration(self, registration_id: int) -> Optional[Dict[str, Any]]:
        for registration in self._read_json(self.data_dir / "registrations.json", []):
            if registration.get("id") == registration_id:
                return registration
        return None

    def save_registration(self, registration: Dict[str, Any]) -> Dict[str, Any]:
        with self.transaction():
            if not registration.get("id"):
                registration["id"] = self.next_id("registration")
            if not registration.get("invoiceNumber"):
                registration["invoiceNumber"] = f"INV-{int(registration['id']):06d}"
            registrations = self._read_json(self.data_dir / "registrations.json", [])
            if not isinstance(registrations, list):
                registrations = []
            registration["updatedAt"] = utc_now_iso()
            registration.setdefault("createdAt", registration["updatedAt"])
            registrations = [r for r in registrations if r.get("id") != registration["id"]]
            registrations.append(registration)
            self._write_json(self.data_dir / "registrations.json", registrations)
            return registration

    def delete_registration(self, registration_id: int) -> bool:
        with self.transaction():
            registrations = self._read_json(self.data_dir / "registrations.json", [])
            if not isinstance(registrations, list):
                return False
            kept = [r for r in registrations if r.get("id") != registration_id]
            if len(kept) == len(registrations):
                return False
            self._write_json(self.data_dir / "registrations.json", kept)
            return True

    # ── Digital Scoring: rubrics / submissions / scores (Phase 2 feature module) ──

    def list_rubrics(self, conference_id: Optional[int] = None) -> List[Dict[str, Any]]:
        rubrics = self._read_json(self.data_dir / "rubrics.json", [])
        if not isinstance(rubrics, list):
            return []
        if conference_id is not None:
            rubrics = [r for r in rubrics if r.get("conferenceId") == conference_id]
        return sorted(rubrics, key=lambda r: int(r.get("id") or 0))

    def get_rubric(self, rubric_id: int) -> Optional[Dict[str, Any]]:
        for rubric in self._read_json(self.data_dir / "rubrics.json", []):
            if rubric.get("id") == rubric_id:
                return rubric
        return None

    def save_rubric(self, rubric: Dict[str, Any]) -> Dict[str, Any]:
        with self.transaction():
            if not rubric.get("id"):
                rubric["id"] = self.next_id("rubric")
            rubrics = self._read_json(self.data_dir / "rubrics.json", [])
            if not isinstance(rubrics, list):
                rubrics = []
            rubric["updatedAt"] = utc_now_iso()
            rubric.setdefault("createdAt", rubric["updatedAt"])
            rubrics = [r for r in rubrics if r.get("id") != rubric["id"]]
            rubrics.append(rubric)
            self._write_json(self.data_dir / "rubrics.json", rubrics)
            return rubric

    def delete_rubric(self, rubric_id: int) -> bool:
        with self.transaction():
            rubrics = self._read_json(self.data_dir / "rubrics.json", [])
            if not isinstance(rubrics, list):
                return False
            kept = [r for r in rubrics if r.get("id") != rubric_id]
            if len(kept) == len(rubrics):
                return False
            self._write_json(self.data_dir / "rubrics.json", kept)
            return True

    def list_submissions(
        self,
        conference_id: Optional[int] = None,
        competitor_id: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        submissions = self._read_json(self.data_dir / "submissions.json", [])
        if not isinstance(submissions, list):
            return []
        if conference_id is not None:
            submissions = [s for s in submissions if s.get("conferenceId") == conference_id]
        if competitor_id is not None:
            submissions = [s for s in submissions if s.get("competitorId") == competitor_id]
        return sorted(submissions, key=lambda s: int(s.get("id") or 0))

    def get_submission(self, submission_id: int) -> Optional[Dict[str, Any]]:
        for submission in self._read_json(self.data_dir / "submissions.json", []):
            if submission.get("id") == submission_id:
                return submission
        return None

    def save_submission(self, submission: Dict[str, Any]) -> Dict[str, Any]:
        with self.transaction():
            if not submission.get("id"):
                submission["id"] = self.next_id("submission")
            submission.setdefault("submittedAt", utc_now_iso())
            submissions = self._read_json(self.data_dir / "submissions.json", [])
            if not isinstance(submissions, list):
                submissions = []
            submission["updatedAt"] = utc_now_iso()
            submission.setdefault("createdAt", submission["updatedAt"])
            submissions = [s for s in submissions if s.get("id") != submission["id"]]
            submissions.append(submission)
            self._write_json(self.data_dir / "submissions.json", submissions)
            return submission

    def delete_submission(self, submission_id: int) -> bool:
        with self.transaction():
            submissions = self._read_json(self.data_dir / "submissions.json", [])
            if not isinstance(submissions, list):
                return False
            kept = [s for s in submissions if s.get("id") != submission_id]
            if len(kept) == len(submissions):
                return False
            self._write_json(self.data_dir / "submissions.json", kept)
            return True

    def list_scores(
        self,
        conference_id: Optional[int] = None,
        rubric_id: Optional[int] = None,
        judge_user_id: Optional[int] = None,
        competitor_id: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        scores = self._read_json(self.data_dir / "scores.json", [])
        if not isinstance(scores, list):
            return []
        if rubric_id is not None:
            scores = [s for s in scores if s.get("rubricId") == rubric_id]
        if judge_user_id is not None:
            scores = [s for s in scores if s.get("judgeUserId") == judge_user_id]
        if competitor_id is not None:
            scores = [s for s in scores if s.get("competitorId") == competitor_id]
        if conference_id is not None:
            rubric_conference = {r.get("id"): r.get("conferenceId") for r in self.list_rubrics()}
            scores = [s for s in scores if rubric_conference.get(s.get("rubricId")) == conference_id]
        return sorted(scores, key=lambda s: int(s.get("id") or 0))

    def get_score(self, score_id: int) -> Optional[Dict[str, Any]]:
        for score in self._read_json(self.data_dir / "scores.json", []):
            if score.get("id") == score_id:
                return score
        return None

    def save_score(self, score: Dict[str, Any]) -> Dict[str, Any]:
        with self.transaction():
            if not score.get("id"):
                score["id"] = self.next_id("score")
            scores = self._read_json(self.data_dir / "scores.json", [])
            if not isinstance(scores, list):
                scores = []
            score["updatedAt"] = utc_now_iso()
            score.setdefault("createdAt", score["updatedAt"])
            scores = [s for s in scores if s.get("id") != score["id"]]
            scores.append(score)
            self._write_json(self.data_dir / "scores.json", scores)
            return score

    def delete_score(self, score_id: int) -> bool:
        with self.transaction():
            scores = self._read_json(self.data_dir / "scores.json", [])
            if not isinstance(scores, list):
                return False
            kept = [s for s in scores if s.get("id") != score_id]
            if len(kept) == len(scores):
                return False
            self._write_json(self.data_dir / "scores.json", kept)
            return True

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
