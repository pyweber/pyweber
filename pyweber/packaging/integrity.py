"""Integrity manifest for packaged project modules."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

MANIFEST_NAME = 'pyweber_integrity.json'
PROTECTED_DIR = 'pyweber_protected'


class IntegrityError(RuntimeError):
    """Raised when a packaged module no longer matches the build manifest."""


def file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(65536), b''):
            digest.update(chunk)
    return digest.hexdigest()


def build_manifest(root: Path, files: list[Path]) -> dict[str, str]:
    manifest: dict[str, str] = {}
    root = root.resolve()
    for path in files:
        resolved = path.resolve()
        if not resolved.is_file():
            continue
        try:
            relative = resolved.relative_to(root).as_posix()
        except ValueError:
            relative = resolved.name
        manifest[relative] = file_digest(resolved)
    return manifest


def write_manifest(root: Path, files: list[Path]) -> Path:
    target = root / MANIFEST_NAME
    payload = {'algorithm': 'sha256', 'files': build_manifest(root, files)}
    target.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding='utf-8')
    return target


def verify_manifest(root: Path | None = None) -> None:
    """Fail startup when a listed protected file is missing or changed."""
    from pyweber.packaging.paths import resource_root

    base = Path(root) if root is not None else resource_root()
    manifest_path = base / MANIFEST_NAME
    if not manifest_path.is_file():
        nested = base / PROTECTED_DIR / MANIFEST_NAME
        if nested.is_file():
            manifest_path = nested
            base = nested.parent
        else:
            return

    try:
        payload = json.loads(manifest_path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as exc:
        raise IntegrityError('O manifesto de integridade não pôde ser lido.') from exc

    files = payload.get('files') or {}
    if not isinstance(files, dict):
        raise IntegrityError('O manifesto de integridade é inválido.')

    for relative, expected in files.items():
        path = base / relative
        if not path.is_file():
            # Manifest paths are stored relative to the staging root.
            alt = base.parent / relative if base.name == PROTECTED_DIR else base / PROTECTED_DIR / relative
            path = path if path.is_file() else alt
        if not path.is_file():
            raise IntegrityError(f'Ficheiro protegido em falta: {relative}')
        if file_digest(path) != expected:
            raise IntegrityError(f'Ficheiro protegido alterado: {relative}')
