#!/usr/bin/env python3
"""One-time idempotent migration from JsonStore to SqliteStore (tsa.db)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from tsa.store import JsonStore
from tsa.sqlite_store import SqliteStore


def migrate(data_dir: Path) -> None:
    js = JsonStore(data_dir)
    sq = SqliteStore(data_dir)

    states = js.list_states()
    valid_state_ids = {int(s["id"]) for s in states}
    for s in states:
        sq.save_state(s)

    for u in js.list_users(include_super_admins=True):
        if u.get("stateId") is not None and int(u["stateId"]) not in valid_state_ids:
            u["stateId"] = None
        sq.save_user(u)

    conferences = js.list_conferences()
    valid_conference_ids = set()
    for e in conferences:
        if int(e["stateId"]) not in valid_state_ids:
            print(f"SKIP orphan conference {e['id']} ({e.get('name')}) stateId={e['stateId']}")
            continue
        sq.save_conference(e)
        valid_conference_ids.add(int(e["id"]))

    for sess in js.list_events():
        if int(sess["conferenceId"]) not in valid_conference_ids or int(sess["stateId"]) not in valid_state_ids:
            print(f"SKIP orphan event {sess['id']} ({sess.get('name')})")
            continue
        if not sess.get("level"):
            sess["level"] = "HS"
        sq.save_event(sess)

    for org in js.list_organizations():
        if int(org["stateId"]) not in valid_state_ids:
            print(f"SKIP orphan org {org['id']} ({org.get('name')}) stateId={org['stateId']}")
            continue
        sq.save_organization(org)

    # Sync id_counters to MAX(id)
    conn = sq._conn()
    for tbl in ("states", "users", "conferences", "events", "organizations"):
        row = conn.execute(f"SELECT COALESCE(MAX(id), 0) AS m FROM {tbl}").fetchone()
        conn.execute(
            "INSERT INTO id_counters(kind, val) VALUES (?, ?) ON CONFLICT(kind) DO UPDATE SET val = MAX(val, excluded.val)",
            (tbl, int(row["m"])),
        )
    conn.commit()
    print(f"Migration complete: {sq.db_path}")


if __name__ == "__main__":
    data_dir = Path(os.environ.get("TSA_DATA_DIR", "/var/lib/tsa"))
    migrate(data_dir)
