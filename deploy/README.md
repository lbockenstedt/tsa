# Deploy TSA

Two single-command installers are provided. Both build everything for you — no
local Node or Docker required.

## One-line install directly from GitHub

The repo has a dispatcher at `install.sh` that clones the repo and runs the
chosen deploy script. Run it from anywhere:

**Azure (Azure Container App + Azure Database for PostgreSQL):**
```bash
curl -fsSL https://raw.githubusercontent.com/lbockenstedt/tsa/main/install.sh | bash -s -- azure
```

**Proxmox LXC (self-contained, bundled Postgres) — run on the Proxmox host:**
```bash
curl -fsSL https://raw.githubusercontent.com/lbockenstedt/tsa/main/install.sh | bash -s -- proxmox
```

**Inside an existing LXC container** (any Debian 12 LXC — Proxmox, incus, LXC).
From a root shell inside the container (`pct enter <vmid>`, `lxc-attach`, or ssh):
```bash
curl -fsSL https://raw.githubusercontent.com/lbockenstedt/tsa/main/deploy/lxc-install.sh | bash
```

**Linux VM (Proxmox Dev VM or Existing Azure VM):**
```bash
curl -fsSL https://raw.githubusercontent.com/lbockenstedt/tsa/main/install.sh | bash -s -- vm
```
or
```bash
sudo bash deploy/vm-setup.sh
```

**Azure Linux VM (Provision + Bootstrap via `az` CLI):**
```bash
curl -fsSL https://raw.githubusercontent.com/lbockenstedt/tsa/main/install.sh | bash -s -- azure-vm
```
or
```bash
bash deploy/azure-vm.sh
```

Overrides pass through as env vars, e.g.:
```bash
curl -fsSL https://raw.githubusercontent.com/lbockenstedt/tsa/main/install.sh \
  | RESOURCE_GROUP=tsa-rg LOCATION=eastus NAME_PREFIX=tsa \
SMTP_HOST=smtp.yourprovider.com SMTP_USER=apikey SMTP_PASS=secret \
SMTP_FROM='TSA <no-reply@yourdomain.org>' \
bash -s -- azure
```

## One-line Azure deploy (from a repo checkout)

Provisions an Azure Container App + Azure Database for PostgreSQL, builds the
image in Azure Container Registry, and prints the public URL.

```bash
bash deploy/azure.sh
```

Prerequisites: the Azure CLI (`az`) installed and `az login` done.

Common overrides (env vars):

```bash
RESOURCE_GROUP=tsa-rg LOCATION=eastus NAME_PREFIX=tsa \
SMTP_HOST=smtp.yourprovider.com SMTP_USER=apikey SMTP_PASS=secret \
SMTP_FROM='TSA <no-reply@yourdomain.org>' \
bash deploy/azure.sh
```

What it does:
1. Creates the resource group + an Azure Container Registry.
2. Builds the image in Azure via `az acr build` (cloud build — no local Docker).
3. Deploys `azure/container-app.bicep` (Container App + Postgres Flexible Server).
4. The container runs `prisma db push` on boot, so the schema + seed apply automatically.

Output: the app URL, DB host, and generated secrets.

## One-line Proxmox LXC deploy (from a repo checkout, self-contained)

Creates a Debian 12 LXC container on a Proxmox host with Node 20 + PostgreSQL
**inside the container**, builds the app, migrates + seeds, and runs it under
systemd. Self-contained — no Azure or external database.

Run **on the Proxmox host**:

```bash
bash deploy/proxmox-lxc.sh
```

The deploy script temporarily packs the checkout into a compressed tarball
before pushing it into the container. Ensure the host temp filesystem has enough
free space for a compressed copy of the repo, especially for large checkouts.

Overrides:

```bash
VMID=210 STORAGE=local-lvm BRIDGE=vmbr0 MEMORY=2048 CPU=1 DISK=8 \
bash deploy/proxmox-lxc.sh
```

What it does:
1. Fetches the Debian 12 LXC template and creates the container (`pct create`).
2. Pushes the app source + `lxc-setup.sh` into the container.
3. Inside the container: installs Node 20 + PostgreSQL, creates the `tsa` DB,
   `npm install`, `prisma db push`, `npm run build`, installs a `tsa`
   systemd service, and starts it.
4. Prints `http://<container-ip>:3001`.

Manage it:

```bash
pct enter 210            # shell inside
systemctl status tsa     # inside the container
journalctl -u tsa -f     # logs
```

For HTTPS, put a reverse proxy (Caddy/Nginx) in front and set `COOKIE_SECURE=true`
and `APP_BASE_URL` to the HTTPS URL in `/opt/tsa/.env`.

