# TSA Student Competition & Interview Signup Platform

## Overview

TSA (Technical Student Association) is a standalone platform for managing student competitions and interviews. It is built using minimal dependencies: Python 3.11+ with FastAPI and Uvicorn, and a dependency-free Vanilla HTML/CSS/JS frontend. The platform supports Fernet encryption for data at rest, multi-file flat JSON storage, and cloud vault integration for secure key management.

## Key Features

- **Authentication**: Login required for all API routes except `/api/health` and `/api/auth/{login,register,logout}`.
- **Data Storage**: Partitioned multi-file flat JSON storage under `DATA_DIR` (`users/`, `states/`, `events/state_<id>/`, `sessions/state_<id>/event_<id>/`, `counters.json`, `vault_config.json`).
- **Encryption**: Fernet (`TSA_ENC_V1:`) at-rest encryption on every data file (`chmod 0600`, atomic writes, `fcntl.flock`, `MultiFernet` key rotation via `TSA_FERNET_PREVIOUS_KEYS`).
- **Cloud Vault Integration**: Mutually exclusive Azure Key Vault or OCI Vault via pure REST, supporting `kv:<name>` references for `TSA_FERNET_KEY`, `SESSION_SECRET`, `SMTP_PASS`, and vaulted admin/user passwords.
- **State-Scoped Multitenancy**: First boot creates the bootstrap Super Admin (`admin@tsa.local` / `password` or `TSA_ADMIN_PASSWORD`). Super Admin creates States and State Admins who are strictly isolated (`403` cross-state).
- **Event Management**: Events grouped by State and Level (`STATE`, `REGIONAL`, `CHAPTER`, `NATIONAL`).
- **Competition & Interview Signups**:
  - Individual & Team competition signups (`INDIVIDUAL`, `TEAM`, `BOTH`, `maxTeamSize`, chapter, members).
  - Interview time-slot signups with strict `capacity=1` enforcement and Quick Interview Window Generator.
- **Judge Event Search & Per-Slot Allocation**:
  - Judges search competitions/interviews by name/event/time (`?q=...&onlyOpenJudgeSlots=true`), see each time slot's remaining judge spots, and sign up for a specific slot.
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

