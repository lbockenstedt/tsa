# TSA Deployment Guide

## Proxmox Linux VM (Local Testing)

To set up a Proxmox Linux VM for local testing, run the following one-liner:

```bash
curl -fsSL https://raw.githubusercontent.com/lbockenstedt/tsa/main/deploy/vm-setup.sh | sudo bash
```

This script installs:
- `python3`, `python3-venv`, `python3-pip`, `git`, `curl`, `ca-certificates`
- Runs as non-root `svc_tsa` under a hardened `tsa.service` (`ProtectSystem=strict`, `NoNewPrivileges=true`)
- Stores Fernet-encrypted partitioned JSON in `/var/lib/tsa/data` (`chmod 0700`)
- Arms `tsa-watchdog.timer` (60s health probe, 02:00-03:00 nightly auto-updates with health check & automatic rollback)

## Public HTTPS with Nginx + Certbot

To enable public HTTPS with Nginx and Certbot, run the following command:

```bash
ENABLE_NGINX=true DOMAIN=tsa.example.org ENABLE_CERTBOT=true CERTBOT_EMAIL=admin@example.org curl -fsSL https://raw.githubusercontent.com/lbockenstedt/tsa/main/deploy/vm-setup.sh | sudo -E bash
```

This script:
- Obtains a Let's Encrypt certificate via `certbot --nginx`
- Enables automatic renewal
- Switches `COOKIE_SECURE=true` and `APP_BASE_URL=https://${DOMAIN}`
- Restarts `tsa.service`

## Azure Linux VM Deployment

To deploy on an Azure Linux VM, use the `deploy/azure-vm.sh` script. This script includes optional support for Azure Key Vault, Managed Identity, and Certbot.

## Cloud Vault & Fernet Master Key Configuration

To configure a cloud vault (`azure` or `oci`) and Fernet master key, set the following environment variables:

- `TSA_FERNET_KEY=kv:tsa-fernet-key`
- `TSA_FERNET_PREVIOUS_KEYS`

## First-Boot Setup

After deployment, log in as `admin@tsa.local` (change password / configure vault), create States, and create State Admins.

## Proxmox LXC & Docker

- **Proxmox LXC**: Use `deploy/lxc-install.sh` and `deploy/lxc-setup.sh` for quick setup.
- **Docker**: Use the `docker/Dockerfile` for containerized deployment.

