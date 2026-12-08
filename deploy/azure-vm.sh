#!/usr/bin/env bash
#
# TSA — Azure Linux VM Provisioner.
# Provisions an Ubuntu 24.04 LTS VM on Azure with NSG rules and bootstraps TSA
# using the unified deploy/vm-setup.sh script (non-root svc_tsa, FastAPI, Uvicorn,
# Fernet encrypted flat JSON, systemd watchdog, and Nginx reverse proxy).
#
# Prerequisites:
#   Azure CLI (`az`) installed and logged in (`az login`).
#
# Usage:
#   bash deploy/azure-vm.sh
#   RESOURCE_GROUP=tsa-prod LOCATION=eastus DOMAIN=tsa.example.org ENABLE_CERTBOT=true CERTBOT_EMAIL=admin@example.org bash deploy/azure-vm.sh
#
set -euo pipefail

RESOURCE_GROUP="${RESOURCE_GROUP:-tsa-vm-rg}"
LOCATION="${LOCATION:-eastus}"
VM_NAME="${VM_NAME:-tsa-vm}"
VM_SIZE="${VM_SIZE:-Standard_B2s}"
VM_IMAGE="${VM_IMAGE:-Ubuntu2404}"
ADMIN_USER="${ADMIN_USER:-azureuser}"
REPO="${REPO:-lbockenstedt/tsa}"
BRANCH="${BRANCH:-main}"
APP_PORT="${APP_PORT:-3001}"
ENABLE_NGINX="${ENABLE_NGINX:-true}"
DOMAIN="${DOMAIN:-}"
ENABLE_CERTBOT="${ENABLE_CERTBOT:-false}"
CERTBOT_EMAIL="${CERTBOT_EMAIL:-}"
SMTP_HOST="${SMTP_HOST:-}"
SMTP_PORT="${SMTP_PORT:-587}"
SMTP_USER="${SMTP_USER:-}"
SMTP_PASS="${SMTP_PASS:-}"
SMTP_FROM="${SMTP_FROM:-TSA <no-reply@example.org>}"
AZURE_KEYVAULT_URL="${AZURE_KEYVAULT_URL:-}"
ENABLE_MANAGED_IDENTITY="${ENABLE_MANAGED_IDENTITY:-false}"

log() { printf '\n\033[1;34m▶ %s\033[0m\n' "$*"; }
err() { printf '\033[1;31m✖ %s\033[0m\n' "$*" >&2; exit 1; }

command -v az >/dev/null 2>&1 || err "Azure CLI (az) not found. Install: https://learn.microsoft.com/cli/azure/install-azure-cli"
az account show >/dev/null 2>&1 || err "Not logged into Azure. Run 'az login' first."

log "Ensuring resource group '${RESOURCE_GROUP}' in '${LOCATION}'…"
az group create --name "$RESOURCE_GROUP" --location "$LOCATION" --output none

if ! az vm show -g "$RESOURCE_GROUP" -n "$VM_NAME" >/dev/null 2>&1; then
  log "Creating Ubuntu VM '${VM_NAME}' (${VM_SIZE})…"
  az vm create \
    --resource-group "$RESOURCE_GROUP" \
    --name "$VM_NAME" \
    --image "$VM_IMAGE" \
    --size "$VM_SIZE" \
    --admin-username "$ADMIN_USER" \
    --generate-ssh-keys \
    --public-ip-sku Standard \
    --nsg "${VM_NAME}-nsg" \
    --output none
else
  log "VM '${VM_NAME}' already exists — proceeding to port & bootstrap sync…"
fi

if [ "$ENABLE_MANAGED_IDENTITY" = "true" ] || [ -n "$AZURE_KEYVAULT_URL" ]; then
  log "Enabling System-Assigned Managed Identity for VM '${VM_NAME}'…"
  az vm identity assign -g "$RESOURCE_GROUP" -n "$VM_NAME" --output none
fi

log "Configuring NSG ports…"
if [ "$ENABLE_NGINX" = "true" ]; then
  az vm open-port --resource-group "$RESOURCE_GROUP" --name "$VM_NAME" --port 80 --priority 1010 --output none
  az vm open-port --resource-group "$RESOURCE_GROUP" --name "$VM_NAME" --port 443 --priority 1020 --output none
else
  az vm open-port --resource-group "$RESOURCE_GROUP" --name "$VM_NAME" --port "$APP_PORT" --priority 1010 --output none
fi

PUBLIC_IP="$(az vm show -d -g "$RESOURCE_GROUP" -n "$VM_NAME" --query publicIps -o tsv)"
[ -n "$PUBLIC_IP" ] || err "Could not resolve Public IP for VM '${VM_NAME}'."

if [ "$ENABLE_CERTBOT" = "true" ] && [ -n "$DOMAIN" ]; then
  APP_BASE_URL="https://${DOMAIN}"
elif [ -n "$DOMAIN" ]; then
  APP_BASE_URL="http://${DOMAIN}"
elif [ "$ENABLE_NGINX" = "true" ]; then
  APP_BASE_URL="http://${PUBLIC_IP}"
else
  APP_BASE_URL="http://${PUBLIC_IP}:${APP_PORT}"
fi

log "Bootstrapping TSA inside Azure VM '${VM_NAME}' via deploy/vm-setup.sh…"
az vm run-command invoke \
  --resource-group "$RESOURCE_GROUP" \
  --name "$VM_NAME" \
  --command-id RunShellScript \
  --scripts 'set -euo pipefail
export REPO="$1" BRANCH="$2" APP_PORT="$3" ENABLE_NGINX="$4" DOMAIN="$5" ENABLE_CERTBOT="$6" CERTBOT_EMAIL="$7" APP_BASE_URL="$8" SMTP_HOST="$9" SMTP_PORT="${10}" SMTP_USER="${11}" SMTP_PASS="${12}" SMTP_FROM="${13}" AZURE_KEYVAULT_URL="${14}" ENABLE_MANAGED_IDENTITY="${15}"
curl -fsSL "https://raw.githubusercontent.com/${REPO}/${BRANCH}/deploy/vm-setup.sh" | bash' \
  --parameters \
    "$REPO" \
    "$BRANCH" \
    "$APP_PORT" \
    "$ENABLE_NGINX" \
    "$DOMAIN" \
    "$ENABLE_CERTBOT" \
    "$CERTBOT_EMAIL" \
    "$APP_BASE_URL" \
    "$SMTP_HOST" \
    "$SMTP_PORT" \
    "$SMTP_USER" \
    "$SMTP_PASS" \
    "$SMTP_FROM" \
    "$AZURE_KEYVAULT_URL" \
    "$ENABLE_MANAGED_IDENTITY" \
  --output none

cat <<EOF

✔ Azure VM deployment complete.

  Public IP:      ${PUBLIC_IP}
  App URL:        ${APP_BASE_URL}
  SSH command:    ssh ${ADMIN_USER}@${PUBLIC_IP}
  Service logs:   ssh ${ADMIN_USER}@${PUBLIC_IP} 'sudo journalctl -u tsa -f'

EOF
