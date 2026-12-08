from __future__ import annotations
import os
import base64
import hashlib
import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives import hashes
from datetime import datetime, timezone
from typing import Any, Dict, Optional


class VaultError(Exception):
    pass


def _azure_token(cfg: Dict[str, Any]) -> str:
    if cfg.get("tenant_id") and cfg.get("client_id") and cfg.get("client_secret"):
        token_url = f"https://login.microsoftonline.com/{cfg['tenant_id']}/oauth2/v2.0/token"
        data = {
            "grant_type": "client_credentials",
            "scope": "https://vault.azure.net/.default",
            "client_id": cfg["client_id"],
            "client_secret": cfg["client_secret"],
        }
        resp = httpx.post(token_url, data=data)
        resp.raise_for_status()
        return resp.json().get("access_token")
    else:
        imds_url = (
            "http://169.254.169.254/metadata/identity/oauth2/token"
            "?api-version=2018-02-01&resource=https://vault.azure.net"
        )
        headers = {"Metadata": "true"}
        if cfg.get("client_id"):
            imds_url += f"&client_id={cfg['client_id']}"
        resp = httpx.get(imds_url, headers=headers)
        resp.raise_for_status()
        return resp.json().get("access_token")


def azure_get_secret(cfg: Dict[str, Any], name: str) -> Optional[str]:
    token = _azure_token(cfg)
    headers = {"Authorization": f"Bearer {token}"}
    url = f"{cfg['vault_url']}/secrets/{name}?api-version=7.4"
    resp = httpx.get(url, headers=headers)
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    return resp.json().get("value")


def azure_set_secret(cfg: Dict[str, Any], name: str, value: str) -> str:
    token = _azure_token(cfg)
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    url = f"{cfg['vault_url']}/secrets/{name}?api-version=7.4"
    data = {"value": value}
    resp = httpx.put(url, headers=headers, json=data)
    resp.raise_for_status()
    return resp.json().get("id")


def _oci_sign_headers(
    cfg: Dict[str, Any], method: str, url: str, body_bytes: bytes = b""
) -> Dict[str, str]:
    with open(cfg["key_path"], "rb") as key_file:
        private_key = serialization.load_pem_private_key(
            key_file.read(),
            password=None,
        )

    headers_list: list[str] = ["(request-target)", "date", "host"]

    host_part = url.split("//")[1].split("/")[0]
    date_str = datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S GMT")

    headers: Dict[str, str] = {
        "(request-target)": f"{method.lower()} {url}",
        "date": date_str,
        "host": host_part,
    }

    if method in ("POST", "PUT"):
        sha256_digest = hashlib.sha256(body_bytes).digest()
        headers["content-length"] = str(len(body_bytes))
        headers["content-type"] = "application/json"
        headers["x-content-sha256"] = base64.b64encode(sha256_digest).decode()
        headers_list += ["content-length", "content-type", "x-content-sha256"]

    # Build the signing string: one "key: value" line per header, sorted by key.
    lines: list[str] = []
    for h in headers_list:
        lines.append(f"{h}: {headers[h]}")
    signing_string = "\n".join(lines)

    signature = private_key.sign(
        signing_string.encode(),
        padding.PKCS1v15(),
        hashes.SHA256(),
    )

    headers_str = " ".join(headers_list)
    key_id = f"{cfg['tenancy_ocid']}/{cfg['user_ocid']}/{cfg['fingerprint']}"
    sig_b64 = base64.b64encode(signature).decode()

    auth_value = (
        'Signature version="1",'
        + f'headers="{headers_str}",'
        + f'keyId="{key_id}",'
        + f'algorithm="rsa-sha256",signature="{sig_b64}"'
    )
    headers["authorization"] = auth_value

    return headers


def oci_get_secret(cfg: Dict[str, Any], name: str) -> Optional[str]:
    url = (
        "https://secrets.vaults."
        + cfg["region"]
        + ".oci.oraclecloud.com/20190301/secretbundles/actions/getByName"
        + f"?vaultId={cfg['vault_ocid']}&secretName={name}"
    )
    headers = _oci_sign_headers(cfg, "GET", url)
    resp = httpx.get(url, headers=headers)
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    secret_bundle = resp.json().get("secretBundleContent")
    if secret_bundle:
        return base64.b64decode(secret_bundle["content"]).decode()
    return None


def oci_set_secret(cfg: Dict[str, Any], name: str, value: str) -> str:
    url = (
        "https://vaults."
        + cfg["region"]
        + ".oci.oraclecloud.com/20180608/secrets"
    )
    body_bytes = value.encode()
    headers = _oci_sign_headers(cfg, "POST", url, body_bytes=body_bytes)
    data = {
        "compartmentId": cfg["compartment_ocid"],
        "vaultId": cfg["vault_ocid"],
        "keyId": cfg["key_ocid"],
        "secretName": name,
        "secretContent": {
            "contentType": "TEXT/plain",
            "content": base64.b64encode(body_bytes).decode(),
        },
    }
    resp = httpx.post(url, headers=headers, json=data)
    resp.raise_for_status()
    return resp.json().get("id")


class CloudVault:
    def __init__(self, config: Optional[Dict[str, Any]] = None):
        self.config = config or {}
        provider = (self.config.get("provider") or "none").lower()
        if provider not in ("none", "azure", "oci"):
            raise VaultError(f"Invalid provider: {provider}")
        self.config["provider"] = provider
        self.config["azure"] = self.config.get("azure") or {}
        self.config["oci"] = self.config.get("oci") or {}

    def active_provider(self) -> str:
        return self.config["provider"]

    def get_secret(self, name: str) -> Optional[str]:
        if self.config["provider"] == "azure":
            return azure_get_secret(self.config["azure"], name)
        elif self.config["provider"] == "oci":
            return oci_get_secret(self.config["oci"], name)
        return None

    def set_secret(self, name: str, value: str) -> str:
        if self.config["provider"] == "azure":
            return azure_set_secret(self.config["azure"], name, value)
        elif self.config["provider"] == "oci":
            return oci_set_secret(self.config["oci"], name, value)
        raise VaultError("No active vault provider.")

    def resolve_ref(self, ref: Optional[str]) -> Optional[str]:
        if ref and ref.startswith("kv:"):
            return self.get_secret(ref[3:])
        return ref

    def test_connection(self) -> Dict[str, Any]:
        try:
            if self.config["provider"] == "azure":
                result = azure_get_secret(self.config["azure"], "test-secret")
                if result is not None:
                    return {
                        "ok": True,
                        "provider": "azure",
                        "message": "Azure Vault connection successful.",
                    }
            elif self.config["provider"] == "oci":
                result = oci_get_secret(self.config["oci"], "test-secret")
                if result is not None:
                    return {
                        "ok": True,
                        "provider": "oci",
                        "message": "OCI Vault connection successful.",
                    }
            return {
                "ok": False,
                "provider": self.config["provider"],
                "message": "No active vault provider or test failed.",
            }
        except Exception as e:
            return {
                "ok": False,
                "provider": self.config["provider"],
                "message": str(e),
            }


def vault_from_env() -> CloudVault:
    return CloudVault()
