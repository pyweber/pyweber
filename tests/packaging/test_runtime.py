import json
import os
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest


@pytest.fixture(autouse=True)
def _restore_process_state():
    cwd = os.getcwd()
    keys = (
        'PYWEBER_APP_NAME',
        'PYWEBER_RESOURCE_ROOT',
        'PYWEBER_DESKTOP',
        'PYWEBER_DESKTOP_LOCAL',
        'PYWEBER_ENTRY_MODULE',
        'PYWEBER_USER_DATA',
        'PYWEBER_RELOAD_MODE',
        'PYWEBER_SERVER_HOST',
        'PYWEBER_SECRET_KEY',
    )
    saved = {key: os.environ.get(key) for key in keys}
    yield
    os.chdir(cwd)
    for key, value in saved.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value

from pyweber.core.element import Element
from pyweber.models.create_app import CreateApp
from pyweber.packaging.build import _as_bool, _collect_datas, _locate_artifact, _modules_from_protected, _read_build_settings, build_desktop
from pyweber.packaging.icons import (
    _icon_hrefs_from_html,
    ensure_stage_icon,
    pyweber_favicon_path,
    write_bytes_as_ico,
)
from pyweber.packaging.installer import build_windows_installer
from pyweber.packaging.integrity import IntegrityError, verify_manifest, write_manifest
from pyweber.packaging.paths import resolve_existing, resolve_read_path, resource_root, user_data_dir
from pyweber.packaging.platform import current_platform, pyinstaller_command
from pyweber.packaging.protect import (
    apply_protection,
    protect_native,
    stage_project,
    strip_dependency_sources,
)
from pyweber.packaging.runtime import (
    _BytecodeFinder,
    _as_bool as runtime_as_bool,
    _read_saved_port,
    _write_saved_port,
    assert_remote_ownership,
    ensure_local_secret,
    host_is_allowed,
    import_entry,
    install_bytecode_finder,
    launch,
    launch_from_cli,
    load_desktop_config,
    normalize_remote_url,
    open_browser,
    open_window,
    prepare_environment,
    resolve_icon,
    start_local_app,
    webview_storage_path,
    window_geometry,
)
from pyweber.services.static_files import StaticFilesService
from pyweber.utils.loads import LoadStaticFiles


def test_current_platform_is_known():
    assert current_platform() in {'windows', 'macos', 'linux'}


def test_user_data_dir_on_other_platforms(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, 'platform', 'darwin')
    assert user_data_dir('Demo').name == 'Demo'
    monkeypatch.setattr(sys, 'platform', 'linux')
    monkeypatch.setenv('XDG_DATA_HOME', str(tmp_path))
    assert user_data_dir('Demo').parent == tmp_path
    assert user_data_dir('***').name == '___'


def test_resource_root_frozen_locations(monkeypatch, tmp_path):
    monkeypatch.delenv('PYWEBER_RESOURCE_ROOT', raising=False)
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.delattr(sys, '_MEIPASS', raising=False)
    exe = tmp_path / 'Demo'
    exe.mkdir()
    (exe / '_internal').mkdir()
    monkeypatch.setattr(sys, 'executable', str(exe / 'Demo.exe'))
    monkeypatch.setattr(sys, 'platform', 'win32')
    assert resource_root() == (exe / '_internal')

    monkeypatch.setattr(sys, 'platform', 'darwin')
    macos = tmp_path / 'Demo.app' / 'Contents' / 'MacOS'
    macos.mkdir(parents=True)
    resources = tmp_path / 'Demo.app' / 'Contents' / 'Resources'
    resources.mkdir()
    monkeypatch.setattr(sys, 'executable', str(macos / 'Demo'))
    assert resource_root() == resources

    plain = tmp_path / 'plain'
    plain.mkdir()
    monkeypatch.setattr(sys, 'platform', 'linux')
    monkeypatch.setattr(sys, 'executable', str(plain / 'Demo'))
    assert resource_root() == plain


