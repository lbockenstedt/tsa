# TSA Student Competition & Interview Signup Platform

## Overview

TSA (Technical Student Association) is a standalone platform for managing student competitions and interviews. It is built using minimal dependencies: Python 3.11+ with FastAPI and Uvicorn, and a dependency-free Vanilla HTML/CSS/JS frontend. The platform supports Fernet encryption for data at rest, multi-file flat JSON storage, and cloud vault integration for secure key management.

## Key Features

- **Authentication**: Login required for all API routes except `/api/health` and `/api/auth/{login,register,logout}`.
- **Data Storage**: Partitioned multi-file flat JSON storage under `DATA_DIR` (`users/`, `states/`, `events/state_<id>/`, `sessions/state_<id>/event_<id>/`, `documents/{events,sessions,blobs}/`, `email_config.json`, `email_templates.json`, `counters.json`, `vault_config.json`).
- **Encryption**: Fernet (`TSA_ENC_V1:`) at-rest encryption on every data file and uploaded document blob (`chmod 0600`, atomic writes, `fcntl.flock`, `MultiFernet` key rotation via `TSA_FERNET_PREVIOUS_KEYS`).
- **Cloud Vault Integration**: Mutually exclusive Azure Key Vault or OCI Vault via pure REST, supporting `kv:<name>` references for `TSA_FERNET_KEY`, `SESSION_SECRET`, `SMTP_PASS`, and vaulted admin/user passwords.
- **State-Scoped Multitenancy**: First boot creates the bootstrap Super Admin (`admin@tsa.local` / `password` or `TSA_ADMIN_PASSWORD`). Super Admin creates States and State Admins who are strictly isolated (`403` cross-state).
- **Event Management**: Events grouped by State and Level (`STATE`, `REGIONAL`, `CHAPTER`, `NATIONAL`).
- **Competition & Interview Signups**:
  - Individual & Team competition signups (`INDIVIDUAL`, `TEAM`, `BOTH`, `maxTeamSize`, chapter, members).
  - Interview time-slot signups with strict `capacity=1` enforcement and Quick Interview Window Generator.
- **Judge Event Search & Per-Slot Allocation**:
  - Judges search competitions/interviews by name/event/time (`?q=...&onlyOpenJudgeSlots=true`), see each time slot's remaining judge spots, and sign up for one or multiple slots (`POST /api/sessions/judge-signups/batch`).
  - **Email Services (SMTP & IMAP) & Configurable Judge Signup Emails**: Super Admins can configure outbound SMTP and inbound IMAP settings (Fernet-encrypted at rest in `email_config.json`, supporting `kv:` vault references, connection tests, and recent inbox checks) under **Email** (`/api/admin/email-config*`). Judges immediately receive a confirmation email upon signup (or one combined email for multi-slot signups). Super Admins can customize the global default template and State Admins can customize per-state overrides (`/api/admin/email-templates/judge-signup`, **Email**) with placeholder tokens, live preview, and test send.
  - **Event Document Repository**: Admins can upload files (Fernet-encrypted at rest, up to 10 MB) or attach external `http(s)` links at both the Conference (`Event`) and Individual Event (`Session`) levels (`/api/documents/*`, **Admin → Documents**). Document repositories are accessible **only when logged in** and **only to admins or judges actively signed up for that event/session** (shown on Judge Schedule and Session Detail).
  - Admin judge authorization + email notifications, auto-assignment honoring judge-chosen slots, manual room/slot/judge reassignment, formula-safe CSV exports (signups & schedules), and printable schedules.

## Quickstart (Local Development & `pytest`)

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
PYTHONPATH=src .venv/bin/python -m tsa
PYTHONPATH=src .venv/bin/pytest -v
```

## Deployment

- **Proxmox Linux VM**: `deploy/vm-setup.sh`
- **Nginx + Certbot Public HTTPS**: Configure Nginx and Certbot for HTTPS.
- **Azure Linux VM**: `deploy/azure-vm.sh`

## Requirements

- Python 3.11+
- FastAPI
- Uvicorn
- cryptography
- httpx

## License

This project is licensed under the MIT License.

## Contributing

Contributions are welcome! Please open an issue or submit a pull request.

## Contact

For any inquiries, please contact the maintainers at [contact@example.com](mailto:contact@example.com).

