"""Sealed desktop runtime config (``desktop.pwb``) — not a human-editable JSON file."""

from __future__ import annotations

import hashlib
import hmac
import json
import zlib
from pathlib import Path

MAGIC = b'PWB1'
CFG_NAME = 'desktop.pwb'
LEGACY_NAME = 'desktop.json'


def _secret(app_name: str) -> bytes:
    material = f'pyweber.desktop.cfg.v1|{app_name or "Pyweber"}'.encode('utf-8')
    return hashlib.sha256(material).digest()


def _xor(data: bytes, key: bytes) -> bytes:
    return bytes(byte ^ key[index % len(key)] for index, byte in enumerate(data))


def seal_config(data: dict, *, app_name: str | None = None) -> bytes:
    name = str(app_name or data.get('name') or 'Pyweber')
    raw = json.dumps(data, separators=(',', ':'), sort_keys=True).encode('utf-8')
    packed = zlib.compress(raw, 9)
    key = _secret(name)
    body = _xor(packed, key)
    digest = hmac.new(key, MAGIC + name.encode('utf-8') + body, hashlib.sha256).digest()
    name_bytes = name.encode('utf-8')
    return MAGIC + len(name_bytes).to_bytes(2, 'big') + name_bytes + digest + body


def unseal_config(blob: bytes) -> dict:
    if len(blob) < 4 + 2 + 32 or blob[:4] != MAGIC:
        raise ValueError('Configuração desktop inválida.')
    name_len = int.from_bytes(blob[4:6], 'big')
    start = 6
    name = blob[start:start + name_len].decode('utf-8')
    digest = blob[start + name_len:start + name_len + 32]
    body = blob[start + name_len + 32:]
    key = _secret(name)
    expected = hmac.new(key, MAGIC + name.encode('utf-8') + body, hashlib.sha256).digest()
    if not hmac.compare_digest(digest, expected):
        raise ValueError('Configuração desktop alterada ou corrompida.')
    raw = zlib.decompress(_xor(body, key))
    data = json.loads(raw.decode('utf-8'))
    if not isinstance(data, dict):
        raise ValueError('Configuração desktop inválida.')
    return data


def write_sealed_config(path: Path, data: dict) -> Path:
    path.write_bytes(seal_config(data, app_name=str(data.get('name') or 'Pyweber')))
    return path


def read_desktop_config(root: Path) -> dict:
    sealed = root / CFG_NAME
    if sealed.is_file():
        # Tampering must fail closed — do not fall back to an empty config.
        return unseal_config(sealed.read_bytes())
    legacy = root / LEGACY_NAME
    if not legacy.is_file():
        return {}
    try:
        data = json.loads(legacy.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}

