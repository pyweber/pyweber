"""Security helpers: HMAC signing, path confinement, secure filenames, settings."""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import re
import secrets
from functools import lru_cache
from typing import Iterable
from urllib.parse import quote, unquote
from uuid import uuid4

logger = logging.getLogger(__name__)

PLACEHOLDER_SECRET = 'TOKEN_HEX'
DEFAULT_MAX_BODY_SIZE = 10 * 1024 * 1024  # 10 MiB
SESSION_COOKIE_NAME = 'pyweber_sid'
CSRF_COOKIE_NAME = 'pyweber_csrf'
CSRF_FORM_FIELD = '_csrf'
CSRF_HEADER = 'X-CSRF-Token'


def _config():
    from pyweber.config.config import config
    return config


def get_env() -> str:
    env = os.environ.get('PYWEBER_ENV') or _config().get('session', 'env') or 'development'
    return str(env).strip().lower()


def is_production() -> bool:
    return get_env() in {'production', 'prod'}


def get_secret_key() -> str:
    key = os.environ.get('PYWEBER_SECRET_KEY') or _config().get('session', 'secret_key') or ''
    key = str(key).strip()
    if not key or key == PLACEHOLDER_SECRET:
        if is_production():
            raise RuntimeError(
                "session.secret_key is unset or still the placeholder 'TOKEN_HEX'. "
                "Set a strong secret via config or PYWEBER_SECRET_KEY before running in production."
            )
        return _ephemeral_dev_secret()
    return key


DEV_SECRET_FILE = 'dev_secret_key'


def _dev_secret_path():
    from pathlib import Path

    config_path = getattr(_config(), 'path', None)
    if not isinstance(config_path, (str, Path)):
        return None
    from pyweber.packaging.paths import is_frozen, user_data_dir

    if is_frozen() or os.environ.get('PYWEBER_DESKTOP_LOCAL') == '1':
        folder = user_data_dir() / '.pyweber'
        folder.mkdir(parents=True, exist_ok=True)
        return folder / DEV_SECRET_FILE
    return Path(config_path).parent / DEV_SECRET_FILE


@lru_cache(maxsize=1)
def _ephemeral_dev_secret() -> str:
    """Development-only key, persisted under ``.pyweber/`` so restarts keep cookies valid."""
    path = None
    try:
        path = _dev_secret_path()
    except Exception:
        path = None

    if path is not None:
        try:
            stored = path.read_text(encoding='utf-8').strip()
            if len(stored) >= 32:
                logger.warning(
                    "Using development secret_key from %s; set session.secret_key or "
                    "PYWEBER_SECRET_KEY before deploying.", path,
                )
                return stored
        except OSError:
            pass

    secret = secrets.token_hex(32)
    if path is not None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(secret, encoding='utf-8')
            gitignore = path.parent / '.gitignore'
            lines = gitignore.read_text(encoding='utf-8').splitlines() if gitignore.exists() else []
            if DEV_SECRET_FILE not in lines:
                gitignore.write_text('\n'.join([*lines, DEV_SECRET_FILE]) + '\n', encoding='utf-8')
        except OSError:
            path = None

    logger.warning(
        "Using %s development secret_key; set session.secret_key or PYWEBER_SECRET_KEY.",
        f'generated (saved to {path})' if path is not None else 'ephemeral',
    )
    return secret


def sign_value(value: str, *, key: str | None = None) -> str:
    secret = (key or get_secret_key()).encode('utf-8')
    payload = str(value)
    signature = hmac.new(secret, payload.encode('utf-8'), hashlib.sha256).hexdigest()
    return f'{payload}.{signature}'


