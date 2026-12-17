import json
from urllib.parse import parse_qs, urlparse

from pyweber.models.desktop_handoff import (
    desktop_handoff_store,
    mint_handoff_handler,
    redeem_handoff_handler,
    safe_next_url,
)
from pyweber.packaging.desktop_bridge import (
    append_token_query,
    injection_script,
    is_document_url,
    normalize_nav_chrome,
    open_external_with_handoff,
)
from pyweber.utils.security import SESSION_COOKIE_NAME, sign_value


class _Req:
    def __init__(self, *, method='GET', path='/', url='http://127.0.0.1:9/', cookies=None, body=None, query=None):
        self.method = method
        self.path = path
        self.url = url
        self.cookies = cookies or {}
        self.body = body or {}
        self.query = query or {}
        self.headers = {'host': '127.0.0.1:9'}


def test_normalize_nav_chrome_and_docs():
    assert normalize_nav_chrome('BAR') == 'bar'
    assert normalize_nav_chrome('nope') == 'shortcuts'
    assert is_document_url('https://app.exemplo.com/files/recibo.pdf')
    assert is_document_url('https://app.exemplo.com/x.DOCX?download=1')
    assert not is_document_url('https://app.exemplo.com/folha')


def test_append_token_and_injection_modes():
    url = append_token_query('https://app.exemplo.com/path?x=1', 'abc')
    query = parse_qs(urlparse(url).query)
    assert query['pyweber_desktop_token'] == ['abc']
    assert query['x'] == ['1']
    bar = injection_script('bar', 'https://app.exemplo.com/')
    icons = injection_script('icons', 'https://app.exemplo.com/')
    assert 'MODE = "bar"' in bar
    assert 'history.back()' in injection_script('shortcuts', 'https://app.exemplo.com/')
    assert 'pyweber-nav-chrome-host' in icons
    assert 'data-act="reload"' in bar
    assert 'data-act="reload"' in icons
    assert 'Mostrar navegação' in bar
    assert 'scheduleAutoHide' in icons
    assert 'is-collapsed' in bar


def test_open_external_without_and_with_token(monkeypatch):
    opened = {}
    monkeypatch.setattr(
        'pyweber.packaging.desktop_bridge.webbrowser.open',
        lambda url: opened.setdefault('url', url),
    )
    monkeypatch.setattr(
        'pyweber.packaging.desktop_bridge.mint_desktop_handoff_token',
        lambda *args, **kwargs: None,
    )
    assert open_external_with_handoff('https://app.exemplo.com/doc.pdf') == 'https://app.exemplo.com/doc.pdf'
    monkeypatch.setattr(
        'pyweber.packaging.desktop_bridge.mint_desktop_handoff_token',
        lambda *args, **kwargs: 'one-time',
    )
    opened.clear()
    final = open_external_with_handoff('https://app.exemplo.com/page')
    assert 'pyweber_desktop_token=one-time' in final
    assert opened['url'] == final


def test_local_handoff_is_single_use():
    desktop_handoff_store.clear()
    signed = sign_value('session-abc')
    minted = mint_handoff_handler(_Req(
        method='POST',
        path='/_pyweber/desktop/handoff',
        url='http://127.0.0.1:9/_pyweber/desktop/handoff',
        cookies={SESSION_COOKIE_NAME: signed},
        body={'url': '/painel'},
    ))
    assert minted.status_code == 200
    data = json.loads(minted.response_content.decode('utf-8'))
    token = data['token']
    assert data['expires_in'] <= 60

    ok = redeem_handoff_handler(_Req(
        path='/_pyweber/desktop/handoff/redeem',
        url='http://127.0.0.1:9/_pyweber/desktop/handoff/redeem',
        query={'token': token},
    ))
    assert ok.status_code == 302
    assert ok.headers.get('Location') == '/painel'
    assert SESSION_COOKIE_NAME in str(ok.headers.get('Set-Cookie') or '')

    again = redeem_handoff_handler(_Req(
        path='/_pyweber/desktop/handoff/redeem',
        query={'token': token},
    ))
    assert again.status_code == 400


def test_safe_next_url_and_unauthorized_mint():
    assert safe_next_url('/ok') == '/ok'
    assert safe_next_url('https://evil.exemplo.com/') == '/'
    response = mint_handoff_handler(_Req(
        method='POST',
        path='/_pyweber/desktop/handoff',
        body={'url': '/'},
    ))
    assert response.status_code == 401
