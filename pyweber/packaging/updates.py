"""Optional desktop shell update checks (framework structure, not app content)."""

from __future__ import annotations

import json
import re
import ssl
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

_VERSION_RE = re.compile(r'(\d+)')


def parse_version(value: str) -> tuple[int, ...]:
    parts = tuple(int(item) for item in _VERSION_RE.findall(str(value or ''))[:4])
    return parts or (0,)


def is_newer(remote: str, current: str) -> bool:
    return parse_version(remote) > parse_version(current)


def update_available(info: dict, *, current_version: str = '', current_shell: str = '') -> bool:
    """Prefer shell_rev (window structure); fall back to app version."""
    remote_shell = str(info.get('shell_rev') or '').strip()
    if remote_shell and current_shell:
        return remote_shell != current_shell
    remote_version = str(info.get('version') or '').strip()
    if remote_version and current_version:
        return is_newer(remote_version, current_version)
    return False


def fetch_update_info(update_url: str, *, timeout: float = 4.0) -> dict | None:
    """GET a JSON document ``{version, download_url, notes}``. Returns None on failure."""
    url = (update_url or '').strip()
    parsed = urlparse(url)
    if parsed.scheme not in {'http', 'https'} or not parsed.netloc:
        return None
    if parsed.scheme != 'https' and (parsed.hostname or '').lower() not in {'127.0.0.1', 'localhost'}:
        return None
    request = Request(url, headers={'User-Agent': 'PyweberDesktop/1.9', 'Accept': 'application/json'})
    try:
        with urlopen(request, timeout=timeout, context=ssl.create_default_context()) as response:
            body = response.read().decode('utf-8', errors='replace')
    except (HTTPError, URLError, TimeoutError, OSError, ValueError):
        return None
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    version = str(data.get('version') or '').strip()
    shell_rev = str(data.get('shell_rev') or '').strip()
    if not version and not shell_rev:
        return None
    download = str(data.get('download_url') or data.get('url') or '').strip()
    notes = str(data.get('notes') or '').strip()
    return {
        'version': version,
        'download_url': download,
        'notes': notes,
        'shell_rev': shell_rev,
    }


def update_banner_script(info: dict) -> str:
    """Idempotent page script: discreet bar when a newer shell is published."""
    payload = json.dumps({
        'version': str(info.get('shell_rev') or info.get('version') or ''),
        'download_url': str(info.get('download_url') or ''),
        'notes': str(info.get('notes') or ''),
        'label': str(info.get('notes') or 'Nova versão da janela disponível.'),
    })
    return f'''
(function () {{
  if (window.__pyweberUpdateBanner) return;
  window.__pyweberUpdateBanner = true;
  var INFO = {payload};
  var KEY = 'pyweber.shell.update.dismissed';
  try {{
    if (localStorage.getItem(KEY) === INFO.version) return;
  }} catch (e) {{}}
  var host = document.createElement('div');
  host.id = 'pyweber-update-banner-host';
  host.style.cssText = 'all:initial;position:fixed;z-index:2147483645;left:0;right:0;bottom:0;pointer-events:none;';
  var root = host.attachShadow({{ mode: 'open' }});
  root.innerHTML = `
    <style>
      :host {{ all: initial; }}
      .bar {{
        pointer-events: auto; display: flex; align-items: center; gap: 10px;
        margin: 10px; padding: 10px 12px; border-radius: 12px;
        font: 13px/1.35 "Segoe UI", system-ui, sans-serif;
        background: rgba(15, 23, 42, 0.94); color: #f8fafc;
        box-shadow: 0 10px 28px rgba(15, 23, 42, 0.22);
      }}
      button {{
        appearance: none; border: 0; border-radius: 8px; padding: 6px 10px;
        cursor: pointer; font: inherit;
      }}
      .go {{ background: #38bdf8; color: #0f172a; font-weight: 600; }}
      .later {{ background: transparent; color: #cbd5e1; }}
    </style>
    <div class="bar">
      <span style="flex:1" class="label"></span>
      <button type="button" class="go">Atualizar</button>
      <button type="button" class="later">Mais tarde</button>
    </div>
  `;
  root.querySelector('.label').textContent = INFO.label || INFO.notes || 'Nova versão da janela disponível.';

  root.querySelector('.later').addEventListener('click', function () {{
    try {{ localStorage.setItem(KEY, INFO.version); }} catch (e) {{}}
    host.remove();
  }});
  root.querySelector('.go').addEventListener('click', function () {{
    if (!INFO.download_url) return;
    if (window.pywebview && window.pywebview.api && window.pywebview.api.open_external) {{
      window.pywebview.api.open_external(INFO.download_url);
      return;
    }}
    window.open(INFO.download_url, '_blank');
  }});
  (document.documentElement || document.body).appendChild(host);
}})();
'''
