"""Desktop WebView bridge: nav chrome, external docs, one-time handoff."""

from __future__ import annotations

import json
import ssl
import webbrowser
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse
from urllib.request import Request, urlopen

NAV_CHROME_MODES = frozenset({'shortcuts', 'icons', 'bar'})
DEFAULT_NAV_CHROME = 'shortcuts'
HANDOFF_PATH = '/_pyweber/desktop/handoff'
TOKEN_QUERY = 'pyweber_desktop_token'
DOCUMENT_EXTENSIONS = frozenset({
    '.pdf', '.doc', '.docx', '.xls', '.xlsx', '.ppt', '.pptx',
    '.odt', '.ods', '.odp', '.rtf', '.csv', '.tsv',
})


def normalize_nav_chrome(value) -> str:
    mode = str(value or DEFAULT_NAV_CHROME).strip().lower()
    return mode if mode in NAV_CHROME_MODES else DEFAULT_NAV_CHROME


def is_document_url(url: str) -> bool:
    try:
        path = urlparse(url).path.lower()
    except Exception:
        return False
    suffix = Path(path).suffix
    return suffix in DOCUMENT_EXTENSIONS


def append_token_query(url: str, token: str) -> str:
    parsed = urlparse(url)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    query[TOKEN_QUERY] = token
    return urlunparse(parsed._replace(query=urlencode(query)))


def mint_desktop_handoff_token(
    target_url: str,
    *,
    cookie_header: str = '',
    timeout: float = 4.0,
) -> str | None:
    """Ask the page origin for a one-time handoff token. Returns None if unsupported."""
    parsed = urlparse(target_url)
    if parsed.scheme not in {'http', 'https'} or not parsed.netloc:
        return None
    origin = f'{parsed.scheme}://{parsed.netloc}'
    endpoint = origin + HANDOFF_PATH
    payload = json.dumps({
        'url': target_url,
        'purpose': 'external_open',
    }).encode('utf-8')
    headers = {
        'User-Agent': 'PyweberDesktop/1.9',
        'Content-Type': 'application/json',
        'Accept': 'application/json',
    }
    if cookie_header:
        headers['Cookie'] = cookie_header
    request = Request(endpoint, data=payload, headers=headers, method='POST')
    context = ssl.create_default_context()
    try:
        with urlopen(request, timeout=timeout, context=context) as response:
            body = response.read().decode('utf-8', errors='replace')
    except (HTTPError, URLError, TimeoutError, OSError, ValueError):
        return None
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    token = str(data.get('token') or '').strip()
    return token or None


def cookies_to_header(cookies) -> str:
    """Build a Cookie header from pywebview get_cookies() results."""
    parts: list[str] = []
    for item in cookies or []:
        if isinstance(item, dict):
            name = item.get('name') or item.get('Name')
            value = item.get('value') or item.get('Value')
            if name is not None and value is not None:
                parts.append(f'{name}={value}')
            continue
        # Some backends return http.cookiejar.Cookie
        name = getattr(item, 'name', None)
        value = getattr(item, 'value', None)
        if name is not None and value is not None:
            parts.append(f'{name}={value}')
            continue
        # Or SimpleCookie-like mapping
        try:
            for morsel in item.values():  # type: ignore[attr-defined]
                parts.append(f'{morsel.key}={morsel.value}')
        except Exception:
            pass
    return '; '.join(parts)


def open_external_with_handoff(url: str, *, cookie_header: str = '') -> str:
    """Open URL in the system browser, attaching a one-time token when available."""
    target = (url or '').strip()
    if not target:
        return ''
    token = mint_desktop_handoff_token(target, cookie_header=cookie_header)
    final = append_token_query(target, token) if token else target
    webbrowser.open(final)
    return final


