"""Pure-Python RFC 6238 TOTP helper and persistent auth state (no extra dependencies).

Handles:
- Secret generation (Base32) & otpauth:// provisioning URI for Google Authenticator,
  Apple Passwords, Authy, 1Password, etc.
- 6-digit TOTP code verification with ±1 time-step clock skew tolerance.
- Server-side storage of TOTP secrets and pending signup approvals in
  ``storage/auth_state.json`` so no schema migration is required on existing
  PostgreSQL/Supabase or SQLite databases.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import struct
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

from app.core.config import settings

_LOCK = threading.Lock()
_STATE_FILE = "auth_state.json"


def generate_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _normalize_b32(secret: str) -> bytes:
    clean = secret.strip().replace(" ", "").upper()
    pad = (-len(clean)) % 8
    return base64.b32decode(clean + ("=" * pad), casefold=True)


def totp_at(secret: str, timestamp: float | None = None, step: int = 30, digits: int = 6) -> str:
    key = _normalize_b32(secret)
    counter = int((timestamp if timestamp is not None else time.time()) // step)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(code % (10**digits)).zfill(digits)


def verify_totp(secret: str, code: str, window: int = 1, step: int = 30) -> bool:
    clean = (code or "").strip().replace(" ", "")
    if not clean.isdigit() or len(clean) != 6:
        return False
    now = time.time()
    for delta in range(-window, window + 1):
        candidate = totp_at(secret, now + delta * step, step=step)
        if hmac.compare_digest(candidate, clean):
            return True
    return False


def provisioning_uri(secret: str, email: str, issuer: str = "GrowGuide Foundry") -> str:
    label = quote(f"{issuer}:{email}")
    return f"otpauth://totp/{label}?secret={secret}&issuer={quote(issuer)}&algorithm=SHA1&digits=6&period=30"


# --- Persistent sidecar state -----------------------------------------------

def _state_path() -> Path:
    return Path(settings.storage_local_root) / _STATE_FILE


def _read_state() -> dict[str, Any]:
    path = _state_path()
    if not path.exists():
        return {"totp": {}, "pending_approvals": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {"totp": {}, "pending_approvals": []}
        data.setdefault("totp", {})
        data.setdefault("pending_approvals", [])
        return data
    except (OSError, ValueError):
        return {"totp": {}, "pending_approvals": []}


def _write_state(state: dict[str, Any]) -> None:
    path = _state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2), encoding="utf-8")


def set_user_totp(user_id: str, secret: str, enabled: bool) -> None:
    with _LOCK:
        state = _read_state()
        state["totp"][str(user_id)] = {"secret": secret, "enabled": enabled}
        _write_state(state)


def get_user_totp(user_id: str) -> dict[str, Any] | None:
    return _read_state()["totp"].get(str(user_id))


def mark_pending_approval(email: str) -> None:
    e = email.strip().lower()
    with _LOCK:
        state = _read_state()
        pending = set(state.get("pending_approvals", []))
        pending.add(e)
        state["pending_approvals"] = sorted(pending)
        _write_state(state)


def clear_pending_approval(email: str) -> None:
    e = email.strip().lower()
    with _LOCK:
        state = _read_state()
        pending = [x for x in state.get("pending_approvals", []) if x != e]
        state["pending_approvals"] = pending
        _write_state(state)


def is_pending_approval(email: str) -> bool:
    return email.strip().lower() in set(_read_state().get("pending_approvals", []))


def list_pending_emails() -> list[str]:
    return list(_read_state().get("pending_approvals", []))
