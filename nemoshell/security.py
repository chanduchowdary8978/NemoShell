from __future__ import annotations
import os
import re
from pathlib import Path
from platformdirs import user_config_dir

SERVICE = "NemoShell"

def store_api_key(provider: str, key: str) -> None:
    if not key:
        return
    try:
        import keyring
        keyring.set_password(SERVICE, provider, key)
    except Exception:
        # Fallback is intentionally not plaintext persistence.
        raise RuntimeError("Windows Credential Manager is unavailable. Install keyring or use a temporary environment variable.")

def get_api_key(provider: str) -> str:
    try:
        import keyring
        return keyring.get_password(SERVICE, provider) or ""
    except Exception:
        return os.getenv("NEMOSHELL_API_KEY", "")

def delete_api_key(provider: str) -> None:
    try:
        import keyring
        keyring.delete_password(SERVICE, provider)
    except Exception:
        pass

def is_within_roots(path: Path, roots: list[str]) -> bool:
    try:
        resolved = path.resolve()
        for root in roots:
            try:
                resolved.relative_to(Path(root).resolve())
                return True
            except ValueError:
                continue
        return False
    except Exception:
        return False

def safe_leaf_name(value: str) -> bool:
    return bool(value) and value not in {".", ".."} and not any(c in value for c in '<>:"|?*')
