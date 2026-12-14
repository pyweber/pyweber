"""Resolve project files for source runs and frozen desktop builds."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def is_frozen() -> bool:
    """True when the process is running from a frozen executable."""
    return bool(getattr(sys, 'frozen', False))


def packaged_runtime() -> bool:
    """True when files should be resolved from the bundled resource root."""
    return is_frozen() or bool(os.environ.get('PYWEBER_RESOURCE_ROOT'))


def resource_root() -> Path:
    """Directory that holds bundled templates, static files and config."""
    override = os.environ.get('PYWEBER_RESOURCE_ROOT')
    if override:
        return Path(override)

    if is_frozen():
        meipass = getattr(sys, '_MEIPASS', None)
        if meipass:
            return Path(meipass)

        executable = Path(sys.executable).resolve()
        if sys.platform == 'darwin' and executable.parent.name == 'MacOS':
            resources = executable.parent.parent / 'Resources'
            if resources.is_dir():
                return resources

        internal = executable.parent / '_internal'
        if internal.is_dir():
            return internal
        return executable.parent

    return Path.cwd()


def user_data_dir(app_name: str | None = None) -> Path:
    """Per-user writable directory for secrets, databases and uploads."""
    name = app_name or os.environ.get('PYWEBER_APP_NAME') or 'Pyweber'
    safe = ''.join(ch if ch.isalnum() or ch in {'-', '_', ' '} else '_' for ch in name).strip() or 'Pyweber'

    if sys.platform == 'win32':
        base = Path(os.environ.get('APPDATA') or (Path.home() / 'AppData' / 'Roaming'))
    elif sys.platform == 'darwin':
        base = Path.home() / 'Library' / 'Application Support'
    else:
        base = Path(os.environ.get('XDG_DATA_HOME') or (Path.home() / '.local' / 'share'))

    path = base / safe
    return path


def resolve_existing(path: str | Path) -> Path | None:
    """Return the first existing candidate for a project-relative path."""
    candidate = Path(path)
    checks: list[Path] = []

    if candidate.is_absolute():
        checks.append(candidate)
    else:
        checks.append(Path.cwd() / candidate)
        checks.append(candidate)
        if packaged_runtime():
            checks.append(resource_root() / candidate)

    seen: set[str] = set()
    for item in checks:
        key = str(item)
        if key in seen:
            continue
        seen.add(key)
        try:
            if item.exists():
                return item
        except OSError:
            continue
    return None


def resolve_read_path(path: str | Path) -> Path:
    """Path used to read a project file, preferring an existing candidate."""
    found = resolve_existing(path)
    if found is not None:
        return found
    candidate = Path(path)
    if candidate.is_absolute() or not packaged_runtime():
        return candidate
    return resource_root() / candidate