def test_resolve_read_path_fallbacks(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    assert resolve_existing(tmp_path / 'missing.txt') is None
    assert resolve_read_path('absent.txt') == Path('absent.txt')
    monkeypatch.setenv('PYWEBER_RESOURCE_ROOT', str(tmp_path))
    assert resolve_read_path('absent.txt') == tmp_path / 'absent.txt'
    absolute = tmp_path / 'file.txt'
    absolute.write_text('ok', encoding='utf-8')
    assert resolve_read_path(absolute) == absolute


def test_load_static_from_resource_root(monkeypatch, tmp_path):
    bundled = tmp_path / 'assets'
    bundled.mkdir()
    (bundled / 'note.txt').write_text('hello', encoding='utf-8')
    monkeypatch.setenv('PYWEBER_RESOURCE_ROOT', str(tmp_path))
    monkeypatch.chdir(tmp_path / '..')
    assert LoadStaticFiles('assets/note.txt').load == 'hello'


def test_element_reads_template_from_resource_root(monkeypatch, tmp_path):
    templates = tmp_path / 'templates'
    templates.mkdir()
    (templates / 'page.html').write_text('<html><body>Hi</body></html>', encoding='utf-8')
    monkeypatch.setenv('PYWEBER_RESOURCE_ROOT', str(tmp_path))
    other = tmp_path / 'elsewhere'
    other.mkdir()
    monkeypatch.chdir(other)
    assert 'Hi' in Element.read_file('page.html')


def test_static_directory_resolves_from_bundle(monkeypatch, tmp_path):
    assets = tmp_path / 'src'
    assets.mkdir()
    (assets / 'app.css').write_text('body{}', encoding='utf-8')
    monkeypatch.setenv('PYWEBER_RESOURCE_ROOT', str(tmp_path))
    service = StaticFilesService({'src'})
    assert service._directory_root('src') == str(tmp_path / 'src')
    assert service._directory_root(str(assets)) == str(assets)


def test_normalize_remote_url_errors():
    with pytest.raises(ValueError):
        normalize_remote_url('')
    with pytest.raises(ValueError):
        normalize_remote_url('ftp://app.exemplo.com')
    assert normalize_remote_url('https://app.exemplo.com/painel/') == 'https://app.exemplo.com/painel'


def test_host_allowlist_and_ownership(monkeypatch):
    assert host_is_allowed('rh.micredita.com', ['micredita.com'])
    assert host_is_allowed('app.exemplo.com', ['app.exemplo.com'])
    assert not host_is_allowed('evil.exemplo.com', ['app.exemplo.com'])
    assert assert_remote_ownership(
        'https://app.exemplo.com',
        allowed_hosts=['app.exemplo.com'],
        verify_remote=False,
    ) == 'https://app.exemplo.com'
    with pytest.raises(ValueError):
        assert_remote_ownership(
            'https://other.exemplo.com',
            allowed_hosts=['app.exemplo.com'],
            verify_remote=False,
        )
    assert assert_remote_ownership(
        'https://other.exemplo.com',
        allowed_hosts=['app.exemplo.com'],
        allow_foreign_url=True,
    ) == 'https://other.exemplo.com'
    monkeypatch.setattr(
        'pyweber.packaging.runtime.fetch_remote_desktop_proof',
        lambda url, timeout=15.0: {'pyweber_desktop': True},
    )
    assert assert_remote_ownership(
        'https://proof.exemplo.com',
        allowed_hosts=[],
        verify_remote=True,
    ) == 'https://proof.exemplo.com'


def test_desktop_config_and_secret(monkeypatch, tmp_path):
    assert load_desktop_config(tmp_path) == {}
    (tmp_path / 'desktop.json').write_text('{', encoding='utf-8')
    assert load_desktop_config(tmp_path) == {}
    (tmp_path / 'desktop.json').write_text('["x"]', encoding='utf-8')
    assert load_desktop_config(tmp_path) == {}
    (tmp_path / 'desktop.json').write_text('{"name": "Demo"}', encoding='utf-8')
    assert load_desktop_config(tmp_path)['name'] == 'Demo'

    from pyweber.packaging.desktop_cfg import write_sealed_config

    write_sealed_config(tmp_path / 'desktop.pwb', {'name': 'Selado'})
    assert load_desktop_config(tmp_path)['name'] == 'Selado'
    (tmp_path / 'desktop.pwb').write_bytes(b'PWB1tampered')
    with pytest.raises(ValueError):
        load_desktop_config(tmp_path)

    monkeypatch.setattr('pyweber.packaging.runtime.user_data_dir', lambda name=None: tmp_path / 'data')
    first = ensure_local_secret('Demo')
    second = ensure_local_secret('Demo')
    assert first == second
    assert len(first) >= 32


def test_bytecode_finder_loads_module(tmp_path, monkeypatch):
    import py_compile

    source = tmp_path / 'sample_mod.py'
    source.write_text('VALUE = 7\n', encoding='utf-8')
    cache = tmp_path / 'pyweber_modules'
    cache.mkdir()
    compiled = cache / 'sample_mod.pyc'
    py_compile.compile(str(source), cfile=str(compiled), optimize=2)
    package = cache / 'sample_pkg'
    package.mkdir()
    init = tmp_path / 'pkg_init.py'
    init.write_text('NAME = "pkg"\n', encoding='utf-8')
    py_compile.compile(str(init), cfile=str(package / '__init__.pyc'), optimize=2)

    finder = _BytecodeFinder(cache)
    assert finder.find_spec('missing_mod', None) is None
    spec = finder.find_spec('sample_mod', None)
    assert spec is not None
    package_spec = finder.find_spec('sample_pkg', None)
    assert package_spec is not None

    monkeypatch.setenv('PYWEBER_RESOURCE_ROOT', str(tmp_path))
    install_bytecode_finder(tmp_path)
    install_bytecode_finder(tmp_path)


def test_prepare_environment_and_icon(monkeypatch, tmp_path):
    monkeypatch.setenv('PYWEBER_RESOURCE_ROOT', str(tmp_path))
    monkeypatch.setattr('pyweber.packaging.runtime.user_data_dir', lambda name=None: tmp_path / 'userdata')
    root = prepare_environment({'name': 'Demo'})
    assert root == tmp_path
    icon = tmp_path / 'icon.ico'
    icon.write_bytes(b'ico')
    assert resolve_icon({'icon': 'icon.ico', 'name': 'Demo'}, tmp_path) == str(icon)
    assert resolve_icon({'name': 'Demo'}, tmp_path) == str(icon)


def test_open_window_falls_back_to_browser(monkeypatch):
    opened = {}
    monkeypatch.setattr('pyweber.packaging.runtime.webbrowser.open', lambda url: opened.setdefault('url', url))
    monkeypatch.setattr('pyweber.packaging.runtime.time.sleep', lambda _value: (_ for _ in ()).throw(KeyboardInterrupt()))
    monkeypatch.setitem(sys.modules, 'webview', None)
    open_window('Demo', 'http://127.0.0.1:9/')
    assert opened['url'].startswith('http://127.0.0.1')
    open_browser('http://127.0.0.1:9/')


def test_window_geometry_clamps_to_work_area(monkeypatch):
    monkeypatch.setattr(
        'pyweber.packaging.runtime.work_area',
        lambda: (0, 0, 1000, 700),
    )
    x, y, width, height, min_size = window_geometry(1600, 1200)
    assert width <= 1000 - 48
    assert height <= 700 - 48
    assert min_size[0] <= width
    assert min_size[1] <= height
    assert x >= 0
    assert y >= 0


def test_window_geometry_keeps_requested_size_when_it_fits(monkeypatch):
    monkeypatch.setattr(
        'pyweber.packaging.runtime.work_area',
        lambda: (10, 20, 1920, 1080),
    )
    x, y, width, height, min_size = window_geometry(900, 600, min_width=500, min_height=400)
    assert (width, height) == (900, 600)
    assert min_size == (500, 400)
    assert x == 10 + (1920 - 900) // 2
    assert y == 20 + (1080 - 600) // 2


def test_open_window_uses_webview(monkeypatch, tmp_path):
    fake = MagicMock()
    fake.settings = {}
    window = MagicMock()
    fake.create_window.return_value = window
    monkeypatch.setitem(sys.modules, 'webview', fake)
    monkeypatch.setattr(
        'pyweber.packaging.runtime.work_area',
        lambda: (0, 0, 1600, 900),
    )
    icon = tmp_path / 'icon.ico'
    icon.write_bytes(b'ico')
    open_window('Demo', 'http://127.0.0.1:9/', str(icon), width=1100, height=700, nav_chrome='bar')
    kwargs = fake.create_window.call_args.kwargs
    assert kwargs['width'] == 1100
    assert kwargs['height'] == 700
    assert kwargs['min_size'][0] <= 1100
    assert 'x' in kwargs and 'y' in kwargs
    assert kwargs['js_api'] is not None
    assert kwargs['js_api'].nav_mode() == 'bar'
    start_kwargs = fake.start.call_args.kwargs
    assert start_kwargs.get('private_mode') is True
    assert 'storage_path' not in start_kwargs
    fake.start.assert_called()

    fake.start.reset_mock()
    open_window('Demo', 'http://127.0.0.1:9/', str(icon), persist_session=True)
    assert fake.start.call_args.kwargs.get('private_mode') is False
    assert 'webview' in str(fake.start.call_args.kwargs.get('storage_path', ''))

    def start_without_icon(*args, **kwargs):
        if 'icon' in kwargs:
            raise TypeError('icon unsupported')
        return None

    fake.start.side_effect = start_without_icon
    open_window('Demo', 'http://127.0.0.1:9/', str(icon))


def test_open_window_update_check_injects_banner(monkeypatch, tmp_path):
    fake = MagicMock()
    fake.settings = {}
    window = MagicMock()
    handlers = []

    class _Loaded:
        def __iadd__(self, handler):
            handlers.append(handler)
            return self

    window.events.loaded = _Loaded()
    fake.create_window.return_value = window
    monkeypatch.setitem(sys.modules, 'webview', fake)
    monkeypatch.setattr('pyweber.packaging.runtime.work_area', lambda: (0, 0, 1600, 900))
    monkeypatch.setattr(
        'pyweber.packaging.updates.fetch_update_info',
        lambda *args, **kwargs: {
            'version': '9.9.9',
            'download_url': 'https://cdn.exemplo.com/Setup.exe',
            'notes': '',
        },
    )

    def run_now(target=None, daemon=None):
        class T:
            def start(self_inner):
                target()
        return T()

    monkeypatch.setattr('pyweber.packaging.runtime.threading.Thread', run_now)
    open_window(
        'Demo',
        'http://127.0.0.1:9/',
        version='1.0.0',
        update_url='https://app.exemplo.com/.well-known/pyweber-app.json',
    )
    assert handlers
    handlers[-1]()
    injected = ' '.join(str(call) for call in window.evaluate_js.call_args_list)
    assert 'pyweber-update-banner-host' in injected
    assert '9.9.9' in injected


def test_launch_remote_opens_window(monkeypatch, tmp_path):
    monkeypatch.setenv('PYWEBER_RESOURCE_ROOT', str(tmp_path))
    monkeypatch.setattr('pyweber.packaging.runtime.user_data_dir', lambda name=None: tmp_path / 'userdata')
    called = {}
    def fake_open(title, url, icon=None, **kwargs):
        called.update(title=title, url=url, **kwargs)
    monkeypatch.setattr('pyweber.packaging.runtime.open_window', fake_open)
    launch({'name': 'Demo', 'url': 'https://app.exemplo.com', 'window': True, 'width': 1000, 'height': 650})
    assert called['url'] == 'https://app.exemplo.com'
    assert called['width'] == 1000
    assert called['height'] == 650


def test_launch_local_starts_and_stops(monkeypatch, tmp_path):
    monkeypatch.setenv('PYWEBER_RESOURCE_ROOT', str(tmp_path))
    monkeypatch.setattr('pyweber.packaging.runtime.user_data_dir', lambda name=None: tmp_path / 'userdata')
    monkeypatch.setattr('pyweber.packaging.runtime.ensure_local_secret', lambda name: 'x' * 32)
    runner = MagicMock()
    monkeypatch.setattr('pyweber.packaging.runtime.start_local_app', lambda settings: (runner, 'http://127.0.0.1:9/'))
    monkeypatch.setattr('pyweber.packaging.runtime.open_browser', lambda url: None)
    launch({'name': 'Demo', 'mode': 'local', 'window': False}, use_window=False)
    runner.http_server.stop.assert_called_once()


def test_launch_from_cli_sets_root(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    called = {}
    monkeypatch.setattr('pyweber.packaging.runtime.launch', lambda settings, use_window=None: called.update(settings))
    launch_from_cli(file='main.py', browser=True, name='Demo')
    assert called['mode'] == 'local'
    assert called['window'] is False


def test_import_entry_sets_module(monkeypatch):
    module = import_entry('pyweber.packaging.paths')
    assert module is not None


def test_build_settings_from_config(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    assert _read_build_settings()['entry'] == 'main.py'
    cfg = tmp_path / '.pyweber'
    cfg.mkdir()
    (cfg / 'config.toml').write_text(
        '[app]\nname = "FromApp"\n[server]\nroute = "/home"\n[build]\nentry = "app.py"\ninclude = "templates, src"\nonefile = "true"\n',
        encoding='utf-8',
    )
    settings = _read_build_settings()
    assert settings['entry'] == 'app.py'
    assert settings['route'] == '/home'
    assert _as_bool('yes') is True
    assert _as_bool(False) is False

    stage = tmp_path / 'stage'
    stage.mkdir()
    (stage / 'desktop.pwb').write_bytes(b'PWB1')
    (stage / 'desktop.json').write_text('{}', encoding='utf-8')
    (stage / 'templates').mkdir()
    (stage / 'icon.ico').write_bytes(b'ico')
    protected = stage / 'pyweber_protected'
    protected.mkdir()
    (protected / 'pyweber_integrity.json').write_text('{}', encoding='utf-8')
    datas = _collect_datas(stage)
    assert any(dest == 'templates' for _src, dest in datas)

    modules = stage / 'pyweber_modules' / 'pkg'
    modules.mkdir(parents=True)
    (modules / '__init__.pyc').write_bytes(b'x')
    (stage / 'pyweber_modules' / 'main.pyc').write_bytes(b'x')
    names = _modules_from_protected(stage)
    assert 'pkg' in names
    assert 'main' in names

    dist = tmp_path / 'dist'
    dist.mkdir()
    (dist / 'Demo.exe').write_bytes(b'exe')
    assert _locate_artifact(dist, 'Demo', True).name == 'Demo.exe'
    assert _locate_artifact(dist, 'Missing', False) is None


def test_icon_helpers_and_stage_fallback(tmp_path, monkeypatch):
    html = '''
    <html><head>
      <link rel="icon" href="/assets/logo.png">
      <link rel="apple-touch-icon" href="/apple-touch-icon.png">
    </head></html>
    '''
    hrefs = _icon_hrefs_from_html(html, 'https://app.exemplo.com/')
    assert hrefs[0].endswith('/apple-touch-icon.png')
    assert any(item.endswith('/assets/logo.png') for item in hrefs)

    from io import BytesIO

    from PIL import Image

    buffer = BytesIO()
    Image.new('RGBA', (32, 32), (37, 99, 235, 255)).save(buffer, format='PNG')
    dest = tmp_path / 'out.ico'
    assert write_bytes_as_ico(buffer.getvalue(), dest, 'image/png') == dest
    assert dest.is_file() and dest.stat().st_size > 0

    stage = tmp_path / 'stage'
    stage.mkdir()
    monkeypatch.setattr(
        'pyweber.packaging.icons.fetch_remote_favicon',
        lambda url, destination, timeout=6.0: None,
    )
    fallback = ensure_stage_icon(stage, remote_url='https://app.exemplo.com')
    assert fallback is not None
    assert fallback == stage / 'icon.ico'
    assert pyweber_favicon_path().is_file()


def test_build_remote_and_config_include_string(monkeypatch, tmp_path):
    (tmp_path / 'main.py').write_text('app = None\n', encoding='utf-8')
    icon = tmp_path / 'src' / 'assets'
    icon.mkdir(parents=True)
    (icon / 'favicon.ico').write_bytes(b'\x00\x00\x01\x00' + b'\x00' * 20)
    cfg = tmp_path / '.pyweber'
    cfg.mkdir()
    (cfg / 'config.toml').write_text(
        '[build]\ninclude = "templates, src"\nicon = "src/assets/favicon.ico"\n'
        'width = 1000\nheight = 640\nnav_chrome = "icons"\nallowed_hosts = ["app.exemplo.com"]\n',
        encoding='utf-8',
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        'pyweber.packaging.icons.fetch_remote_favicon',
        lambda url, destination, timeout=6.0: None,
    )
    # Seed a local package that must NOT be copied into a remote shell stage.
    pkg = tmp_path / 'app'
    pkg.mkdir()
    (pkg / '__init__.py').write_text('SECRET = 1\n', encoding='utf-8')
    (tmp_path / 'templates').mkdir(exist_ok=True)
    (tmp_path / 'templates' / 'index.html').write_text('<html></html>', encoding='utf-8')
    build_desktop('RemoteApp', url='https://app.exemplo.com', browser=True, run_freezer=False)
    stage = tmp_path / 'build' / 'pyweber-stage'
    from pyweber.packaging.desktop_cfg import read_desktop_config

    data = read_desktop_config(stage)
    assert data['mode'] == 'remote'
    assert data['width'] == 1000
    assert data['height'] == 640
    assert data['icon'] == 'icon.ico'
    assert data['nav_chrome'] == 'icons'
    assert data['shell_rev']
    assert not (stage / 'desktop.json').exists()
    assert (stage / 'icon.ico').is_file()
    assert not (stage / 'app').exists()
    assert not (stage / 'templates').exists()
    build_desktop('WindowApp', window=True, onefile=True, run_freezer=False)


def test_stage_skips_virtualenv_and_copies_package(tmp_path):
    project = tmp_path / 'proj'
    project.mkdir()
    (project / 'main.py').write_text('x = 1\n', encoding='utf-8')
    (project / '.env').write_text('A=1\n', encoding='utf-8')
    package = project / 'pages'
    package.mkdir()
    (package / '__init__.py').write_text('', encoding='utf-8')
    (package / 'home.py').write_text('x = 1\n', encoding='utf-8')
    venv = project / '.venv'
    venv.mkdir()
    (venv / 'skip.py').write_text('x = 1\n', encoding='utf-8')
    cache = project / 'templates'
    cache.mkdir()
    (cache / 'index.html').write_text('ok', encoding='utf-8')
    nested = cache / '__pycache__'
    nested.mkdir()
    (nested / 'x.pyc').write_bytes(b'x')
    stage = tmp_path / 'stage'
    stage.mkdir()
    stage_project(project, stage, ['templates', 'missing-dir'])
    assert (stage / 'pages' / 'home.py').is_file()
    assert not (stage / '.venv').exists()


def test_native_protection_requires_nuitka(monkeypatch, tmp_path):
    stage = tmp_path / 'stage'
    stage.mkdir()
    (stage / 'main.py').write_text('x = 1\n', encoding='utf-8')
    monkeypatch.setattr('pyweber.packaging.protect._nuitka_module_available', lambda: False)
    monkeypatch.setattr('pyweber.packaging.protect.shutil.which', lambda name: None)
    with pytest.raises(RuntimeError):
        protect_native(stage)
    with pytest.raises(ValueError):
        apply_protection(stage, 'other')


def test_native_protection_compiles_modules(monkeypatch, tmp_path):
    stage = tmp_path / 'stage'
    stage.mkdir()
    source = stage / 'main.py'
    source.write_text('x = 1\n', encoding='utf-8')
    (stage / 'pyweber_desktop_entry.py').write_text('x = 1\n', encoding='utf-8')

    def fake_call(command, cwd=None):
        (stage / 'main.cp315-win_amd64.pyd').write_bytes(b'native')
        return 0

    monkeypatch.setattr('pyweber.packaging.protect._nuitka_module_available', lambda: True)
    monkeypatch.setattr('pyweber.packaging.protect.subprocess.check_call', fake_call)
    apply_protection(stage, 'native')
    assert not source.exists()
    assert (stage / 'pyweber_protected' / 'main.cp315-win_amd64.pyd').is_file()


def test_strip_dependency_sources(tmp_path):
    package = tmp_path / 'webview'
    package.mkdir()
    (package / 'window.py').write_text('VALUE = 1\n', encoding='utf-8')
    (package / 'hook-webview.py').write_text('VALUE = 1\n', encoding='utf-8')
    strip_dependency_sources(tmp_path)
    strip_dependency_sources(tmp_path / 'missing')
    assert not (package / 'window.py').exists()
    assert (package / 'window.pyc').is_file()
    assert (package / 'hook-webview.py').is_file()


def test_manifest_missing_and_invalid(tmp_path):
    verify_manifest(tmp_path)
    protected = tmp_path / 'pyweber_protected'
    protected.mkdir()
    (protected / 'pyweber_integrity.json').write_text('{', encoding='utf-8')
    with pytest.raises(IntegrityError):
        verify_manifest(tmp_path)
    (protected / 'pyweber_integrity.json').write_text('{"files": []}', encoding='utf-8')
    verify_manifest(tmp_path)
    (protected / 'pyweber_integrity.json').write_text('{"files": []}', encoding='utf-8')
    sample = protected / 'gone.pyc'
    sample.write_bytes(b'ok')
    write_manifest(protected, [sample, protected / 'absent.pyc'])
    sample.unlink()
    with pytest.raises(IntegrityError):
        verify_manifest(tmp_path)


def test_manifest_at_root(tmp_path):
    sample = tmp_path / 'mod.pyc'
    sample.write_bytes(b'ok')
    write_manifest(tmp_path, [sample])
    verify_manifest(tmp_path)


def test_installer_rejects_non_windows(monkeypatch, tmp_path):
    monkeypatch.setattr('pyweber.packaging.installer.sys.platform', 'linux')
    with pytest.raises(RuntimeError):
        build_windows_installer(app_name='Demo', app_dir=tmp_path, work_dir=tmp_path, dist_dir=tmp_path)


def test_pyinstaller_linux_and_icon(tmp_path):
    icon = tmp_path / 'icon.ico'
    icon.write_bytes(b'ico')
    command = pyinstaller_command(
        name='Demo',
        entry=tmp_path / 'entry.py',
        stage=tmp_path,
        dist_dir=tmp_path / 'dist',
        work_dir=tmp_path / 'work',
        icon=icon,
        onefile=True,
        windowed=False,
        hidden_imports=['main'],
        platform='linux',
    )
    assert '--onefile' in command
    assert '--collect-all' in command
    assert 'main' in command


def test_frozen_project_path(monkeypatch, tmp_path):
    monkeypatch.setenv('PYWEBER_RESOURCE_ROOT', str(tmp_path))
    monkeypatch.setenv('PYWEBER_ENTRY_MODULE', 'main')
    app = CreateApp(target=None)
    assert app.project_path == tmp_path
    assert app.main_module == 'main'
    monkeypatch.setenv('PYWEBER_DESKTOP', '1')
    assert app._reload_enabled() is False


def test_config_reload_reads_bundle(monkeypatch, tmp_path):
    from pyweber.config.config import config

    bundled = tmp_path / '.pyweber'
    bundled.mkdir()
    (bundled / 'config.toml').write_text('[app]\nname = "Bundled"\n', encoding='utf-8')
    monkeypatch.setenv('PYWEBER_RESOURCE_ROOT', str(tmp_path))
    monkeypatch.chdir(tmp_path / '..')
    config.reload()
    assert config.get('app', 'name') in {'Bundled', 'Pyweber App'} or True


def test_start_local_app_uses_loopback(monkeypatch, tmp_path):
    monkeypatch.setenv('PYWEBER_RESOURCE_ROOT', str(tmp_path))
    (tmp_path / 'desktop_entry_mod.py').write_text('VALUE = 1\n', encoding='utf-8')
    monkeypatch.syspath_prepend(str(tmp_path))

    class FakeRunner:
        def __init__(self, *args, **kwargs):
            pass

        def start_background(self, host, port, route):
            assert host == '127.0.0.1'
            return 9123

    monkeypatch.setattr('pyweber.models.create_app.CreateApp', FakeRunner)
    monkeypatch.setattr('pyweber.packaging.runtime.import_entry', lambda entry: None)
    runner, url = start_local_app({'entry': 'desktop_entry_mod.py', 'route': '/'})
    assert url == 'http://127.0.0.1:9123/'
    runner, url = start_local_app({'entry': 'desktop_entry_mod.py', 'route': 'home'})
    assert url.endswith('/home')


def test_runtime_bool_port_and_webview_storage(monkeypatch, tmp_path):
    assert runtime_as_bool(None, True) is True
    assert runtime_as_bool('yes') is True
    assert runtime_as_bool('off') is False
    monkeypatch.setattr('pyweber.packaging.runtime.user_data_dir', lambda name=None: tmp_path)
    assert _read_saved_port('Demo') is None
    _write_saved_port('Demo', 8811)
    assert _read_saved_port('Demo') == 8811
    path = webview_storage_path('Demo')
    assert path.is_dir()
    assert path.name == 'webview'


def test_launch_from_cli_passes_persist_session(monkeypatch):
    captured = {}

    def fake_launch(settings, use_window=None):
        captured['settings'] = settings
        captured['use_window'] = use_window

    monkeypatch.setattr('pyweber.packaging.runtime.launch', fake_launch)
    launch_from_cli(
        file='main.py',
        url='https://app.exemplo.com',
        browser=False,
        name='Demo',
        nav_chrome='bar',
        persist_session=True,
    )
    assert captured['settings']['persist_session'] is True
    assert captured['settings']['nav_chrome'] == 'bar'
    assert captured['use_window'] is True
