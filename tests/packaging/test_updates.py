from pyweber.packaging.shell_rev import compute_shell_rev
from pyweber.packaging.updates import (
    fetch_update_info,
    is_newer,
    parse_version,
    update_available,
    update_banner_script,
)


def test_parse_and_compare_versions():
    assert parse_version('1.9.8') == (1, 9, 8)
    assert is_newer('1.10.0', '1.9.8')
    assert not is_newer('1.9.7', '1.9.8')
    assert not is_newer('1.9.8', '1.9.8')


def test_fetch_update_info_rejects_insecure_hosts():
    assert fetch_update_info('http://example.com/app.json') is None
    assert fetch_update_info('not-a-url') is None


def test_fetch_update_info_success(monkeypatch):
    class Resp:
        def read(self):
            return b'{"version":"1.3.0","download_url":"https://cdn.exemplo.com/Setup.exe","notes":"nav"}'

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr('pyweber.packaging.updates.urlopen', lambda *args, **kwargs: Resp())
    info = fetch_update_info('https://app.exemplo.com/.well-known/pyweber-app.json')
    assert info['version'] == '1.3.0'
    assert 'Setup.exe' in info['download_url']


def test_update_banner_script_embeds_version():
    script = update_banner_script({'version': '2.0.0', 'download_url': 'https://x', 'notes': ''})
    assert '2.0.0' in script
    assert 'pyweber-update-banner-host' in script
    assert 'Nova versão da janela disponível.' in script


def test_update_available_prefers_shell_rev():
    same_app = {'version': '1.0.0', 'shell_rev': 'shell-b', 'download_url': 'https://x', 'notes': ''}
    assert update_available(same_app, current_version='1.0.0', current_shell='shell-a')
    assert not update_available(same_app, current_version='1.0.0', current_shell='shell-b')
    assert update_available(
        {'version': '1.1.0', 'shell_rev': '', 'download_url': '', 'notes': ''},
        current_version='1.0.0',
        current_shell='',
    )


def test_fetch_update_info_accepts_shell_rev_only(monkeypatch):
    class Resp:
        def read(self):
            return b'{"shell_rev":"1.9.8.2.ffff","download_url":"https://cdn.exemplo.com/Setup.exe"}'

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr('pyweber.packaging.updates.urlopen', lambda *args, **kwargs: Resp())
    info = fetch_update_info('https://app.exemplo.com/.well-known/pyweber-app.json')
    assert info['shell_rev'] == '1.9.8.2.ffff'


def test_shell_rev_changes_with_chrome():
    first = compute_shell_rev({'nav_chrome': 'shortcuts', 'window': True, 'width': 1200, 'height': 800})
    second = compute_shell_rev({'nav_chrome': 'bar', 'window': True, 'width': 1200, 'height': 800})
    assert first != second
    assert compute_shell_rev({'nav_chrome': 'bar', 'window': True, 'width': 1200, 'height': 800}) == second
