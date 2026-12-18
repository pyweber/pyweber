import importlib.util
import os
import sys
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _restore_cwd():
    cwd = os.getcwd()
    yield
    os.chdir(cwd)

from pyweber.cli.commands import CLI, CommandFunctions
from pyweber.connection.http import _is_loopback_peer
from pyweber.packaging.build import build_desktop
from pyweber.packaging.desktop_cfg import read_desktop_config
from pyweber.packaging.installer import stage_installer_branding, write_installer_script, write_payload
from pyweber.packaging.integrity import verify_manifest
from pyweber.packaging.integrity import IntegrityError, verify_manifest, write_manifest
from pyweber.packaging.paths import is_frozen, resource_root, resolve_existing, user_data_dir
from pyweber.packaging.platform import output_artifact, pyinstaller_command
from pyweber.packaging.protect import apply_protection, project_python_files, stage_project
from pyweber.packaging.runtime import LOCAL_HOST, normalize_remote_url


def test_resource_root_uses_meipass(monkeypatch, tmp_path):
    bundle = tmp_path / 'bundle'
    bundle.mkdir()
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.setattr(sys, '_MEIPASS', str(bundle), raising=False)
    monkeypatch.delenv('PYWEBER_RESOURCE_ROOT', raising=False)
    assert is_frozen() is True
    assert resource_root() == bundle


def test_resource_root_override(monkeypatch, tmp_path):
    monkeypatch.setenv('PYWEBER_RESOURCE_ROOT', str(tmp_path))
    assert resource_root() == tmp_path


def test_user_data_dir_is_named(monkeypatch, tmp_path):
    monkeypatch.setenv('APPDATA', str(tmp_path))
    monkeypatch.setenv('XDG_DATA_HOME', str(tmp_path))
    path = user_data_dir('Minha App')
    assert path.name == 'Minha App'
    if sys.platform == 'win32':
        assert path.parent == tmp_path


def test_resolve_existing_reads_resource_root(monkeypatch, tmp_path):
    bundled = tmp_path / 'templates'
    bundled.mkdir()
    target = bundled / 'index.html'
    target.write_text('<html></html>', encoding='utf-8')
    monkeypatch.setenv('PYWEBER_RESOURCE_ROOT', str(tmp_path))
    monkeypatch.chdir(tmp_path / '..')
    found = resolve_existing('templates/index.html')
    assert found is not None
    assert found.name == 'index.html'


def test_remote_url_requires_https():
    assert normalize_remote_url('app.exemplo.com') == 'https://app.exemplo.com'
    assert normalize_remote_url('http://localhost:8800/app') == 'http://localhost:8800/app'
    with pytest.raises(ValueError):
        normalize_remote_url('http://app.exemplo.com')


def test_local_bind_is_loopback():
    assert LOCAL_HOST == '127.0.0.1'
    assert _is_loopback_peer('127.0.0.1')
    assert _is_loopback_peer('::1')
    assert _is_loopback_peer('::ffff:127.0.0.1')
    assert not _is_loopback_peer('10.0.0.8')


def test_stage_and_bytecode_remove_project_sources(tmp_path):
    project = tmp_path / 'app'
    project.mkdir()
    (project / 'main.py').write_text('VALUE = 1\n', encoding='utf-8')
    templates = project / 'templates'
    templates.mkdir()
    (templates / 'index.html').write_text('<html></html>', encoding='utf-8')
    stage = tmp_path / 'stage'
    stage_project(project, stage, ['templates'])
    assert (stage / 'main.py').is_file()
    apply_protection(stage, 'bytecode')
    from pyweber.packaging.protect import strip_project_sources

    strip_project_sources(stage)
    remaining = [path.name for path in project_python_files(stage)]
    assert 'main.py' not in remaining
    assert (stage / 'pyweber_modules' / 'main.pyc').is_file()
    assert (stage / 'templates' / 'index.html').is_file()
    assert list(stage.rglob('main.py')) == []


def test_manifest_detects_change(tmp_path):
    protected = tmp_path / 'pyweber_protected'
    protected.mkdir()
    sample = protected / 'main.pyc'
    sample.write_bytes(b'original')
    write_manifest(protected, [sample])
    verify_manifest(tmp_path)
    sample.write_bytes(b'changed')
    with pytest.raises(IntegrityError):
        verify_manifest(tmp_path)


def test_platform_output_paths(tmp_path):
    assert output_artifact(tmp_path, 'Demo', platform='windows') == tmp_path / 'Demo'
    assert output_artifact(tmp_path, 'Demo', platform='linux') == tmp_path / 'Demo'
    assert output_artifact(tmp_path, 'Demo', platform='macos') == tmp_path / 'Demo.app'
    assert output_artifact(tmp_path, 'Demo', platform='windows', onefile=True) == tmp_path / 'Demo.exe'