def injection_script(nav_chrome: str, home_url: str) -> str:
    """Idempotent page script: shortcuts always; optional icons/bar chrome; doc intercept."""
    mode = normalize_nav_chrome(nav_chrome)
    home = json.dumps(home_url)
    mode_js = json.dumps(mode)
    exts = json.dumps(sorted(DOCUMENT_EXTENSIONS))
    return f'''
(function () {{
  if (window.__pyweberDesktopBridge) return;
  window.__pyweberDesktopBridge = true;
  var HOME = {home};
  var MODE = {mode_js};
  var DOC_EXT = {exts};

  function isDocUrl(href) {{
    try {{
      var u = new URL(href, location.href);
      var path = (u.pathname || '').toLowerCase();
      var i = path.lastIndexOf('.');
      if (i < 0) return false;
      return DOC_EXT.indexOf(path.slice(i)) >= 0;
    }} catch (e) {{ return false; }}
  }}

  function openExternal(href) {{
    var abs;
    try {{ abs = new URL(href, location.href).href; }} catch (e) {{ return false; }}
    if (window.pywebview && window.pywebview.api && window.pywebview.api.open_external) {{
      window.pywebview.api.open_external(abs);
      return true;
    }}
    window.open(abs, '_blank');
    return true;
  }}

  function goHome() {{
    if (window.pywebview && window.pywebview.api && window.pywebview.api.go_home) {{
      window.pywebview.api.go_home();
      return;
    }}
    location.href = HOME;
  }}

  document.addEventListener('keydown', function (event) {{
    var meta = event.metaKey || event.ctrlKey;
    if (event.altKey && event.key === 'ArrowLeft') {{
      event.preventDefault(); startNav(function () {{ history.back(); }});
    }} else if (event.altKey && event.key === 'ArrowRight') {{
      event.preventDefault(); startNav(function () {{ history.forward(); }});
    }} else if (meta && event.key === '[') {{
      event.preventDefault(); startNav(function () {{ history.back(); }});
    }} else if (meta && event.key === ']') {{
      event.preventDefault(); startNav(function () {{ history.forward(); }});
    }}
  }}, true);

  document.addEventListener('mouseup', function (event) {{
    if (event.button === 3) {{ event.preventDefault(); startNav(function () {{ history.back(); }}); }}
    if (event.button === 4) {{ event.preventDefault(); startNav(function () {{ history.forward(); }}); }}
  }}, true);

  window.addEventListener('beforeunload', function () {{
    if (MODE !== 'shortcuts') setNavBusy(true);
  }});
  window.addEventListener('pageshow', function () {{
    if (MODE !== 'shortcuts') setNavBusy(false);
  }});

  document.addEventListener('click', function (event) {{
    var node = event.target;
    while (node && node.tagName !== 'A') node = node.parentElement;
    if (!node || !node.href) return;
    var target = (node.getAttribute('target') || '').toLowerCase();
    if (target === '_blank' || isDocUrl(node.href)) {{
      event.preventDefault();
      openExternal(node.href);
    }}
  }}, true);

  var nativeOpen = window.open;
  window.open = function (url, target, features) {{
    if (url && (String(target || '').toLowerCase() === '_blank' || isDocUrl(String(url)))) {{
      openExternal(String(url));
      return null;
    }}
    return nativeOpen.apply(window, arguments);
  }};

  if (isDocUrl(location.href)) {{
    var stuck = location.href;
    openExternal(stuck);
    history.back();
  }}

  if (MODE === 'shortcuts') return;

  var KEY = 'pyweber.nav_chrome.collapsed';
  var collapsed = localStorage.getItem(KEY) === '1';
  var host = document.createElement('div');
  host.id = 'pyweber-nav-chrome-host';
  host.style.cssText = 'all:initial;position:fixed;z-index:2147483646;top:0;left:0;right:0;pointer-events:none;';
  var root = host.attachShadow({{ mode: 'open' }});
  var hideTimer = null;
  var panel = null;
  var tab = null;

  var css = `
    :host {{ all: initial; }}
    * {{ box-sizing: border-box; font-family: "Segoe UI", system-ui, sans-serif; }}
    .wrap {{ pointer-events: none; position: relative; min-height: 0; }}
    button {{
      appearance: none; border: 0; background: transparent; color: inherit;
      width: 28px; height: 28px; border-radius: 8px; display: inline-flex;
      align-items: center; justify-content: center; cursor: pointer; padding: 0;
    }}
    button:hover {{ background: rgba(15, 23, 42, 0.08); }}
    button:disabled {{ opacity: 0.35; cursor: default; }}
    button.is-busy, button.is-busy:disabled {{ opacity: 1; cursor: progress; }}
    svg {{ width: 16px; height: 16px; stroke: currentColor; fill: none;
      stroke-width: 1.75; stroke-linecap: round; stroke-linejoin: round; }}
    .dots {{
      display: inline-flex; align-items: center; justify-content: center; gap: 3px;
      width: 16px; height: 16px;
    }}
    .dots span {{
      width: 3px; height: 3px; border-radius: 50%; background: currentColor;
      animation: pw-dot 0.9s ease-in-out infinite;
    }}
    .dots span:nth-child(2) {{ animation-delay: 0.15s; }}
    .dots span:nth-child(3) {{ animation-delay: 0.3s; }}
    @keyframes pw-dot {{
      0%, 80%, 100% {{ opacity: 0.28; transform: translateY(0); }}
      40% {{ opacity: 1; transform: translateY(-2px); }}
    }}
    @media (prefers-reduced-motion: reduce) {{
      .dots span {{ animation: none; opacity: 0.7; }}
    }}
    .surface {{
      background: rgba(248, 250, 252, 0.94); color: #0f172a;
      border: 1px solid rgba(15, 23, 42, 0.1);
      backdrop-filter: blur(10px); -webkit-backdrop-filter: blur(10px);
      box-shadow: 0 8px 24px rgba(15, 23, 42, 0.08);
    }}
    .bar {{
      pointer-events: auto; display: flex; align-items: center; gap: 4px;
      height: 36px; padding: 0 10px; border-radius: 0; border-left: 0; border-right: 0; border-top: 0;
      transform-origin: top center;
      transition: opacity .28s ease, transform .28s ease, max-height .28s ease;
      max-height: 36px; overflow: hidden;
    }}
    .cluster {{
      pointer-events: auto; position: absolute; top: 10px; left: 10px;
      display: flex; gap: 2px; padding: 4px; border-radius: 12px;
      transform-origin: top left;
      transition: opacity .28s ease, transform .28s ease;
    }}
    .panel.is-collapsed {{
      opacity: 0; pointer-events: none;
      transform: translateY(-10px) scale(0.96);
    }}
    .bar.panel.is-collapsed {{
      max-height: 0; transform: translateY(-100%);
      border-color: transparent; box-shadow: none;
    }}
    .tab {{
      pointer-events: auto; position: absolute; display: inline-flex;
      align-items: center; justify-content: center; gap: 4px;
      cursor: pointer; color: #0f172a; user-select: none;
      transition: opacity .28s ease, transform .28s ease;
    }}
    .tab.is-hidden {{
      opacity: 0; pointer-events: none; transform: translateY(-8px);
    }}
    .tab-bar {{
      top: 0; left: 50%; transform: translateX(-50%);
      min-width: 72px; height: 22px; padding: 0 10px;
      border-radius: 0 0 10px 10px;
    }}
    .tab-bar.is-hidden {{ transform: translateX(-50%) translateY(-8px); }}
    .tab-icons {{
      top: 0; left: 12px; min-width: 72px; height: 26px; padding: 0 10px;
      border-radius: 0 0 10px 10px;
    }}
    .tab:hover {{ filter: brightness(0.97); }}
    .tab:focus-visible {{ outline: 2px solid #38bdf8; outline-offset: 2px; }}
    .tab .label {{
      font-size: 11px; font-weight: 600; letter-spacing: 0.02em; line-height: 1;
    }}
    .tab svg {{ width: 14px; height: 14px; flex: 0 0 auto; }}
    @media (prefers-color-scheme: dark) {{
      .surface, .tab {{
        background: rgba(15, 23, 42, 0.92); color: #e2e8f0;
        border-color: rgba(148, 163, 184, 0.22);
      }}
      button:hover {{ background: rgba(148, 163, 184, 0.16); }}
      .tab:hover {{ filter: brightness(1.12); }}
    }}
  `;

  function icon(paths) {{
    return '<svg viewBox="0 0 24 24" aria-hidden="true">' + paths + '</svg>';
  }}
  var I_BACK = icon('<path d="M15 18l-6-6 6-6"/>');
  var I_FWD = icon('<path d="M9 18l6-6-6-6"/>');
  var I_HOME = icon('<path d="M3 11l9-8 9 8"/><path d="M5 10v10h14V10"/>');
  var I_RELOAD = icon('<path d="M21 12a9 9 0 1 1-3.2-6.9"/><polyline points="21 3 21 9 15 9"/>');
  var I_DOTS = '<span class="dots" aria-hidden="true"><span></span><span></span><span></span></span>';
  var I_CHEV_DOWN = icon('<path d="M6 9l6 6 6-6"/>');
  var I_CHEV_UP = icon('<path d="M6 15l6-6 6 6"/>');
  var I_MENU = icon('<path d="M4 7h16"/><path d="M4 12h16"/><path d="M4 17h10"/>');
  var busy = false;
  var busyTimer = null;

  function reloadButton() {{
    return root.querySelector('button[data-act="reload"]');
  }}

  function setNavBusy(on) {{
    busy = !!on;
    if (!root) return;
    var btn = reloadButton();
    if (btn) {{
      btn.classList.toggle('is-busy', busy);
      btn.disabled = busy;
      btn.title = busy ? 'A carregar' : 'Recarregar';
      btn.setAttribute('aria-label', busy ? 'A carregar' : 'Recarregar');
      btn.setAttribute('aria-busy', busy ? 'true' : 'false');
      btn.innerHTML = busy ? I_DOTS : I_RELOAD;
    }}
    var others = root.querySelectorAll('button[data-act="back"], button[data-act="forward"], button[data-act="home"]');
    for (var i = 0; i < others.length; i++) others[i].disabled = busy;
    clearTimeout(busyTimer);
    if (busy) {{
      clearTimeout(hideTimer);
      if (MODE === 'icons' && collapsed) setCollapsed(false, false);
      busyTimer = setTimeout(function () {{ setNavBusy(false); }}, 12000);
    }} else if (MODE === 'icons' && !collapsed) {{
      scheduleAutoHide();
    }}
  }}

  function startNav(fn) {{
    if (busy) return;
    if (MODE !== 'shortcuts') setNavBusy(true);
    try {{
      fn();
    }} catch (e) {{
      setNavBusy(false);
    }}
  }}

  function doReload() {{
    if (window.pywebview && window.pywebview.api && window.pywebview.api.reload) {{
      window.pywebview.api.reload();
      return;
    }}
    location.reload();
  }}

  function persistCollapsed() {{
    localStorage.setItem(KEY, collapsed ? '1' : '0');
  }}

  function applyCollapsed() {{
    if (!panel || !tab) return;
    if (collapsed) {{
      panel.classList.add('is-collapsed');
      tab.classList.remove('is-hidden');
      tab.setAttribute('aria-expanded', 'false');
    }} else {{
      panel.classList.remove('is-collapsed');
      tab.classList.add('is-hidden');
      tab.setAttribute('aria-expanded', 'true');
    }}
  }}

  function setCollapsed(value, persist) {{
    collapsed = !!value;
    if (persist !== false) persistCollapsed();
    applyCollapsed();
    if (MODE === 'icons') {{
      clearTimeout(hideTimer);
      if (!collapsed) scheduleAutoHide();
    }}
  }}

  function scheduleAutoHide() {{
    if (MODE !== 'icons' || collapsed || busy) return;
    clearTimeout(hideTimer);
    hideTimer = setTimeout(function () {{
      setCollapsed(true, false);
    }}, 2200);
  }}

  function navButtonsHtml() {{
    return '' +
      '<button type="button" data-act="back" title="Voltar">' + I_BACK + '</button>' +
      '<button type="button" data-act="forward" title="Avançar">' + I_FWD + '</button>' +
      '<button type="button" data-act="home" title="Início">' + I_HOME + '</button>' +
      '<button type="button" data-act="reload" title="Recarregar" aria-label="Recarregar">' + I_RELOAD + '</button>';
  }}

  function mount() {{
    root.innerHTML = '';
    var style = document.createElement('style');
    style.textContent = css;
    root.appendChild(style);
    var wrap = document.createElement('div');
    wrap.className = 'wrap';

    panel = document.createElement('div');
    tab = document.createElement('button');
    tab.type = 'button';
    tab.title = 'Mostrar navegação';
    tab.setAttribute('aria-label', 'Mostrar navegação');

    if (MODE === 'bar') {{
      panel.className = 'bar surface panel';
      panel.innerHTML =
        navButtonsHtml() +
        '<span style="flex:1"></span>' +
        '<button type="button" data-act="collapse" title="Recolher">' + I_CHEV_UP + '</button>';
      tab.className = 'tab tab-bar surface';
      tab.innerHTML = I_MENU + '<span class="label">Nav</span>' + I_CHEV_DOWN;
    }} else {{
      panel.className = 'cluster surface panel';
      panel.innerHTML =
        navButtonsHtml() +
        '<button type="button" data-act="collapse" title="Recolher">' + I_CHEV_UP + '</button>';
      tab.className = 'tab tab-icons surface';
      tab.innerHTML = I_MENU + '<span class="label">Nav</span>' + I_CHEV_DOWN;
    }}

    wrap.appendChild(panel);
    wrap.appendChild(tab);

    wrap.addEventListener('click', function (event) {{
      var btn = event.target.closest('button');
      if (!btn || btn === tab) return;
      var act = btn.getAttribute('data-act');
      if (act === 'back') startNav(function () {{ history.back(); }});
      else if (act === 'forward') startNav(function () {{ history.forward(); }});
      else if (act === 'home') startNav(goHome);
      else if (act === 'reload') startNav(doReload);
      else if (act === 'collapse') setCollapsed(true, true);
    }});

    tab.addEventListener('click', function () {{ setCollapsed(false, true); }});
    tab.addEventListener('mouseenter', function () {{
      if (MODE === 'icons' && collapsed) setCollapsed(false, false);
    }});

    if (MODE === 'icons') {{
      panel.addEventListener('mouseenter', function () {{ clearTimeout(hideTimer); }});
      panel.addEventListener('mouseleave', scheduleAutoHide);
    }}

    root.appendChild(wrap);
    applyCollapsed();
    if (MODE === 'icons' && !collapsed) scheduleAutoHide();
  }}

  if (!document.documentElement) return;
  document.documentElement.appendChild(host);
  mount();
}})();
'''


