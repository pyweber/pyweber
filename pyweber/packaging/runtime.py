"""Launch a packaged or source Pyweber application as a desktop window."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import secrets
import sys
import threading
import time
import webbrowser
from pathlib import Path
from urllib.parse import urlparse

from pyweber.packaging.integrity import verify_manifest
from pyweber.packaging.paths import is_frozen, resource_root, user_data_dir

LOCAL_HOST = '127.0.0.1'


def normalize_remote_url(value: str) -> str:
    """Accept https URLs, and http only for loopback development hosts."""
    url = (value or '').strip().rstrip('/')
    if not url:
        raise ValueError('Indique o endereço da aplicação.')
    if '://' not in url:
        url = 'https://' + url
    parsed = urlparse(url)
    if parsed.scheme not in {'http', 'https'} or not parsed.netloc:
        raise ValueError('O endereço deve incluir o esquema e o domínio.')
    host = (parsed.hostname or '').lower()
    if parsed.scheme != 'https' and host not in {'127.0.0.1', 'localhost'}:
        raise ValueError('O modo remoto deve usar https:// fora de localhost.')
    path = parsed.path.rstrip('/')
    return f'{parsed.scheme}://{parsed.netloc}{path}'


def load_desktop_config(root: Path | None = None) -> dict:
    base = root or resource_root()
    path = base / 'desktop.json'
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def ensure_local_secret(app_name: str) -> str:
    """Create the local session key on first run and reuse it afterwards."""
    folder = user_data_dir(app_name)
    folder.mkdir(parents=True, exist_ok=True)
    secret_file = folder / 'session.key'
    if secret_file.is_file():
        stored = secret_file.read_text(encoding='utf-8').strip()
        if len(stored) >= 32:
            os.environ['PYWEBER_SECRET_KEY'] = stored
            return stored
    secret = secrets.token_hex(32)
    secret_file.write_text(secret, encoding='utf-8')
    os.environ['PYWEBER_SECRET_KEY'] = secret
    return secret


def install_bytecode_finder(root: Path | None = None) -> None:
    """Import stripped project modules from the compiled cache."""
    base = (root or resource_root()) / 'pyweber_modules'
    if not base.is_dir():
        return
    if any(isinstance(finder, _BytecodeFinder) for finder in sys.meta_path):
        return
    sys.meta_path.insert(0, _BytecodeFinder(base))


class _BytecodeFinder:
    def __init__(self, base: Path):
        self.base = base

    def find_spec(self, fullname, path, target=None):
        parts = fullname.split('.')
        module_file = self.base.joinpath(*parts).with_suffix('.pyc')
        package_file = self.base.joinpath(*parts, '__init__.pyc')
        if package_file.is_file():
            loader = importlib.machinery.SourcelessFileLoader(fullname, str(package_file))
            spec = importlib.util.spec_from_loader(fullname, loader, origin=str(package_file), is_package=True)
            if spec is not None:
                spec.submodule_search_locations = [str(package_file.parent)]
            return spec
        if module_file.is_file():
            loader = importlib.machinery.SourcelessFileLoader(fullname, str(module_file))
            return importlib.util.spec_from_loader(fullname, loader, origin=str(module_file))
        return None


def prepare_environment(settings: dict) -> Path:
    root = resource_root()
    app_name = str(settings.get('name') or 'Pyweber')
    os.environ['PYWEBER_APP_NAME'] = app_name
    os.environ['PYWEBER_RESOURCE_ROOT'] = str(root)
    os.environ['PYWEBER_DESKTOP'] = '1'
    os.environ['PYWEBER_RELOAD_MODE'] = 'False'
    os.environ.setdefault('PYWEBER_SERVER_HOST', LOCAL_HOST)

    data_dir = user_data_dir(app_name)
    data_dir.mkdir(parents=True, exist_ok=True)
    os.environ['PYWEBER_USER_DATA'] = str(data_dir)

    if str(root) not in sys.path:
        sys.path.insert(0, str(root))

    install_bytecode_finder(root)
    return root


def import_entry(entry: str):
    module_name = entry[:-3] if entry.endswith('.py') else entry
    module_name = module_name.replace('\\', '/').replace('/', '.').strip('.')
    os.environ['PYWEBER_ENTRY_MODULE'] = module_name.split('.')[0] if '.' not in module_name else module_name
    # The app instance lives on the entry module, which may be nested.
    os.environ['PYWEBER_ENTRY_MODULE'] = module_name
    return importlib.import_module(module_name)


def start_local_app(settings: dict) -> tuple[object, str]:
    """Start the local server on loopback and return (app runner, URL)."""
    from pyweber.config.config import config
    from pyweber.models.create_app import CreateApp

    os.environ['PYWEBER_DESKTOP_LOCAL'] = '1'
    config.reload()

    entry = str(settings.get('entry') or 'main.py')
    import_entry(entry)

    route = str(settings.get('route') or config.get('server', 'route') or '/')
    runner = CreateApp(target=None, reload_mode=False, host=LOCAL_HOST, port=0, route=route)
    port = runner.start_background(host=LOCAL_HOST, port=0, route=route)
    url = f'http://{LOCAL_HOST}:{port}{route if route.startswith("/") else "/" + route}'
    return runner, url


def open_browser(url: str) -> None:
    webbrowser.open(url)
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        return


def open_window(title: str, url: str, icon: str | None = None) -> None:
    try:
        import webview
    except ImportError:
        open_browser(url)
        return

    webview.settings['ALLOW_DOWNLOADS'] = True
    window_kwargs = {
        'title': title,
        'url': url,
        'width': 1200,
        'height': 800,
        'resizable': True,
        'text_select': True,
    }
    webview.create_window(**window_kwargs)
    start_kwargs = {}
    if icon and Path(icon).is_file():
        start_kwargs['icon'] = icon
    try:
        webview.start(**start_kwargs)
    except TypeError:
        webview.start()


def resolve_icon(settings: dict, root: Path) -> str | None:
    candidates = []
    configured = settings.get('icon')
    if configured:
        candidates.append(root / str(configured))
        candidates.append(Path(str(configured)))
    candidates.extend([
        root / 'icon.ico',
        user_data_dir(str(settings.get('name') or 'Pyweber')) / 'icon.ico',
    ])
    for path in candidates:
        if path.is_file():
            return str(path)
    return None


def launch(settings: dict | None = None, *, use_window: bool | None = None) -> None:
    """Start the desktop application in local or remote mode."""
    root = resource_root()
    loaded = load_desktop_config(root)
    if settings:
        loaded.update({key: value for key, value in settings.items() if value is not None})

    prepare_environment(loaded)
    if is_frozen() or (root / 'pyweber_integrity.json').exists() or (root / 'pyweber_protected').exists():
        verify_manifest(root)

    app_name = str(loaded.get('name') or 'Pyweber')
    mode = str(loaded.get('mode') or 'local').strip().lower()
    remote_url = str(loaded.get('url') or '').strip()
    if remote_url:
        mode = 'remote'

    window = loaded.get('window', True) if use_window is None else use_window
    if isinstance(window, str):
        window = window.strip().lower() not in {'0', 'false', 'no', 'browser'}

    runner = None
    if mode == 'remote':
        url = normalize_remote_url(remote_url)
    else:
        ensure_local_secret(app_name)
        # Writable working files live with the user; reads still resolve from resources.
        try:
            os.chdir(user_data_dir(app_name))
        except OSError:
            pass
        from pyweber.config.config import config
        config.reload()
        runner, url = start_local_app(loaded)

    icon = resolve_icon(loaded, resource_root())
    try:
        if window:
            open_window(app_name, url, icon)
        else:
            open_browser(url)
    finally:
        if runner is not None:
            runner.http_server.stop()


def launch_from_cli(file: str = 'main.py', url: str | None = None, browser: bool = False, name: str | None = None) -> None:
    settings = {
        'name': name or Path.cwd().name,
        'entry': file,
        'mode': 'remote' if url else 'local',
        'url': url or '',
        'window': not browser,
        'route': '/',
    }
    # Source preview uses the current project directory as the resource root.
    os.environ['PYWEBER_RESOURCE_ROOT'] = str(Path.cwd())
    launch(settings, use_window=not browser)