## Linux VM Deployment (Proxmox Dev VM or Existing Azure VM)

### Prerequisites

- **Proxmox Dev VM**: Ensure the VM has internet access and is set up with a non-root user `svc_tsa`.
- **Existing Azure VM**: Ensure the VM has internet access and is set up with a non-root user `svc_tsa`.

### Deployment Steps

1. **Clone the Repository**:
   ```bash
   git clone https://github.com/lbockenstedt/tsa.git
   cd tsa
   ```

2. **Run the Deployment Script**:
   ```bash
   sudo bash deploy/vm-setup.sh
   ```

   Alternatively, you can use the one-liner:
   ```bash
   curl -fsSL https://raw.githubusercontent.com/lbockenstedt/tsa/main/install.sh | sudo bash -s -- vm
   ```

3. **Environment Variables**:
   - `ENABLE_NGINX=true` (optional): Enables Nginx as a reverse proxy.
   - `DOMAIN=yourdomain.com` (required if `ENABLE_NGINX=true`): Your domain name.
   - `ENABLE_CERTBOT=true` (optional): Enables automatic HTTPS via Certbot.

   Example:
   ```bash
   sudo bash deploy/vm-setup.sh ENABLE_NGINX=true DOMAIN=yourdomain.com ENABLE_CERTBOT=true
   ```

### What it Does

1. **User Setup**: Creates a non-root user `svc_tsa` if it doesn't exist.
2. **PostgreSQL Setup**: Installs and configures PostgreSQL.
3. **Node.js Setup**: Installs Node.js 20.
4. **App Setup**: Clones the repository, installs dependencies, runs migrations, and seeds the database.
5. **Auto-Updater**: Sets up `tsa-watchdog` to auto-update the app.
6. **Nginx/Certbot Setup** (if enabled): Installs Nginx and Certbot, configures HTTPS.

### Output

- The app will be running on `http://<vm-ip>:3001` or `https://yourdomain.com` if Nginx and Certbot are enabled.

## Azure Linux VM Deployment (Provision + Bootstrap via `az` CLI)

### Prerequisites

- Azure CLI (`az`) installed and `az login` done.

### Deployment Steps

1. **Clone the Repository**:
   ```bash
   git clone https://github.com/lbockenstedt/tsa.git
   cd tsa
   ```

2. **Run the Deployment Script**:
   ```bash
   bash deploy/azure-vm.sh
   ```

   Alternatively, you can use the one-liner:
   ```bash
   curl -fsSL https://raw.githubusercontent.com/lbockenstedt/tsa/main/install.sh | bash -s -- azure-vm
   ```

3. **Environment Variables**:
   - `RESOURCE_GROUP=tsa-rg`: Azure resource group name.
   - `LOCATION=eastus`: Azure region.
   - `VM_NAME=tsa-vm`: Azure VM name.
   - `VM_SIZE=Standard_DS1_v2`: Azure VM size.
   - `DOMAIN=yourdomain.com`: Your domain name.
   - `ENABLE_NGINX=true` (optional): Enables Nginx as a reverse proxy.
   - `ENABLE_CERTBOT=true` (optional): Enables automatic HTTPS via Certbot.
   - `SMTP_HOST=smtp.yourprovider.com`: SMTP host.
   - `SMTP_USER=apikey`: SMTP user.
   - `SMTP_PASS=secret`: SMTP password.
   - `SMTP_FROM='TSA <no-reply@yourdomain.org>'`: SMTP sender.

   Example:
   ```bash
   bash deploy/azure-vm.sh RESOURCE_GROUP=tsa-rg LOCATION=eastus VM_NAME=tsa-vm VM_SIZE=Standard_DS1_v2 DOMAIN=yourdomain.com ENABLE_NGINX=true ENABLE_CERTBOT=true SMTP_HOST=smtp.yourprovider.com SMTP_USER=apikey SMTP_PASS=secret SMTP_FROM='TSA <no-reply@yourdomain.org>'
   ```

### What it Does

1. **Provisioning**: Creates an Azure VM with the specified size and region.
2. **Bootstrap**: Sets up the VM with Node.js 20, PostgreSQL, and the TSA app.
3. **Nginx/Certbot Setup** (if enabled): Installs Nginx and Certbot, configures HTTPS.
4. **SMTP Configuration**: Configures SMTP settings for email notifications.

### Output

- The app will be running on `http://<vm-ip>:3001` or `https://yourdomain.com` if Nginx and Certbot are enabled.

## Local dev (for reference)

```bash
npm install
cp .env.example .env          # set DATABASE_URL, JWT_SECRET
npx prisma migrate dev --name init
npm run prisma:seed
npm run dev                   # http://localhost:5173
```

See the main [README](../README.md) for full details.
