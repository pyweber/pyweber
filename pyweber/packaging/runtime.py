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


REMOTE_PROOF_PATH = '/.well-known/pyweber-desktop.json'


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


def _as_host_list(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        items = [part.strip() for part in value.replace(';', ',').split(',')]
        return [item.lower().lstrip('.') for item in items if item.strip()]
    if isinstance(value, (list, tuple, set)):
        return [str(item).strip().lower().lstrip('.') for item in value if str(item).strip()]
    return []


def host_is_allowed(host: str, allowed_hosts: list[str]) -> bool:
    """Exact host match, or subdomain of an allowed parent domain."""
    candidate = (host or '').strip().lower().rstrip('.')
    if not candidate or not allowed_hosts:
        return False
    for allowed in allowed_hosts:
        parent = allowed.strip().lower().lstrip('.').rstrip('.')
        if not parent:
            continue
        if candidate == parent or candidate.endswith('.' + parent):
            return True
    return False


def fetch_remote_desktop_proof(url: str, *, timeout: float = 15.0) -> dict:
    """Load ``/.well-known/pyweber-desktop.json`` from the remote origin."""
    import ssl
    from urllib.error import HTTPError, URLError
    from urllib.request import Request, urlopen

    parsed = urlparse(normalize_remote_url(url))
    origin = f'{parsed.scheme}://{parsed.netloc}'
    proof_url = origin + REMOTE_PROOF_PATH
    request = Request(proof_url, headers={'User-Agent': 'PyweberDesktop/1.9'})
    context = ssl.create_default_context()
    try:
        with urlopen(request, timeout=timeout, context=context) as response:
            if getattr(response, 'status', 200) >= 400:
                raise ValueError(f'O servidor respondeu com o estado {response.status}.')
            body = response.read().decode('utf-8', errors='replace')
    except HTTPError as exc:
        raise ValueError(
            f'Não foi encontrado {REMOTE_PROOF_PATH} em {origin} (HTTP {exc.code}). '
            'Publique esse ficheiro no site que controla, ou declare o domínio em [build].allowed_hosts.'
        ) from exc
    except URLError as exc:
        raise ValueError(f'Não foi possível validar {origin}: ligação falhou.') from exc
    try:
        data = json.loads(body)
    except json.JSONDecodeError as exc:
        raise ValueError(f'{REMOTE_PROOF_PATH} em {origin} não é JSON válido.') from exc
    if not isinstance(data, dict):
        raise ValueError(f'{REMOTE_PROOF_PATH} em {origin} deve ser um objeto JSON.')
    token = data.get('pyweber_desktop', data.get('pyweber'))
    if token is not True and str(token).strip().lower() not in {'1', 'true', 'yes'}:
        raise ValueError(
            f'{REMOTE_PROOF_PATH} em {origin} não confirma pyweber_desktop=true.'
        )
    return data


def assert_remote_ownership(
    url: str,
    *,
    allowed_hosts=None,
    verify_remote: bool = True,
    allow_foreign_url: bool = False,
) -> str:
    """Ensure a remote desktop build targets a host we intend to wrap.

    Policy:
    - ``allow_foreign_url`` skips checks (explicit override).
    - If ``allowed_hosts`` is set, the URL host must match (or be a subdomain).
    - If ``allowed_hosts`` is empty, ``verify_remote`` must succeed via
      ``/.well-known/pyweber-desktop.json`` on that origin.
    - When both apply, a listed host can still be double-checked with
      ``verify_remote=true``.
    """
    normalized = normalize_remote_url(url)
    if allow_foreign_url:
        return normalized

    host = (urlparse(normalized).hostname or '').lower()
    allowed = _as_host_list(allowed_hosts)

    if allowed:
        if not host_is_allowed(host, allowed):
            raise ValueError(
                f'O domínio {host!r} não está em [build].allowed_hosts. '
                'Adicione o domínio que controla, ou use --allow-foreign-url apenas se tiver a certeza.'
            )
        if verify_remote:
            fetch_remote_desktop_proof(normalized)
        return normalized

    if verify_remote:
        fetch_remote_desktop_proof(normalized)
        return normalized

    raise ValueError(
        'Build remoto recusado: declare [build].allowed_hosts com o seu domínio, '
        f'publique {REMOTE_PROOF_PATH} no site (verify_remote), ou passe --allow-foreign-url.'
    )


def load_desktop_config(root: Path | None = None) -> dict:
    from pyweber.packaging.desktop_cfg import read_desktop_config

    return read_desktop_config(root or resource_root())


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


DEFAULT_WINDOW_WIDTH = 1200
DEFAULT_WINDOW_HEIGHT = 800


def _as_bool(value, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() not in {'0', 'false', 'no', 'off', ''}


def _as_positive_int(value, default: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return number if number > 0 else default


def _read_saved_port(app_name: str) -> int | None:
    path = user_data_dir(app_name) / 'desktop.port'
    if not path.is_file():
        return None
    try:
        port = int(path.read_text(encoding='utf-8').strip())
    except (OSError, ValueError):
        return None
    return port if 1 <= port <= 65535 else None


def _write_saved_port(app_name: str, port: int) -> None:
    folder = user_data_dir(app_name)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'desktop.port').write_text(str(int(port)), encoding='utf-8')
    except OSError:
        pass


def webview_storage_path(app_name: str) -> Path:
    """Per-app folder for WebView cookies / localStorage between launches."""
    path = user_data_dir(app_name) / 'webview'
    path.mkdir(parents=True, exist_ok=True)
    return path


def start_local_app(settings: dict) -> tuple[object, str]:
    """Start the local server on loopback and return (app runner, URL)."""
    from pyweber.config.config import config
    from pyweber.models.create_app import CreateApp

    os.environ['PYWEBER_DESKTOP_LOCAL'] = '1'
    config.reload()

    entry = str(settings.get('entry') or 'main.py')
    import_entry(entry)

    app_name = str(settings.get('name') or 'Pyweber')
    route = str(settings.get('route') or config.get('server', 'route') or '/')
    persist = _as_bool(settings.get('persist_session'), False)
    preferred = _as_positive_int(settings.get('port'), 0)
    if persist and not preferred:
        preferred = _read_saved_port(app_name) or 0
    runner = CreateApp(target=None, reload_mode=False, host=LOCAL_HOST, port=preferred, route=route)
    try:
        port = runner.start_background(host=LOCAL_HOST, port=preferred, route=route)
    except Exception:
        if preferred:
            runner = CreateApp(target=None, reload_mode=False, host=LOCAL_HOST, port=0, route=route)
            port = runner.start_background(host=LOCAL_HOST, port=0, route=route)
        else:
            raise
    if persist:
        _write_saved_port(app_name, port)
    url = f'http://{LOCAL_HOST}:{port}{route if route.startswith("/") else "/" + route}'
    return runner, url


def open_browser(url: str) -> None:
    webbrowser.open(url)
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        return


def work_area() -> tuple[int, int, int, int]:
    """Return the usable screen area as (x, y, width, height) in logical pixels."""
    work_x, work_y, work_w, work_h = 0, 0, 1280, 720
    if sys.platform != 'win32':
        try:
            import tkinter as tk

            root = tk.Tk()
            root.withdraw()
            work_w = max(640, int(root.winfo_screenwidth()))
            work_h = max(480, int(root.winfo_screenheight()))
            root.destroy()
        except Exception:
            pass
        return work_x, work_y, work_w, work_h

    try:
        import ctypes
        from ctypes import wintypes

        rect = wintypes.RECT()
        # SPI_GETWORKAREA — excludes taskbar and docked bars.
        ctypes.windll.user32.SystemParametersInfoW(48, 0, ctypes.byref(rect), 0)
        physical_w = max(640, rect.right - rect.left)
        physical_h = max(480, rect.bottom - rect.top)
        try:
            dpi = int(ctypes.windll.user32.GetDpiForSystem())
        except Exception:
            dpi = 96
        scale = max(dpi, 96) / 96
        work_x = int(rect.left / scale)
        work_y = int(rect.top / scale)
        work_w = int(physical_w / scale)
        work_h = int(physical_h / scale)
    except Exception:
        pass
    return work_x, work_y, work_w, work_h


def window_geometry(
    width: int | None = None,
    height: int | None = None,
    *,
    min_width: int | None = None,
    min_height: int | None = None,
) -> tuple[int, int, int, int, tuple[int, int]]:
    """Clamp and center the window inside the screen work area.

    Requested width/height are hard caps: the window never opens larger than
    the usable desktop, which is what was being ignored on Windows.
    """
    work_x, work_y, work_w, work_h = work_area()
    wanted_w = _as_positive_int(width, DEFAULT_WINDOW_WIDTH)
    wanted_h = _as_positive_int(height, DEFAULT_WINDOW_HEIGHT)
    # Keep a small margin so the frame/title bar stays fully on-screen.
    max_w = max(320, work_w - 48)
    max_h = max(240, work_h - 48)
    final_w = max(320, min(wanted_w, max_w))
    final_h = max(240, min(wanted_h, max_h))
    x = work_x + max(8, (work_w - final_w) // 2)
    y = work_y + max(8, (work_h - final_h) // 2)
    if y + final_h > work_y + work_h - 8:
        y = max(work_y + 8, work_y + work_h - final_h - 8)
    floor_w = _as_positive_int(min_width, min(640, final_w))
    floor_h = _as_positive_int(min_height, min(420, final_h))
    min_size = (min(floor_w, final_w), min(floor_h, final_h))
    return x, y, final_w, final_h, min_size


def open_window(
    title: str,
    url: str,
    icon: str | None = None,
    *,
    width: int | None = None,
    height: int | None = None,
    min_width: int | None = None,
    min_height: int | None = None,
    nav_chrome: str | None = None,
    persist_session: bool = False,
    version: str | None = None,
    update_url: str | None = None,
    shell_rev: str | None = None,
) -> None:
    try:
        import webview
    except ImportError:
        open_browser(url)
        return

    from pyweber.packaging.desktop_bridge import (
        DesktopJsApi,
        attach_desktop_bridge,
        normalize_nav_chrome,
    )

    webview.settings['ALLOW_DOWNLOADS'] = True
    webview.settings['OPEN_EXTERNAL_LINKS_IN_BROWSER'] = True
    chrome = normalize_nav_chrome(nav_chrome)
    api = DesktopJsApi(home_url=url, nav_chrome=chrome)
    x, y, final_w, final_h, min_size = window_geometry(
        width,
        height,
        min_width=min_width,
        min_height=min_height,
    )
    window_kwargs = {
        'title': title,
        'url': url,
        'x': x,
        'y': y,
        'width': final_w,
        'height': final_h,
        'min_size': min_size,
        'resizable': True,
        'text_select': True,
        'js_api': api,
    }
    window = webview.create_window(**window_kwargs)
    attach_desktop_bridge(window, home_url=url, nav_chrome=chrome, api=api)
    _wire_update_check(window, version=version, update_url=update_url, shell_rev=shell_rev)

    def _enforce_size():
        # WebView2/WinForms can ignore the initial height under DPI scaling.
        # Re-apply the clamped size once the native window is visible.
        if window is None:
            return
        try:
            if hasattr(window, 'set_window_size'):
                window.set_window_size(final_w, final_h)
            else:
                window.resize(final_w, final_h)
            window.move(x, y)
        except Exception:
            pass

    try:
        window.events.shown += _enforce_size
    except Exception:
        pass

    start_kwargs: dict = {
        # pywebview defaults to private_mode=True, which wipes cookies each launch.
        'private_mode': not bool(persist_session),
    }
    if persist_session:
        start_kwargs['storage_path'] = str(webview_storage_path(title))
    if icon and Path(icon).is_file():
        start_kwargs['icon'] = icon
    try:
        webview.start(**start_kwargs)
    except TypeError:
        # Older pywebview: drop unknown kwargs progressively.
        for key in ('icon', 'storage_path', 'private_mode'):
            start_kwargs.pop(key, None)
            try:
                webview.start(**start_kwargs)
                break
            except TypeError:
                continue
        else:
            webview.start()


def _wire_update_check(
    window,
    *,
    version: str | None,
    update_url: str | None,
    shell_rev: str | None = None,
) -> None:
    """Notify when a newer desktop *shell* is published (opt-in ``update_url``)."""
    current = str(version or '').strip()
    current_shell = str(shell_rev or '').strip()
    endpoint = str(update_url or '').strip()
    if not endpoint or not (current or current_shell):
        return

    def _on_loaded():
        def _check():
            from pyweber.packaging.updates import fetch_update_info, update_available, update_banner_script

            info = fetch_update_info(endpoint)
            if not info or not update_available(info, current_version=current, current_shell=current_shell):
                return
            try:
                window.evaluate_js(update_banner_script(info))
            except Exception:
                pass

        threading.Thread(target=_check, daemon=True).start()

    try:
        window.events.loaded += _on_loaded
    except Exception:
        pass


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
            open_window(
                app_name,
                url,
                icon,
                width=_as_positive_int(loaded.get('width'), DEFAULT_WINDOW_WIDTH),
                height=_as_positive_int(loaded.get('height'), DEFAULT_WINDOW_HEIGHT),
                min_width=loaded.get('min_width'),
                min_height=loaded.get('min_height'),
                nav_chrome=loaded.get('nav_chrome'),
                persist_session=_as_bool(loaded.get('persist_session'), False),
                version=str(loaded.get('version') or ''),
                update_url=str(loaded.get('update_url') or ''),
                shell_rev=str(loaded.get('shell_rev') or ''),
            )
        else:
            open_browser(url)
    finally:
        if runner is not None:
            runner.http_server.stop()


def launch_from_cli(
    file: str = 'main.py',
    url: str | None = None,
    browser: bool = False,
    name: str | None = None,
    nav_chrome: str | None = None,
    persist_session: bool | None = None,
) -> None:
    from pyweber.packaging.desktop_bridge import normalize_nav_chrome

    settings = {
        'name': name or Path.cwd().name,
        'entry': file,
        'mode': 'remote' if url else 'local',
        'url': url or '',
        'window': not browser,
        'route': '/',
        'nav_chrome': normalize_nav_chrome(nav_chrome),
    }
    if persist_session is not None:
        settings['persist_session'] = persist_session
    # Source preview uses the current project directory as the resource root.
    os.environ['PYWEBER_RESOURCE_ROOT'] = str(Path.cwd())
    launch(settings, use_window=not browser)