def unsign_value(signed: str, *, key: str | None = None) -> str | None:
    if not signed or '.' not in signed:
        return None
    payload, _, signature = signed.rpartition('.')
    if not payload or not signature:
        return None
    secret = (key or get_secret_key()).encode('utf-8')
    expected = hmac.new(secret, payload.encode('utf-8'), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        return None
    return payload


def generate_session_id() -> str:
    return secrets.token_urlsafe(32)


def generate_csrf_token(*, key: str | None = None) -> str:
    raw = secrets.token_urlsafe(32)
    return sign_value(raw, key=key)


def _csrf_value_from_set_cookie(raw: str | None) -> str | None:
    """Extract bare token from a ``Set-Cookie`` line stored by CookieManager."""
    if not raw:
        return None
    first = raw.split(';', 1)[0]
    if '=' not in first:
        return None
    return first.split('=', 1)[1]


def get_csrf_token(*, key: str | None = None) -> str:
    """CSRF token for the current request (must match cookie ``pyweber_csrf``).

    Prefer the request cookie, then the pending response ``Set-Cookie`` from
    ``_ensure_csrf_cookie``, otherwise mint a new signed token.
    """
    from pyweber.models.context import get_cookie_manager, get_current_request

    request = get_current_request()
    if request is not None:
        existing = request.cookies.get(CSRF_COOKIE_NAME)
        if existing and unsign_value(existing, key=key) is not None:
            return existing

    cm = get_cookie_manager()
    if cm is not None:
        pending = _csrf_value_from_set_cookie(cm.cookies.get(CSRF_COOKIE_NAME))
        if pending and unsign_value(pending, key=key) is not None:
            return pending

    return generate_csrf_token(key=key)


def verify_csrf_token(token: str, cookie_token: str | None = None, *, key: str | None = None) -> bool:
    if not token:
        return False
    unsigned = unsign_value(token, key=key)
    if unsigned is None:
        return False
    if cookie_token is not None:
        cookie_unsigned = unsign_value(cookie_token, key=key)
        if cookie_unsigned is None:
            return False
        return hmac.compare_digest(unsigned, cookie_unsigned)
    return True


def csrf_enabled() -> bool:
    env = os.environ.get('PYWEBER_CSRF_ENABLED')
    if env is not None:
        return env.strip().lower() in {'1', 'true', 'yes', 'on'}
    value = _config().get('security', 'csrf_enabled', default=True)
    if isinstance(value, str):
        return value.strip().lower() in {'1', 'true', 'yes', 'on'}
    return bool(value)


# Allows HTTPS CDNs (Bootstrap, Google Fonts, jsDelivr icons) while still
# blocking exotic schemes and clickjacking. Override with PYWEBER_CSP /
# [security].csp; set to "off" to omit the header.
DEFAULT_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' https:; "
    "style-src 'self' 'unsafe-inline' https:; "
    "font-src 'self' data: https:; "
    "img-src 'self' data: https:; "
    "connect-src 'self' ws: wss: https:; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)

_CSP_OFF = frozenset({'', '0', 'false', 'off', 'none', 'disable', 'disabled'})


def resolve_csp() -> str | None:
    """Return CSP header value, or None to omit the header.

    Precedence: ``PYWEBER_CSP`` env → ``[security].csp`` config → ``DEFAULT_CSP``.
    """
    raw = os.environ.get('PYWEBER_CSP')
    if raw is None:
        raw = _config().get('security', 'csp', default=None)
    if raw is None:
        return DEFAULT_CSP
    value = str(raw).strip()
    if value.lower() in _CSP_OFF:
        return None
    return value


def get_allowed_origins() -> set[str]:
    origins = _config().get('security', 'allowed_origins', default=None)
    if origins is None:
        origins = []
    if isinstance(origins, str):
        origins = [o.strip() for o in origins.split(',') if o.strip()]
    env_origins = os.environ.get('PYWEBER_ALLOWED_ORIGINS')
    if env_origins:
        origins = list(origins) + [o.strip() for o in env_origins.split(',') if o.strip()]
    return {str(o).rstrip('/') for o in origins if o}


def get_csrf_exempt_paths() -> list[str]:
    """Path prefixes skipped by CSRF checks (webhooks, OAuth ``/token``, Bearer APIs).

    Config: ``[security].csrf_exempt_paths`` or ``PYWEBER_CSRF_EXEMPT_PATHS`` (comma-separated).
    """
    paths = _config().get('security', 'csrf_exempt_paths', default=None) or []
    if isinstance(paths, str):
        paths = [p.strip() for p in paths.split(',') if p.strip()]
    env_paths = os.environ.get('PYWEBER_CSRF_EXEMPT_PATHS')
    if env_paths:
        paths = list(paths) + [p.strip() for p in env_paths.split(',') if p.strip()]
    return [str(p) for p in paths if p]


def get_allowed_redirect_hosts() -> set[str]:
    """Hostnames allowed for absolute redirects (``Window.open`` / ``to_url`` / ``launch_url``).

    Config: ``[security].allowed_redirect_hosts`` or ``PYWEBER_ALLOWED_REDIRECT_HOSTS``.
    Also accepts hostnames extracted from ``allowed_origins`` / ``PYWEBER_ALLOWED_ORIGINS``.
    Empty set ⇒ only relative paths (``/…``) are permitted.
    """
    from urllib.parse import urlparse

    hosts: set[str] = set()
    raw = _config().get('security', 'allowed_redirect_hosts', default=None)
    if raw is None:
        raw = []
    if isinstance(raw, str):
        raw = [h.strip() for h in raw.split(',') if h.strip()]
    env = os.environ.get('PYWEBER_ALLOWED_REDIRECT_HOSTS')
    if env:
        raw = list(raw) + [h.strip() for h in env.split(',') if h.strip()]
    for item in raw:
        item = str(item).strip().lower()
        if not item:
            continue
        if '://' in item:
            host = urlparse(item).hostname
            if host:
                hosts.add(host.lower())
        else:
            hosts.add(item.rstrip('/'))

    for origin in get_allowed_origins():
        host = urlparse(origin).hostname if '://' in origin else origin
        if host:
            hosts.add(host.lower())
    return hosts


def is_safe_redirect_url(url: str, *, allowed_hosts: set[str] | None = None) -> bool:
    """Return True if ``url`` is a safe in-app or allowlisted absolute redirect."""
    from urllib.parse import urlparse

    if url is None:
        return False
    text = str(url).strip()
    if not text:
        return False

    lower = text.lower()
    if lower.startswith(('javascript:', 'data:', 'vbscript:', 'blob:', 'file:')):
        return False
    # Protocol-relative //evil.example
    if text.startswith('//'):
        return False
    # App-relative path
    if text.startswith('/') and not text.startswith('//'):
        return True

    parsed = urlparse(text)
    if parsed.scheme not in ('http', 'https'):
        return False
    host = (parsed.hostname or '').lower()
    if not host:
        return False
    allowed = allowed_hosts if allowed_hosts is not None else get_allowed_redirect_hosts()
    return host in allowed


def ensure_safe_redirect_url(url: str, *, allowed_hosts: set[str] | None = None) -> str:
    """Return ``url`` if safe, otherwise raise ``ValueError``."""
    if is_safe_redirect_url(url, allowed_hosts=allowed_hosts):
        return str(url).strip()
    raise ValueError(
        f'Unsafe redirect URL rejected: {url!r}. '
        'Use a relative path (/…) or add the host to '
        '[security].allowed_redirect_hosts / PYWEBER_ALLOWED_REDIRECT_HOSTS '
        '(or allowed_origins).'
    )


def get_max_body_size() -> int:
    value = os.environ.get('PYWEBER_MAX_BODY_SIZE') or _config().get(
        'security', 'max_body_size', default=DEFAULT_MAX_BODY_SIZE
    )
    try:
        size = int(value)
    except (TypeError, ValueError):
        return DEFAULT_MAX_BODY_SIZE
    return size if size > 0 else DEFAULT_MAX_BODY_SIZE


def validate_uploads_enabled() -> bool:
    env = os.environ.get('PYWEBER_VALIDATE_UPLOADS')
    if env is not None:
        return env.strip().lower() in {'1', 'true', 'yes', 'on'}
    value = _config().get('security', 'validate_uploads', default=False)
    if isinstance(value, str):
        return value.strip().lower() in {'1', 'true', 'yes', 'on'}
    return bool(value)


def https_enabled() -> bool:
    value = _config().get('server', 'https_enabled', default=False)
    if isinstance(value, str):
        return value.strip().lower() in {'1', 'true', 'yes', 'on'}
    return bool(value)


def trust_proxy_enabled() -> bool:
    """True when TLS is terminated by a reverse proxy this process trusts."""
    env = os.environ.get('PYWEBER_TRUST_PROXY')
    if env is not None:
        return env.strip().lower() in {'1', 'true', 'yes', 'on'}
    value = _config().get('security', 'trust_proxy', default=False)
    if isinstance(value, str):
        return value.strip().lower() in {'1', 'true', 'yes', 'on'}
    return bool(value)


def cookies_are_secure() -> bool:
    """Whether session cookies must carry the Secure attribute."""
    return https_enabled() or trust_proxy_enabled()


_LOOPBACK_HOSTS = frozenset({'localhost', '127.0.0.1', '::1'})


def is_loopback_host(host: str | None) -> bool:
    return str(host or '').strip().lower() in _LOOPBACK_HOSTS


def assert_runtime_binding(host: str | None) -> None:
    """Refuse a public development bind, and production without Secure cookies.

    Loopback (``127.0.0.1``, ``localhost``, ``::1``) is always allowed.
    ``0.0.0.0`` in development raises: set ``PYWEBER_ENV=production`` and a
    real secret, or bind the loopback address.
    Production on a public address also requires ``server.https_enabled`` or
    ``security.trust_proxy`` / ``PYWEBER_TRUST_PROXY``.
    """
    public = not is_loopback_host(host)
    if is_production():
        get_secret_key()
        if public and not cookies_are_secure():
            raise RuntimeError(
                f"Refusing to listen on {host!r} in production without HTTPS. "
                "Set server.https_enabled, or security.trust_proxy / "
                "PYWEBER_TRUST_PROXY when TLS ends at a reverse proxy, so "
                "session cookies are marked Secure."
            )
        return
    if public:
        raise RuntimeError(
            f"Refusing to listen on {host!r} while the environment is development. "
            "Bind 127.0.0.1 for local work, or set PYWEBER_ENV=production and a "
            "real session.secret_key before exposing the process."
        )


def assert_asgi_runtime() -> None:
    """Production ASGI must be able to mark session cookies Secure.

    The listen address belongs to the ASGI server, so a public bind cannot be
    checked here. Development is unchanged.
    """
    if not is_production():
        return
    get_secret_key()
    if not cookies_are_secure():
        raise RuntimeError(
            "Refusing to start in production without HTTPS. "
            "Set server.https_enabled, or security.trust_proxy / "
            "PYWEBER_TRUST_PROXY when TLS ends at a reverse proxy."
        )


# RFC 6265 cookie-name token. Excludes CTL, space, separators and quotes.
_COOKIE_NAME_RE = re.compile(r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$")
# cookie-octet extras. Alphanumerics are left alone by quote().
# '%' is encoded so a literal %3B cannot become ';' on read. '=' stays so
# existing base64 / signed values still round-trip. ';' space and '"' are encoded.
_COOKIE_VALUE_SAFE = "!#$&'()*+-./:<=>?@[]^_`{|}~"


def validate_cookie_name(name: str) -> str:
    if not isinstance(name, str) or not _COOKIE_NAME_RE.fullmatch(name):
        raise ValueError(f'Invalid cookie name: {name!r}')
    return name


def encode_cookie_value(value: str) -> str:
    """Percent-encode a cookie value so ``;`` and CRLF cannot break Set-Cookie."""
    text = '' if value is None else str(value)
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in text):
        raise ValueError('Cookie value must not contain control characters')
    return quote(text, safe=_COOKIE_VALUE_SAFE)


def decode_cookie_value(value: str) -> str:
    return unquote(value or '')


def get_allowed_upload_types() -> list[str]:
    """MIME allowlist used when ``validate_uploads`` is on.

    Config: ``[security].allowed_upload_types`` or ``PYWEBER_ALLOWED_UPLOAD_TYPES``
    (comma-separated). Empty means validation fails closed.
    """
    raw = os.environ.get('PYWEBER_ALLOWED_UPLOAD_TYPES')
    if raw is None:
        raw = _config().get('security', 'allowed_upload_types', default=None)
    if raw is None:
        return []
    if isinstance(raw, str):
        parts = raw.split(',')
    else:
        parts = list(raw)
    return [str(part).strip().lower() for part in parts if str(part).strip()]


def secure_filename(filename: str | None) -> str:
    if not filename:
        return f'{uuid4().hex}_file'
    name = os.path.basename(str(filename).replace('\\', '/'))
    name = re.sub(r'[^A-Za-z0-9_.\-]', '_', name).strip('._')
    if not name:
        name = 'file'
    return f'{uuid4().hex}_{name}'[:255]


def safe_join(base_dir: str, *paths: str) -> str | None:
    """Join paths under base_dir; return None if the result escapes the base."""
    if not base_dir:
        return None
    base = os.path.realpath(base_dir)
    # Reject absolute / drive / UNC segments outright (do not silently re-root them)
    for part in paths:
        if not part:
            continue
        normalized = part.replace('\\', '/')
        if (
            os.path.isabs(part)
            or normalized.startswith('/')
            or re.match(r'^[A-Za-z]:', part)
            or normalized.startswith('//')
        ):
            return None

    relative = os.path.join(*paths) if paths else ''
    target = os.path.realpath(os.path.join(base, relative.lstrip('/\\')))
    try:
        if os.path.commonpath([base, target]) != base:
            return None
    except ValueError:
        # Different drives on Windows
        return None
    return target


def resolve_under_roots(requested: str, roots: Iterable[str]) -> str | None:
    """Resolve a URL/path under one of the allowed root directories."""
    requested = (requested or '').replace('\\', '/')
    stripped = requested.lstrip('/')
    for root in roots:
        if not root:
            continue
        root_real = os.path.realpath(root)
        # If requested is a URL path with a prefix matching the root name
        candidate = safe_join(root_real, stripped)
        if candidate and os.path.isfile(candidate):
            return candidate
        # Also try stripping a single leading path segment that names the root folder
        root_name = os.path.basename(root_real.rstrip('/\\'))
        if stripped.startswith(f'{root_name}/') or stripped.startswith(f'{root_name}\\'):
            remainder = stripped[len(root_name) + 1 :]
            candidate = safe_join(root_real, remainder)
            if candidate and os.path.isfile(candidate):
                return candidate
    return None
