# SQLite-backed Store for TSA (drop-in replacement for JsonStore)
from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from tsa.store import JsonStore, utc_now_iso

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS states (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    code TEXT NOT NULL DEFAULT '',
    data TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS conferences (
    id INTEGER PRIMARY KEY,
    state_id INTEGER NOT NULL REFERENCES states(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'PUBLIC',
    data TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    conference_id INTEGER NOT NULL REFERENCES conferences(id) ON DELETE CASCADE,
    state_id INTEGER NOT NULL REFERENCES states(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'PUBLIC',
    data TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS organizations (
    id INTEGER PRIMARY KEY,
    state_id INTEGER NOT NULL REFERENCES states(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    token TEXT NOT NULL UNIQUE,
    data TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    state_id INTEGER REFERENCES states(id) ON DELETE SET NULL,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    role TEXT NOT NULL DEFAULT 'JUDGE',
    data TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY,
    conference_id INTEGER REFERENCES conferences(id) ON DELETE CASCADE,
    event_id INTEGER REFERENCES events(id) ON DELETE CASCADE,
    repo TEXT NOT NULL DEFAULT '',
    data TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS email_rules (
    id INTEGER PRIMARY KEY,
    state_id INTEGER REFERENCES states(id) ON DELETE CASCADE,
    conference_id INTEGER REFERENCES conferences(id) ON DELETE CASCADE,
    data TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS email_deliveries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dedupe_key TEXT UNIQUE,
    data TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chapters (
    id INTEGER PRIMARY KEY,
    state_id INTEGER NOT NULL REFERENCES states(id) ON DELETE CASCADE,
    data TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS members (
    id INTEGER PRIMARY KEY,
    state_id INTEGER REFERENCES states(id) ON DELETE CASCADE,
    chapter_id INTEGER REFERENCES chapters(id) ON DELETE CASCADE,
    email TEXT NOT NULL DEFAULT '' COLLATE NOCASE,
    data TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS registrations (
    id INTEGER PRIMARY KEY,
    data TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rubrics (
    id INTEGER PRIMARY KEY,
    conference_id INTEGER REFERENCES conferences(id) ON DELETE CASCADE,
    data TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS submissions (
    id INTEGER PRIMARY KEY,
    conference_id INTEGER REFERENCES conferences(id) ON DELETE CASCADE,
    data TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS scores (
    id INTEGER PRIMARY KEY,
    submission_id INTEGER REFERENCES submissions(id) ON DELETE CASCADE,
    data TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS id_counters (
    kind TEXT PRIMARY KEY,
    val INTEGER NOT NULL DEFAULT 0
);
"""


class SqliteStore(JsonStore):
    """Drop-in SQLite-backed store with foreign-key enforcement."""

    def __init__(self, data_dir: Union[str, Path], fernet_box=None, vault=None):
        super().__init__(data_dir, fernet_box=fernet_box, vault=vault)
        self.db_path = Path(self.data_dir) / "tsa.db"
        self._local = threading.local()
        with self._conn() as conn:
            conn.executescript(SCHEMA_SQL)

    def _conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute("PRAGMA journal_mode = WAL;")
            self._local.conn = conn
        return conn

    def next_id(self, kind: str) -> int:
        with self._lock:
            conn = self._conn()
            cur = conn.execute("SELECT val FROM id_counters WHERE kind = ?", (kind,))
            row = cur.fetchone()
            nxt = (int(row["val"]) + 1) if row else 1
            conn.execute(
                "INSERT INTO id_counters(kind, val) VALUES (?, ?) ON CONFLICT(kind) DO UPDATE SET val = excluded.val",
                (kind, nxt),
            )
            conn.commit()
            return nxt

    # --- States ---
    def list_states(self) -> List[Dict[str, Any]]:
        rows = self._conn().execute("SELECT data FROM states ORDER BY id").fetchall()
        return [json.loads(r["data"]) for r in rows]

    def get_state(self, state_id: int) -> Optional[Dict[str, Any]]:
        row = self._conn().execute("SELECT data FROM states WHERE id = ?", (int(state_id),)).fetchone()
        return json.loads(row["data"]) if row else None

    def save_state(self, state: Dict[str, Any]) -> Dict[str, Any]:
        s = dict(state)
        if not s.get("id"):
            s["id"] = self.next_id("states")
        conn = self._conn()
        conn.execute(
            "INSERT INTO states(id, name, code, data) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET name=excluded.name, code=excluded.code, data=excluded.data",
            (int(s["id"]), s.get("name", ""), s.get("code", ""), json.dumps(s)),
        )
        conn.commit()
        return s

    def delete_state(self, state_id: int) -> bool:
        conn = self._conn()
        cur = conn.execute("DELETE FROM states WHERE id = ?", (int(state_id),))
        conn.commit()
        return cur.rowcount > 0

    # --- Conferences (Conferences) ---
    def list_conferences(self, state_id: Optional[int] = None) -> List[Dict[str, Any]]:
        if state_id is not None:
            rows = self._conn().execute("SELECT data FROM conferences WHERE state_id = ? ORDER BY id", (int(state_id),)).fetchall()
        else:
            rows = self._conn().execute("SELECT data FROM conferences ORDER BY id").fetchall()
        return [json.loads(r["data"]) for r in rows]

    def get_conference(self, conference_id: int) -> Optional[Dict[str, Any]]:
        row = self._conn().execute("SELECT data FROM conferences WHERE id = ?", (int(conference_id),)).fetchone()
        return json.loads(row["data"]) if row else None

    def save_conference(self, conference: Dict[str, Any]) -> Dict[str, Any]:
        e = dict(conference)
        if not e.get("id"):
            e["id"] = self.next_id("conferences")
        conn = self._conn()
        conn.execute(
            "INSERT INTO conferences(id, state_id, name, category, data) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET state_id=excluded.state_id, name=excluded.name, category=excluded.category, data=excluded.data",
            (int(e["id"]), int(e["stateId"]), e.get("name", ""), e.get("category", "PUBLIC"), json.dumps(e)),
        )
        conn.commit()
        return e

    def delete_conference(self, conference_id: int) -> bool:
        conn = self._conn()
        cur = conn.execute("DELETE FROM conferences WHERE id = ?", (int(conference_id),))
        conn.commit()
        return cur.rowcount > 0

    # --- Events (Individual Conferences) ---
    def list_events(self, state_id: Optional[int] = None, conference_id: Optional[int] = None) -> List[Dict[str, Any]]:
        clauses, params = [], []
        if state_id is not None:
            clauses.append("state_id = ?")
            params.append(int(state_id))
        if conference_id is not None:
            clauses.append("conference_id = ?")
            params.append(int(conference_id))
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn().execute(f"SELECT data FROM events {where} ORDER BY id", params).fetchall()
        return [json.loads(r["data"]) for r in rows]

    def get_event(self, event_id: int) -> Optional[Dict[str, Any]]:
        row = self._conn().execute("SELECT data FROM events WHERE id = ?", (int(event_id),)).fetchone()
        return json.loads(row["data"]) if row else None

    def save_event(self, event: Dict[str, Any]) -> Dict[str, Any]:
        s = dict(event)
        if not s.get("id"):
            s["id"] = self.next_id("events")
        conn = self._conn()
        conn.execute(
            "INSERT INTO events(id, conference_id, state_id, name, category, data) VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET conference_id=excluded.conference_id, state_id=excluded.state_id, name=excluded.name, category=excluded.category, data=excluded.data",
            (int(s["id"]), int(s["conferenceId"]), int(s["stateId"]), s.get("name", ""), s.get("category", "PUBLIC"), json.dumps(s)),
        )
        conn.commit()
        return s

    def delete_event(self, event_id: int) -> bool:
        conn = self._conn()
        cur = conn.execute("DELETE FROM events WHERE id = ?", (int(event_id),))
        conn.commit()
        return cur.rowcount > 0

    # --- Organizations ---
    def list_organizations(self, state_id: Optional[int] = None) -> List[Dict[str, Any]]:
        if state_id is not None:
            rows = self._conn().execute("SELECT data FROM organizations WHERE state_id = ? ORDER BY id", (int(state_id),)).fetchall()
        else:
            rows = self._conn().execute("SELECT data FROM organizations ORDER BY id").fetchall()
        return [json.loads(r["data"]) for r in rows]

    def get_organization(self, org_id: int) -> Optional[Dict[str, Any]]:
        row = self._conn().execute("SELECT data FROM organizations WHERE id = ?", (int(org_id),)).fetchone()
        return json.loads(row["data"]) if row else None

    def find_organization_by_token(self, token: str) -> Optional[Dict[str, Any]]:
        row = self._conn().execute("SELECT data FROM organizations WHERE token = ?", (token,)).fetchone()
        return json.loads(row["data"]) if row else None

    def save_organization(self, org: Dict[str, Any]) -> Dict[str, Any]:
        o = dict(org)
        if not o.get("id"):
            o["id"] = self.next_id("organizations")
        conn = self._conn()
        conn.execute(
            "INSERT INTO organizations(id, state_id, name, token, data) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET state_id=excluded.state_id, name=excluded.name, token=excluded.token, data=excluded.data",
            (int(o["id"]), int(o["stateId"]), o.get("name", ""), o.get("token", ""), json.dumps(o)),
        )
        conn.commit()
        return o

    def delete_organization(self, org_id: int) -> bool:
        conn = self._conn()
        cur = conn.execute("DELETE FROM organizations WHERE id = ?", (int(org_id),))
        conn.commit()
        return cur.rowcount > 0

    # --- Users ---
    def list_users(self, state_id: Optional[int] = None, include_super_admins: bool = True) -> List[Dict[str, Any]]:
        rows = self._conn().execute("SELECT data FROM users ORDER BY id").fetchall()
        users = [json.loads(r["data"]) for r in rows]
        if state_id is not None:
            users = [
                u for u in users
                if u.get("stateId") == state_id or (include_super_admins and u.get("isSuperAdmin"))
            ]
        return users

    def get_user(self, user_id: int) -> Optional[Dict[str, Any]]:
        row = self._conn().execute("SELECT data FROM users WHERE id = ?", (int(user_id),)).fetchone()
        return json.loads(row["data"]) if row else None

    def find_user_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        row = self._conn().execute("SELECT data FROM users WHERE email = ? COLLATE NOCASE", (email.strip(),)).fetchone()
        return json.loads(row["data"]) if row else None

    def save_user(self, user: Dict[str, Any]) -> Dict[str, Any]:
        u = dict(user)
        if not u.get("id"):
            u["id"] = self.next_id("users")
        conn = self._conn()
        conn.execute(
            "INSERT INTO users(id, state_id, email, role, data) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET state_id=excluded.state_id, email=excluded.email, role=excluded.role, data=excluded.data",
            (int(u["id"]), u.get("stateId"), u.get("email", ""), u.get("role", "JUDGE"), json.dumps(u)),
        )
        conn.commit()
        return u

    def delete_user(self, user_id: int) -> bool:
        conn = self._conn()
        cur = conn.execute("DELETE FROM users WHERE id = ?", (int(user_id),))
        conn.commit()
        return cur.rowcount > 0