def test_pyinstaller_command_is_windowed(tmp_path):
    command = pyinstaller_command(
        name='Demo',
        entry=tmp_path / 'entry.py',
        stage=tmp_path,
        dist_dir=tmp_path / 'dist',
        work_dir=tmp_path / 'work',
        platform='windows',
        datas=[(tmp_path / 'templates', 'templates')],
    )
    assert '--windowed' in command
    assert '--onedir' in command
    assert '--optimize' in command
    assert any('templates' in item for item in command)


def test_build_parser_accepts_options():
    cli = CLI()
    args = cli.parser.parse_args([
        'build',
        '--project-name', 'Demo',
        '--url', 'https://app.exemplo.com',
        '--allow-foreign-url',
        '--protect', 'native',
        '--browser',
        '--installer',
        '--onefile',
        '--nav-chrome', 'icons',
        '--persist-session',
    ])
    assert args.command == 'build'
    assert args.project_name == 'Demo'
    assert args.url == 'https://app.exemplo.com'
    assert args.allow_foreign_url is True
    assert args.protect == 'native'
    assert args.browser is True
    assert args.installer is True
    assert args.nav_chrome == 'icons'
    assert args.persist_session is True
    desktop = cli.parser.parse_args([
        'desktop', '--browser', '--file', 'main.py', '--nav-chrome', 'bar',
    ])
    assert desktop.command == 'desktop'
    assert desktop.browser is True
    assert desktop.nav_chrome == 'bar'
    assert desktop.persist_session is False


def test_build_project_stages_without_freezer(tmp_path, monkeypatch):
    (tmp_path / 'main.py').write_text('app = None\n', encoding='utf-8')
    (tmp_path / 'templates').mkdir()
    (tmp_path / 'templates' / 'index.html').write_text('<html></html>', encoding='utf-8')
    monkeypatch.chdir(tmp_path)
    artifact = build_desktop('DemoApp', run_freezer=False, nav_chrome='bar')
    assert artifact == tmp_path / 'dist' / 'DemoApp' or artifact.name.startswith('DemoApp')
    stage = tmp_path / 'build' / 'pyweber-stage'
    assert (stage / 'desktop.pwb').is_file()
    assert not (stage / 'desktop.json').exists()
    blob = (stage / 'desktop.pwb').read_bytes()
    assert blob.startswith(b'PWB1')
    assert b'"nav_chrome"' not in blob
    data = read_desktop_config(stage)
    assert data['mode'] == 'local'
    assert data['name'] == 'DemoApp'
    assert data['nav_chrome'] == 'bar'
    assert data['persist_session'] is False
    assert data['version']
    assert data['shell_rev']
    assert data['update_url'] == ''
    assert (stage / 'main.py').exists()
    assert (stage / 'pyweber_protected' / 'main.pyc').is_file()
    verify_manifest(stage)


def test_build_missing_entry(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cmd = CommandFunctions()
    with pytest.raises(FileNotFoundError):
        cmd.build_project(project_name='Missing')


def test_installer_script_and_payload(tmp_path):
    app_dir = tmp_path / 'Demo'
    app_dir.mkdir()
    (app_dir / 'Demo.exe').write_bytes(b'exe')
    payload = write_payload(app_dir, tmp_path / 'payload.zip')
    assert payload.is_file()
    script = write_installer_script(
        tmp_path / 'setup.py',
        'Demo',
        app_version='2.1.0',
        publisher='Acme Lda',
        app_shell_rev='1.9.8.2.abc',
    )
    text = script.read_text(encoding='utf-8')
    assert "APP_NAME = 'Demo'" in text
    assert "APP_VERSION = '2.1.0'" in text
    assert "APP_SHELL_REV = '1.9.8.2.abc'" in text
    assert "PUBLISHER = 'Acme Lda'" in text
    assert 'LOCALAPPDATA' in text
    assert 'UninstallString' in text
    assert '--desinstalar' in text
    assert 'start_menu_shortcut' in text
    assert 'Primary.TButton' in text
    assert 'Ghost.TButton' in text
    assert 'existing_install' in text
    assert 'Reinstalar' in text
    assert 'Atualizar' in text
    assert 'apply_window_icon' in text
    assert 'pyweber.ico' in text
    assert 'pyweber-mark.png' in text
    compile(text, 'setup.py', 'exec')
    branded = stage_installer_branding(tmp_path / 'brand')
    assert any(path.name == 'pyweber.ico' for path in branded)
    assert (tmp_path / 'brand' / 'pyweber.ico').is_file()


@pytest.mark.packaging
@pytest.mark.skipif(importlib.util.find_spec('PyInstaller') is None, reason='PyInstaller is not installed')
def test_pyinstaller_available_for_manual_freeze():
    assert importlib.util.find_spec('PyInstaller') is not None
