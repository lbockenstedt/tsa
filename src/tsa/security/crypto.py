from __future__ import annotations
import os
import json
from pathlib import Path
from typing import Any, Optional
from cryptography.fernet import Fernet, MultiFernet, InvalidToken
from tsa.security.cloud_vault import CloudVault

ENC_PREFIX = "TSA_ENC_V1:"


def generate_fernet_key() -> str:
    return Fernet.generate_key().decode("ascii")


class FernetBox:
    def __init__(self, primary_key: str, previous_keys: list[str] | None = None):
        if not primary_key:
            raise ValueError("Primary key must be provided.")
        keys = [primary_key]
        if previous_keys:
            keys.extend(previous_keys)
        self._mf = MultiFernet([Fernet(k.encode()) for k in keys])
        self._primary = primary_key

    def encrypt_bytes(self, raw: bytes) -> bytes:
        return ENC_PREFIX.encode("ascii") + self._mf.encrypt(raw)

    def decrypt_bytes(self, blob: bytes) -> bytes:
        if blob.startswith(ENC_PREFIX.encode("ascii")):
            return self._mf.decrypt(blob[len(ENC_PREFIX.encode("ascii")):])
        return blob

    def encrypt_json(self, data: Any) -> bytes:
        raw = json.dumps(data, indent=2, sort_keys=True).encode("utf-8")
        return self.encrypt_bytes(raw)

    def decrypt_json(self, blob: bytes) -> Any:
        decrypted = self.decrypt_bytes(blob)
        return json.loads(decrypted.decode("utf-8"))

    def is_encrypted(self, blob: bytes) -> bool:
        return blob.startswith(ENC_PREFIX.encode("ascii"))


def load_fernet_box(key_dir: str | Path, vault: CloudVault | None = None) -> FernetBox:
    key_dir = Path(key_dir)
    key_dir.mkdir(parents=True, exist_ok=True)
    key_file = key_dir / ".fernet.key"

    raw_key = os.environ.get("TSA_FERNET_KEY", "").strip()
    if raw_key.startswith("kv:") and vault:
        resolved_key = vault.resolve_ref(raw_key)
        if resolved_key is None:
            raise RuntimeError("Failed to resolve key from vault.")
        raw_key = resolved_key
    elif not raw_key and vault and vault.active_provider() != "none":
        raw_key = vault.get_secret(os.environ.get("TSA_FERNET_VAULT_SECRET", "tsa-fernet-key"))

    if not raw_key:
        if key_file.exists():
            raw_key = key_file.read_text()
        else:
            raw_key = generate_fernet_key()
            fd = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="ascii") as f:
                f.write(raw_key)

    previous_keys = os.environ.get("TSA_FERNET_PREVIOUS_KEYS", "").strip().split(",")
    if previous_keys == [""]:
        previous_keys = []

    return FernetBox(raw_key, previous_keys)
