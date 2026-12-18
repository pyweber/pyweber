"""Document language for spellcheck / accessibility — not UI translation."""

from __future__ import annotations

import os
import re

_LANG_RE = re.compile(r'^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$')


def normalize_lang(value) -> str:
    text = str(value or '').strip().replace('_', '-')
    if not text or not _LANG_RE.match(text):
        return ''
    parts = text.split('-')
    parts[0] = parts[0].lower()
    if len(parts) > 1 and len(parts[1]) == 2:
        parts[1] = parts[1].upper()
    return '-'.join(parts)


def configured_document_lang() -> str:
    """Return ``[app].lang`` or ``PYWEBER_LANG``; empty means leave the browser default."""
    env = normalize_lang(os.environ.get('PYWEBER_LANG'))
    if env:
        return env
    try:
        from pyweber.config.config import config

        return normalize_lang(config.get('app', 'lang'))
    except Exception:
        return ''
