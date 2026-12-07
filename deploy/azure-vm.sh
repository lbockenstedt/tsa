#!/usr/bin/env bash
#
# TSA — Azure VM Provisioner
#
# Prerequisites:
# - Azure CLI (`az`) installed and logged in (`az login`).
#
# Default environment variables:
#   RESOURCE_GROUP="${RESOURCE_GROUP:-tsa-vm-rg}"
#   LOCATION="${LOCATION:-eastus}"
#   VM_NAME="${VM_NAME:-tsa-vm}"
#   VM_SIZE="${VM_SIZE:-Standard_B2s}"
#   VM_IMAGE="${VM_IMAGE:-Ubuntu2404}"
#   ADMIN_USER="${ADMIN_USER:-azureuser}"
#   REPO="${REPO:-lbockenstedt/tsa}"
#   BRANCH="${BRANCH:-main}"
#   APP_PORT="${APP_PORT:-3001}"
#   ENABLE_NGINX="${ENABLE_NGINX:-true}"
#   DOMAIN="${DOMAIN:-}"
#   ENABLE_CERTBOT="${ENABLE_CERTBOT:-false}"
#   CERTBOT_EMAIL="${CERTBOT_EMAIL:-}"
#   SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASS, SMTP_FROM (optional)
#
# Usage:
#   bash deploy/azure-vm.sh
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
SMTP_PORT="${SMTP_PORT:-}"
SMTP_USER="${SMTP_USER:-}"
SMTP_PASS="${SMTP_PASS:-}"
SMTP_FROM="${SMTP_FROM:-}"

# Verify Azure CLI and login
command -v az >/dev/null 2>&1 || { echo "Azure CLI (az) not found. Install: https://learn.microsoft.com/cli/azure/install-azure-cli"; exit 1; }
az account show >/dev/null 2>&1 || { echo "Please log in to Azure using 'az login'"; exit 1; }

# Step 1: Create resource group
az group create --name "$RESOURCE_GROUP" --location "$LOCATION" --output none

# Step 2: Check if VM already exists
if ! az vm show -g "$RESOURCE_GROUP" -n "$VM_NAME" >/dev/null 2>&1; then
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
fi

# Step 3: Open NSG ports
if [ "$ENABLE_NGINX" = "true" ]; then
  az vm open-port --resource-group "$RESOURCE_GROUP" --name "$VM_NAME" --port 80 --priority 1010 --output none
  az vm open-port --resource-group "$RESOURCE_GROUP" --name "$VM_NAME" --port 443 --priority 1020 --output none
else
  az vm open-port --resource-group "$RESOURCE_GROUP" --name "$VM_NAME" --port "$APP_PORT" --priority 1010 --output none
fi

# Step 4: Query Public IP
PUBLIC_IP=$(az vm show -d -g "$RESOURCE_GROUP" -n "$VM_NAME" --query publicIps -o tsv)

# Step 5: Compute APP_BASE_URL
if [ "$ENABLE_CERTBOT" = "true" ] && [ -n "$DOMAIN" ]; then
  APP_BASE_URL="https://$DOMAIN"
elif [ -n "$DOMAIN" ]; then
  APP_BASE_URL="http://$DOMAIN"
elif [ "$ENABLE_NGINX" = "true" ]; then
  APP_BASE_URL="http://$PUBLIC_IP"
else
  APP_BASE_URL="http://$PUBLIC_IP:$APP_PORT"
fi

# Step 6: Bootstrap TSA inside the Azure VM
az vm run-command invoke \
  --resource-group "$RESOURCE_GROUP" \
  --name "$VM_NAME" \
  --command-id RunShellScript \
  --parameters "curl -fsSL \"https://raw.githubusercontent.com/${REPO}/${BRANCH}/deploy/vm-setup.sh\" | bash" \
  --output none

# Step 7: Print completion summary
cat <<EOF

\033[1;32m✔ Azure VM setup complete.\033[0m

  Public IP:      $PUBLIC_IP
  App URL:        $APP_BASE_URL
  SSH command:    ssh ${ADMIN_USER}@${PUBLIC_IP}
  Log inspection: sudo journalctl -u tsa -f

EOF
