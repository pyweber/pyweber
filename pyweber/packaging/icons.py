"""Resolve application icons for desktop packaging."""

from __future__ import annotations

import re
import ssl
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

USER_AGENT = 'PyweberDesktop/1.9'


def pyweber_favicon_path() -> Path:
    """Bundled Pyweber favicon used when the project/site has no icon."""
    from pyweber.utils.types import StaticFilePath

    return Path(StaticFilePath.favicon_path.value) / 'favicon.ico'


def _download(url: str, timeout: float = 6.0) -> tuple[bytes, str]:
    request = Request(url, headers={'User-Agent': USER_AGENT})
    context = ssl.create_default_context()
    with urlopen(request, timeout=timeout, context=context) as response:
        data = response.read()
        content_type = (response.headers.get('Content-Type') or '').split(';')[0].strip().lower()
        final_url = response.geturl()
    return data, content_type or _guess_type(final_url)


def _guess_type(url: str) -> str:
    path = urlparse(url).path.lower()
    if path.endswith('.ico'):
        return 'image/x-icon'
    if path.endswith('.png'):
        return 'image/png'
    if path.endswith(('.jpg', '.jpeg')):
        return 'image/jpeg'
    if path.endswith('.svg'):
        return 'image/svg+xml'
    if path.endswith('.webp'):
        return 'image/webp'
    return ''


def _looks_like_image(data: bytes, content_type: str) -> bool:
    if not data or len(data) < 16:
        return False
    if content_type.startswith('text/') or 'html' in content_type or 'json' in content_type:
        return False
    if data[:4] == b'\x00\x00\x01\x00' or data[:4] == b'\x00\x00\x02\x00':
        return True
    if data[:8] == b'\x89PNG\r\n\x1a\n':
        return True
    if data[:2] == b'\xff\xd8':
        return True
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return True
    if content_type in {'image/x-icon', 'image/vnd.microsoft.icon', 'image/png', 'image/jpeg', 'image/webp'}:
        return True
    return False


def _icon_hrefs_from_html(html: str, base_url: str) -> list[str]:
    pattern = re.compile(
        r'''<link\b[^>]*\brel\s*=\s*["']([^"']*)["'][^>]*>''',
        re.IGNORECASE,
    )
    href_pattern = re.compile(r'''\bhref\s*=\s*["']([^"']+)["']''', re.IGNORECASE)
    ranked: list[tuple[int, str]] = []
    for match in pattern.finditer(html):
        tag = match.group(0)
        rel = match.group(1).lower()
        href_match = href_pattern.search(tag)
        if not href_match:
            continue
        href = href_match.group(1).strip()
        if not href:
            continue
        score = -1
        if 'apple-touch-icon' in rel:
            score = 3
        elif 'icon' in rel and 'shortcut' in rel:
            score = 2
        elif rel == 'icon' or 'icon' in rel.split():
            score = 1
        if score < 0:
            continue
        if href.lower().endswith('.svg'):
            score -= 2
        ranked.append((score, urljoin(base_url, href)))
    ranked.sort(key=lambda item: item[0], reverse=True)
    seen = set()
    urls = []
    for _, url in ranked:
        if url not in seen:
            seen.add(url)
            urls.append(url)
    return urls


def convert_to_ico(source: Path, destination: Path) -> Path | None:
    """Write an .ico suitable for Windows executables/shortcuts."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    if source.suffix.lower() == '.ico':
        if source.resolve() != destination.resolve():
            destination.write_bytes(source.read_bytes())
        return destination
    try:
        from PIL import Image
    except ImportError:
        return None
    try:
        with Image.open(source) as image:
            image = image.convert('RGBA')
            sizes = [(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
            image.save(destination, format='ICO', sizes=sizes)
        return destination if destination.is_file() else None
    except Exception:
        return None


def write_bytes_as_ico(data: bytes, destination: Path, content_type: str = '') -> Path | None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    suffix = '.ico'
    ctype = content_type.lower()
    if 'png' in ctype or data[:8] == b'\x89PNG\r\n\x1a\n':
        suffix = '.png'
    elif data[:2] == b'\xff\xd8' or 'jpeg' in ctype:
        suffix = '.jpg'
    elif data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        suffix = '.webp'
    elif data[:4] in {b'\x00\x00\x01\x00', b'\x00\x00\x02\x00'} or 'icon' in ctype:
        destination.write_bytes(data)
        return destination

    temp = destination.with_suffix(suffix)
    temp.write_bytes(data)
    if suffix == '.ico':
        return temp
    result = convert_to_ico(temp, destination)
    if temp != destination and temp.exists():
        temp.unlink(missing_ok=True)
    return result


def fetch_remote_favicon(url: str, destination: Path, *, timeout: float = 6.0) -> Path | None:
    """Download the best available favicon for a remote origin into destination (.ico)."""
    from pyweber.packaging.runtime import normalize_remote_url

    origin = normalize_remote_url(url)
    parsed = urlparse(origin)
    base = f'{parsed.scheme}://{parsed.netloc}'
    candidates: list[str] = [
        urljoin(base + '/', 'favicon.ico'),
        urljoin(base + '/', 'favicon.png'),
        urljoin(base + '/', 'apple-touch-icon.png'),
    ]
    try:
        html_bytes, content_type = _download(base + '/', timeout=timeout)
        if 'html' in content_type or html_bytes.lstrip()[:1] == b'<':
            html = html_bytes.decode('utf-8', errors='ignore')
            candidates = _icon_hrefs_from_html(html, base + '/') + candidates
    except (HTTPError, URLError, TimeoutError, ValueError, OSError):
        pass

    seen = set()
    for candidate in candidates:
        if candidate in seen:
            continue
        seen.add(candidate)
        if candidate.lower().endswith('.svg'):
            continue
        try:
            data, content_type = _download(candidate, timeout=timeout)
        except (HTTPError, URLError, TimeoutError, ValueError, OSError):
            continue
        if not _looks_like_image(data, content_type):
            continue
        written = write_bytes_as_ico(data, destination, content_type)
        if written is not None and written.is_file():
            return written
    return None


def ensure_stage_icon(
    stage: Path,
    *,
    configured: Path | None = None,
    remote_url: str | None = None,
) -> Path | None:
    """Place ``icon.ico`` in the stage: configured → remote favicon → Pyweber favicon."""
    target = stage / 'icon.ico'
    if configured is not None and configured.is_file():
        converted = convert_to_ico(configured, target)
        if converted is not None:
            return converted
        if configured.suffix.lower() == '.ico':
            target.write_bytes(configured.read_bytes())
            return target

    if remote_url:
        fetched = fetch_remote_favicon(remote_url, target)
        if fetched is not None:
            return fetched

    fallback = pyweber_favicon_path()
    if fallback.is_file():
        target.write_bytes(fallback.read_bytes())
        return target
    return None