class DesktopJsApi:
    """pywebview js_api exposed as window.pywebview.api."""

    def __init__(self, *, home_url: str, nav_chrome: str = DEFAULT_NAV_CHROME):
        self.home_url = home_url
        self.nav_chrome = normalize_nav_chrome(nav_chrome)
        self._window = None

    def bind_window(self, window) -> None:
        self._window = window

    def go_home(self) -> None:
        if self._window is not None:
            try:
                self._window.load_url(self.home_url)
                return
            except Exception:
                pass
        webbrowser.open(self.home_url)

    def reload(self) -> None:
        if self._window is not None:
            try:
                self._window.evaluate_js('location.reload()')
                return
            except Exception:
                pass
            try:
                self._window.load_url(self.home_url)
            except Exception:
                pass

    def open_external(self, url: str) -> str:
        header = ''
        if self._window is not None and hasattr(self._window, 'get_cookies'):
            try:
                header = cookies_to_header(self._window.get_cookies())
            except Exception:
                header = ''
        return open_external_with_handoff(url, cookie_header=header)

    def nav_mode(self) -> str:
        return self.nav_chrome


def attach_desktop_bridge(
    window,
    *,
    home_url: str,
    nav_chrome: str = DEFAULT_NAV_CHROME,
    api: DesktopJsApi | None = None,
) -> DesktopJsApi:
    """Wire loaded injection; reuse ``api`` when it is already the window js_api."""
    bridge = api or DesktopJsApi(home_url=home_url, nav_chrome=nav_chrome)
    bridge.bind_window(window)
    script = injection_script(bridge.nav_chrome, home_url or bridge.home_url)

    def _on_loaded():
        try:
            window.evaluate_js(script)
        except Exception:
            pass

    try:
        window.events.loaded += _on_loaded
    except Exception:
        pass
    return bridge
