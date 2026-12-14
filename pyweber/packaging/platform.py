"""Platform-specific PyInstaller commands and output locations."""

from __future__ import annotations

import sys
from pathlib import Path


def current_platform() -> str:
    if sys.platform == 'win32':
        return 'windows'
    if sys.platform == 'darwin':
        return 'macos'
    return 'linux'


def output_artifact(dist_dir: Path, name: str, platform: str | None = None, onefile: bool = False) -> Path:
    """Return the expected build product for the target platform."""
    system = platform or current_platform()
    if system == 'macos':
        return dist_dir / f'{name}.app'
    if onefile:
        suffix = '.exe' if system == 'windows' else ''
        return dist_dir / f'{name}{suffix}'
    return dist_dir / name


def pyinstaller_command(
    *,
    name: str,
    entry: Path,
    stage: Path,
    dist_dir: Path,
    work_dir: Path,
    icon: Path | None = None,
    onefile: bool = False,
    windowed: bool = True,
    hidden_imports: list[str] | None = None,
    datas: list[tuple[Path, str]] | None = None,
    platform: str | None = None,
) -> list[str]:
    """Build the PyInstaller argument list for the current desktop platform."""
    system = platform or current_platform()
    command = [
        sys.executable,
        '-m',
        'PyInstaller',
        '--noconfirm',
        '--clean',
        '--name',
        name,
        '--distpath',
        str(dist_dir),
        '--workpath',
        str(work_dir),
        '--specpath',
        str(work_dir),
        '--optimize',
        '2',
        '--collect-data',
        'pyweber',
        '--collect-submodules',
        'pyweber',
    ]
    if onefile:
        command.append('--onefile')
    else:
        command.append('--onedir')
    if windowed:
        command.append('--windowed')
    if icon is not None and icon.is_file():
        command.extend(['--icon', str(icon)])
    if system == 'linux':
        command.extend(['--collect-all', 'webview'])

    for module in hidden_imports or []:
        command.extend(['--hidden-import', module])

    separator = ';' if system == 'windows' else ':'
    for source, dest in datas or []:
        command.extend(['--add-data', f'{source}{separator}{dest}'])

    command.append(str(entry))
    return command


def hidden_imports_for(stage: Path) -> list[str]:
    names: list[str] = []
    for path in stage.rglob('*.py'):
        if any(part in {'pyweber_protected', 'pyweber_modules', '__pycache__'} for part in path.parts):
            continue
        relative = path.relative_to(stage).with_suffix('')
        parts = list(relative.parts)
        if parts[-1] == '__init__':
            parts = parts[:-1]
        if parts:
            names.append('.'.join(parts))
    return sorted(set(names))
