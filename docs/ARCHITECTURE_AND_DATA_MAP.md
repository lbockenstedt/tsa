# TSA Architecture & Data Reference Map

This document is the canonical reference for where data lives, how models relate, and how the backend and frontend are wired in `tsa`.

---

## 1. Live Deployment (`ConferenceWebApp`)

- **Host / Resource Group:** Azure VM `ConferenceWebApp` in `Public-Applications`
- **Public URL:** `https://conference.kansastsaweb.org`
- **App Directory:** `/opt/tsa` (git `main` branch)
- **Data Directory (`TSA_DATA_DIR`):** `/var/lib/tsa`
- **Systemd Service:** `tsa.service` (`uvicorn` on `127.0.0.1:8000`)
- **Health Check:** `GET /api/health` → `{"ok": true, "bootId": "..."}`

---

## 2. Repository Layout

- `src/tsa/app.py` — FastAPI app, static file mounts (`/js`, `/img`), and site-wide no-cache middleware (`Cache-Control: no-cache, no-store, must-revalidate`, `Pragma: no-cache`, `Expires: 0`).
- `src/tsa/store.py` — Persistence layer (`tsa.store`) reading/writing `TSA_DATA_DIR`.
- `src/tsa/routes/` — FastAPI route modules:
  - `organizations.py` — `/api/organizations` CRUD + state/conference/session validation
  - `events.py` — `/api/events` (conferences)
  - `sessions.py` — `/api/sessions` (individual events)
  - `states.py` — `/api/states` (superadmin-only)
  - `documents.py`, `signups.py`, `email.py`, `auth.py`, `admin.py`
- `webui/index.html` — Single-page app shell.
- `webui/js/app.js` — Hash router (`#/admin/orgs`, `#/admin/orgs/new`, `#/admin/organizations/:id`, etc.) and ES module imports.
- `webui/js/pages/admin.js` — Admin views including `renderAdminOrganizations` and `renderAdminOrganizationEdit`.

---

## 3. Data Hierarchy & Relationships

```text
State (id, name, code)
 └── Event / Conference (id, name, stateId, category)
      └── Session / Individual Event (id, name, eventId, stateId, category)
```

- **Organizations (`organizations`):**
  - Belong to a single `stateId`.
  - `allowedEventIds`: list of `Event.id` (conferences) in that `stateId`.
  - `allowedSessionIds`: list of `Session.id` (individual events) whose `eventId` is in `allowedEventIds`.
  - Backend validation (`src/tsa/routes/organizations.py`):
    - Every `allowedEventIds` entry must belong to `org.stateId` and have `category == "PUBLIC"`.
    - Every `allowedSessionIds` entry must belong to an event in `allowedEventIds` and have `category == "PUBLIC"`.

---

## 4. Frontend Admin Routes (`webui/js/app.js`)

| Hash Route | Handler | Purpose |
|---|---|---|
| `#/admin/orgs` or `#/admin/organizations` | `renderAdminOrganizations` | List organizations with **Create Organization**, **Edit**, **Delete**, **Copy Link**, **Open** |
| `#/admin/orgs/new` | `renderAdminOrganizationEdit(orgId=null)` | Full-page organization creator with state-filtered 2-column event/session checklist |
| `#/admin/organizations/:id` | `renderAdminOrganizationEdit(orgId=:id)` | Full-page organization editor with state-filtered 2-column event/session checklist |
