"""One-time desktop → system-browser session handoff (local desktop apps)."""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from threading import Lock
from time import time
from typing import TYPE_CHECKING
from urllib.parse import urlparse

if TYPE_CHECKING:
    from pyweber.models.request import Request

DEFAULT_TTL_SECONDS = 60


@dataclass
class _Entry:
    session_signed: str
    next_url: str
    created_at: float
    ttl: int


class DesktopHandoffStore:
    """Mint and redeem single-use tokens that carry a signed session cookie value."""

    def __init__(self, ttl: int = DEFAULT_TTL_SECONDS):
        self._ttl = max(5, int(ttl))
        self._entries: dict[str, _Entry] = {}
        self._lock = Lock()

    def mint(self, *, session_signed: str, next_url: str, ttl: int | None = None) -> dict:
        if not session_signed:
            raise ValueError('Sessão em falta para o handoff.')
        token = secrets.token_urlsafe(24)
        lifetime = self._ttl if ttl is None else max(5, int(ttl))
        with self._lock:
            self._purge_locked()
            self._entries[token] = _Entry(
                session_signed=session_signed,
                next_url=next_url or '/',
                created_at=time(),
                ttl=lifetime,
            )
        return {'token': token, 'expires_in': lifetime}

    def redeem(self, token: str) -> _Entry | None:
        if not token:
            return None
        with self._lock:
            self._purge_locked()
            entry = self._entries.pop(token, None)
        return entry

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def _purge_locked(self) -> None:
        now = time()
        expired = [
            key for key, entry in self._entries.items()
            if now - entry.created_at > entry.ttl
        ]
        for key in expired:
            self._entries.pop(key, None)


desktop_handoff_store = DesktopHandoffStore()


def safe_next_url(value: str, *, allow_host: str | None = None) -> str:
    """Allow relative paths or same-host absolute URLs only."""
    raw = (value or '').strip() or '/'
    parsed = urlparse(raw)
    if not parsed.scheme and not parsed.netloc:
        return raw if raw.startswith('/') else '/' + raw
    if allow_host and parsed.hostname and parsed.hostname.lower() == allow_host.lower():
        return raw
    return '/'


def _request_host(request: 'Request') -> str | None:
    host = urlparse(getattr(request, 'url', '') or '').hostname
    if host:
        return host
    headers = getattr(request, 'headers', None) or {}
    raw = headers.get('host') or headers.get('Host') or ''
    return raw.split(':')[0] or None


def mint_handoff_handler(request: 'Request'):
    """POST /_pyweber/desktop/handoff — mint a single-use browser handoff token."""
    from pyweber.models.response import Response
    from pyweber.utils.security import SESSION_COOKIE_NAME
    from pyweber.utils.types import ContentTypes

    signed = (request.cookies or {}).get(SESSION_COOKIE_NAME) or ''
    body = request.body if isinstance(getattr(request, 'body', None), dict) else {}
    next_url = str((body or {}).get('url') or (request.query or {}).get('url') or '/')
    next_url = safe_next_url(next_url, allow_host=_request_host(request))
    if not signed:
        return Response(
            content={'error': 'session_required'},
            status=401,
            content_type=ContentTypes.json,
        )
    payload = desktop_handoff_store.mint(session_signed=signed, next_url=next_url)
    return Response(content=payload, status=200, content_type=ContentTypes.json)


def redeem_handoff_handler(request: 'Request'):
    """GET /_pyweber/desktop/handoff/redeem — consume token once and set session cookie."""
    from pyweber.models.response import Response
    from pyweber.utils.security import SESSION_COOKIE_NAME, cookies_are_secure
    from pyweber.utils.types import ContentTypes

    token = str((request.query or {}).get('token') or '').strip()
    entry = desktop_handoff_store.redeem(token)
    if entry is None:
        return Response(
            content={'error': 'invalid_or_used_token'},
            status=400,
            content_type=ContentTypes.json,
        )
    next_url = safe_next_url(entry.next_url, allow_host=_request_host(request))
    secure = '; Secure' if cookies_are_secure() else ''
    cookie = (
        f'{SESSION_COOKIE_NAME}={entry.session_signed}; Path=/; HttpOnly; '
        f'SameSite=Lax{secure}'
    )
    # Pass route=next_url so Response's 3xx Location helper keeps the redeem target
    # (it overwrites Location with response_path after headers= is applied).
    response = Response(
        content='',
        status=302,
        content_type=ContentTypes.html,
        route=next_url,
        headers={'Set-Cookie': cookie},
    )
    response.set_header('Location', next_url)
    return response
