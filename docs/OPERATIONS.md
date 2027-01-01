# TSA Conference WebApp — Operations & Deployment Reference

## Production VM (`ConferenceWebApp`)

- **Resource Group:** `Public-Applications`
- **App Directory:** `/opt/tsa`
- **Systemd Services:**
  - `tsa.service` — runs `uvicorn tsa.app:create_app --factory --host 127.0.0.1 --port 8000`
  - `tsa-watchdog.service` — health probe & auto-update watchdog
- **Reverse Proxy:** `nginx` (`/etc/nginx/sites-available/tsa`) proxies `http://127.0.0.1:8000`

## Live Data Directory

- **Production `TSA_DATA_DIR`:** `/var/lib/tsa` (logged at startup in `journalctl -u tsa.service` as `INFO: TSA_DATA_DIR=/var/lib/tsa`).
- All routes and services read/write through `store.data_dir` / `get_settings().data_dir` (no hardcoded `data/` paths in `src/tsa/`).

## Logging

- View live app & `/api/` request logs:
  ```bash
  journalctl -u tsa.service -n 50 --no-pager
  ```
- Every `/api/` request logs `API <METHOD> <PATH> -> <STATUS> (<ms>ms)`.

## Sample Data

- `src/tsa/services/sample_data.py` provides `load_sample_data(store)` and `purge_sample_data(store)` for resetting or seeding sample states, events, sessions, and users.
