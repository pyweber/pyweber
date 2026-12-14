"""Prepare project sources and make packaged modules harder to read."""

from __future__ import annotations

import compileall
import os
import py_compile
import shutil
import subprocess
import sys
from pathlib import Path

from pyweber.packaging.integrity import PROTECTED_DIR, write_manifest

SKIP_DIRS = frozenset({
    '.venv', 'venv', 'site-packages', 'dist-packages', '__pycache__',
    '.git', 'node_modules', 'build', 'dist', '.eggs', '.tox', '.pytest_cache',
})

DEFAULT_INCLUDE = ('templates', 'src', '.pyweber', 'static', 'assets')


def _ignored(path: Path, root: Path) -> bool:
    try:
        relative = path.relative_to(root)
    except ValueError:
        return True
    return any(part in SKIP_DIRS for part in relative.parts)


def stage_project(source: Path, destination: Path, include: list[str] | None = None) -> Path:
    """Copy the project into a clean staging directory."""
    source = source.resolve()
    if destination.exists():
        shutil.rmtree(destination)
    destination.mkdir(parents=True)

    wanted = list(include or DEFAULT_INCLUDE)

    for item in source.iterdir():
        if item.name in SKIP_DIRS or item.name.startswith('.'):
            if item.name != '.pyweber':
                continue
        if item.is_file() and item.suffix in {'.py', '.toml', '.json', '.env'}:
            shutil.copy2(item, destination / item.name)
        elif item.is_dir() and (item.name in wanted or _is_package(item)):
            _copy_tree(item, destination / item.name, source)

    for name in wanted:
        origin = source / name
        target = destination / name
        if origin.exists() and not target.exists():
            if origin.is_dir():
                _copy_tree(origin, target, source)
            elif origin.is_file():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(origin, target)

    return destination


def _is_package(path: Path) -> bool:
    if not path.is_dir() or path.name in SKIP_DIRS:
        return False
    return (path / '__init__.py').is_file() or any(path.glob('*.py'))


def _copy_tree(origin: Path, target: Path, root: Path) -> None:
    def ignore(directory: str, names: list[str]) -> set[str]:
        skipped = set()
        current = Path(directory)
        for name in names:
            if name in SKIP_DIRS or name == '__pycache__':
                skipped.add(name)
            elif _ignored(current / name, root) and (current / name).is_dir():
                skipped.add(name)
        return skipped

    shutil.copytree(origin, target, ignore=ignore, dirs_exist_ok=True)


def project_python_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for path in root.rglob('*.py'):
        if any(part in SKIP_DIRS for part in path.relative_to(root).parts):
            continue
        files.append(path)
    return files


def protect_bytecode(stage: Path) -> list[Path]:
    """Compile project modules with optimize=2 and keep bytecode copies for verification."""
    protected_root = stage / PROTECTED_DIR
    protected_root.mkdir(parents=True, exist_ok=True)
    compiled: list[Path] = []

    for source in project_python_files(stage):
        if PROTECTED_DIR in source.parts:
            continue
        relative = source.relative_to(stage)
        target = protected_root / relative.with_suffix('.pyc')
        target.parent.mkdir(parents=True, exist_ok=True)
        py_compile.compile(
            str(source),
            cfile=str(target),
            doraise=True,
            optimize=2,
        )
        compiled.append(target)

    compileall.compile_dir(str(stage), quiet=1, optimize=2, force=True)
    return compiled


def protect_native(stage: Path) -> list[Path]:
    """Compile project modules to extension modules with Nuitka."""
    if shutil.which('nuitka') is None and not _nuitka_module_available():
        raise RuntimeError(
            'Nuitka não está instalado. Instale com: pip install "pyweber[build-native]"'
        )

    protected_root = stage / PROTECTED_DIR
    protected_root.mkdir(parents=True, exist_ok=True)
    produced: list[Path] = []

    for source in project_python_files(stage):
        if source.name == 'pyweber_desktop_entry.py' or PROTECTED_DIR in source.parts:
            continue
        output_dir = source.parent
        command = [
            sys.executable,
            '-m',
            'nuitka',
            '--module',
            '--remove-output',
            f'--output-dir={output_dir}',
            str(source),
        ]
        subprocess.check_call(command, cwd=str(stage))
        matches = list(output_dir.glob(source.stem + '*.pyd')) + list(output_dir.glob(source.stem + '*.so'))
        if not matches:
            raise RuntimeError(f'O Nuitka não gerou o módulo compilado de {source.name}.')
        for match in matches:
            copied = protected_root / match.name
            shutil.copy2(match, copied)
            produced.append(copied)
        source.unlink(missing_ok=True)

    if not produced:
        return protect_bytecode(stage)
    return produced


def _nuitka_module_available() -> bool:
    try:
        import nuitka  # noqa: F401
        return True
    except ImportError:
        return False


def strip_project_sources(stage: Path, keep: set[str] | None = None) -> None:
    """Remove readable project sources after bytecode has been produced.

    The launcher stays as source so the freezer can start it. Imported project
    modules are loaded from bytecode by a finder installed at startup.
    """
    kept = keep or {'pyweber_desktop_entry.py'}
    cache = stage / 'pyweber_modules'
    cache.mkdir(exist_ok=True)

    for source in project_python_files(stage):
        if source.name in kept or PROTECTED_DIR in source.parts:
            continue
        relative = source.relative_to(stage)
        target = cache / relative.with_suffix('.pyc')
        target.parent.mkdir(parents=True, exist_ok=True)
        py_compile.compile(str(source), cfile=str(target), doraise=True, optimize=2)
        source.unlink()


def strip_dependency_sources(dist_dir: Path) -> None:
    """Drop copied dependency sources when a compiled counterpart can replace them.

    PyInstaller already stores imported modules as bytecode. Files copied with
    collect-all stay readable, which is the case of ``webview/*.py``.
    """
    if not dist_dir.exists():
        return
    for source in dist_dir.rglob('*.py'):
        if source.name.startswith('hook-'):
            continue
        compiled = source.with_suffix('.pyc')
        try:
            py_compile.compile(str(source), cfile=str(compiled), doraise=True, optimize=2)
            source.unlink()
        except (OSError, py_compile.PyCompileError):
            continue


def write_protection_manifest(stage: Path, files: list[Path]) -> Path:
    protected_root = stage / PROTECTED_DIR
    protected_root.mkdir(parents=True, exist_ok=True)
    return write_manifest(protected_root, files)


def apply_protection(stage: Path, mode: str) -> Path:
    mode = (mode or 'bytecode').strip().lower()
    if mode == 'native':
        files = protect_native(stage)
    elif mode == 'bytecode':
        files = protect_bytecode(stage)
    else:
        raise ValueError(f'Modo de protecção desconhecido: {mode}')
    return write_protection_manifest(stage, files)
