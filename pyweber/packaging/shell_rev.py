"""Identity of the desktop *window shell* (chrome), independent of the app version."""

from __future__ import annotations

import hashlib

# Bump when window structure changes even if app version stays the same.
SHELL_ABI = 2


def framework_version() -> str:
    try:
        from importlib.metadata import version

        return version('pyweber')
    except Exception:
        return '0'


def compute_shell_rev(settings: dict | None = None) -> str:
    data = settings or {}
    payload = '|'.join([
        framework_version(),
        str(SHELL_ABI),
        str(data.get('nav_chrome') or 'shortcuts'),
        str(data.get('persist_session') or False),
        str(data.get('width') or ''),
        str(data.get('height') or ''),
        str(data.get('window') if data.get('window') is not None else True),
    ])
    digest = hashlib.sha256(payload.encode('utf-8')).hexdigest()[:12]
    return f'{framework_version()}.{SHELL_ABI}.{digest}'
