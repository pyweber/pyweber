"""HTTP streaming responses for ASGI (NDJSON, SSE, raw chunked bodies)."""

from __future__ import annotations

import inspect
import json
from collections.abc import AsyncIterable, AsyncIterator, Iterable, Iterator
from datetime import datetime, timezone
from typing import Any, Union

from pyweber.models.request import Request
from pyweber.models.response import DEFAULT_CACHE_CONTROL
from pyweber.utils.security import get_allowed_origins, https_enabled, resolve_csp

Chunk = Union[bytes, str, dict[str, Any], list[Any]]
BodyIterator = Union[AsyncIterable[Chunk], Iterable[Chunk]]

SSE_MEDIA_TYPE = 'text/event-stream'
NDJSON_MEDIA_TYPE = 'application/x-ndjson'

STREAMING_UNSUPPORTED_MSG = (
    'StreamingResponse requires an ASGI server (e.g. uvicorn). '
    'The built-in HttpServer does not support streaming responses.'
)


def is_streaming_response(obj: Any) -> bool:
    return isinstance(obj, StreamingResponse)


def encode_stream_chunk(chunk: Chunk, *, sse: bool = False) -> bytes:
    """Encode one yielded value to wire bytes."""
    if sse:
        return _encode_sse_chunk(chunk)
    if isinstance(chunk, bytes):
        return chunk
    if isinstance(chunk, str):
        return chunk.encode('utf-8')
    if isinstance(chunk, (dict, list)):
        return (json.dumps(chunk, ensure_ascii=False) + '\n').encode('utf-8')
    raise TypeError(
        f'StreamingResponse chunks must be bytes, str, dict, or list; got {type(chunk).__name__}'
    )


def _encode_sse_chunk(chunk: Chunk) -> bytes:
    if isinstance(chunk, bytes):
        text = chunk.decode('utf-8')
        return f'data: {text}\n\n'.encode('utf-8')
    if isinstance(chunk, str):
        return f'data: {chunk}\n\n'.encode('utf-8')
    if isinstance(chunk, list):
        return f'data: {json.dumps(chunk, ensure_ascii=False)}\n\n'.encode('utf-8')
    if not isinstance(chunk, dict):
        raise TypeError(
            f'SSE chunks must be bytes, str, dict, or list; got {type(chunk).__name__}'
        )

    # Structured SSE: event / data / id / retry. Bare dicts without those keys
    # are sent as a single data: JSON object.
    known = {'event', 'data', 'id', 'retry'}
    if not known.intersection(chunk.keys()):
        return f'data: {json.dumps(chunk, ensure_ascii=False)}\n\n'.encode('utf-8')

    lines: list[str] = []
    event = chunk.get('event')
    if event is not None:
        lines.append(f'event: {event}')
    event_id = chunk.get('id')
    if event_id is not None:
        lines.append(f'id: {event_id}')
    retry = chunk.get('retry')
    if retry is not None:
        lines.append(f'retry: {int(retry)}')

    data = chunk.get('data', '')
    if isinstance(data, (dict, list)):
        data_text = json.dumps(data, ensure_ascii=False)
    elif data is None:
        data_text = ''
    else:
        data_text = str(data)

    for line in data_text.splitlines() or ['']:
        lines.append(f'data: {line}')

    return ('\n'.join(lines) + '\n\n').encode('utf-8')


class StreamingResponse:
    """ASGI streaming response. Not supported by the built-in HttpServer."""

    is_streaming = True

    def __init__(
        self,
        content: BodyIterator,
        status: int = 200,
        *,
        media_type: str = 'application/octet-stream',
        headers: dict[str, Any] | None = None,
        cookies: dict[str, str] | None = None,
        request: Request | None = None,
        route: str | None = None,
        sse: bool = False,
    ):
        if content is None:
            raise TypeError('StreamingResponse content iterator is required')

        self._iterator = content
        self._sse = bool(sse)
        self._status = int(status)
        self._media_type = SSE_MEDIA_TYPE if self._sse else media_type
        self._closed = False

        if request is None:
            request = Request.stub(method='GET', path=route or '/')
        cookies = cookies if cookies is not None else {}
        route = route if route is not None else (getattr(request, 'path', None) or '/')

        request_headers = (
            request.accept_control_request_headers
            or 'Content-Type, Authorization, X-Requested-With, Accept, X-CSRF-Token'
        )

        self.__request = request
        content_type = self._media_type
        if 'charset=' not in content_type.lower() and not content_type.startswith(
            'application/octet-stream'
        ):
            content_type = f'{content_type}; charset=UTF-8'

        self.__headers: dict[str, Any] = {
            'Content-Type': content_type,
            'Connection': 'keep-alive',
            'Cache-Control': 'no-cache' if self._sse else DEFAULT_CACHE_CONTROL,
            'Pragma': 'no-cache',
            'Vary': 'Accept-Encoding',
            'Method': request.method,
            'Http-Version': request.scheme,
            'Status': self._status,
            'Server': 'Pyweber/1.0',
            'Date': datetime.now(timezone.utc).strftime('%a, %d %b %Y %H:%M:%S GMT'),
            'Set-Cookie': cookies,
            'Request-Path': request.full_path,
            'Response-Path': route,
            'X-Content-Type-Options': 'nosniff',
            'X-Frame-Options': 'DENY',
            'Referrer-Policy': 'strict-origin-when-cross-origin',
            'X-Forwarded-Proto': 'https' if https_enabled() else 'http',
            'X-Forwarded-Host': getattr(request, 'host', None) or 'localhost',
        }
        if self._sse:
            self.__headers['X-Accel-Buffering'] = 'no'

        csp = resolve_csp()
        if csp:
            self.__headers['Content-Security-Policy'] = csp

        if https_enabled():
            self.__headers['Strict-Transport-Security'] = 'max-age=31536000; includeSubDomains'

        self._apply_cors(request, request_headers)

        if headers:
            for key, value in headers.items():
                if value is None:
                    self.__headers.pop(key, None)
                else:
                    self.__headers[key] = value

        # Streaming never advertises a fixed length.
        self.__headers.pop('Content-Length', None)

    @classmethod
    def sse(
        cls,
        content: BodyIterator,
        status: int = 200,
        **kwargs: Any,
    ) -> StreamingResponse:
        kwargs.pop('sse', None)
        kwargs.pop('media_type', None)
        return cls(content, status=status, media_type=SSE_MEDIA_TYPE, sse=True, **kwargs)

    def _apply_cors(self, request: Request, request_headers: str):
        origin = request.origin
        allowed = get_allowed_origins()
        if origin and origin.rstrip('/') in allowed:
            self.__headers['Access-Control-Allow-Origin'] = origin
            self.__headers['Access-Control-Allow-Methods'] = 'GET, POST, PUT, DELETE, OPTIONS, PATCH'
            self.__headers['Access-Control-Allow-Headers'] = request_headers
            self.__headers['Access-Control-Allow-Credentials'] = 'true'
            vary = self.__headers.get('Vary', '')
            if 'Origin' not in str(vary):
                self.__headers['Vary'] = f'{vary}, Origin' if vary else 'Origin'

    @property
    def status_code(self) -> int:
        return self._status

    @property
    def headers(self) -> dict[str, Any]:
        return self.__headers

    @property
    def request(self) -> Request:
        return self.__request

    @property
    def cookies(self) -> dict:
        cookies = self.__headers.get('Set-Cookie', {})
        return cookies if isinstance(cookies, dict) else {}

    @property
    def response_type(self) -> str:
        return self.__headers.get('Content-Type', self._media_type)

    @property
    def response_content(self) -> bytes:
        return b''

    @property
    def media_type(self) -> str:
        return self._media_type

    @property
    def is_sse(self) -> bool:
        return self._sse

    def set_header(self, key: str, value: Any):
        self.__headers[key] = value
        if key.lower() == 'content-length':
            self.__headers.pop('Content-Length', None)

    def update_header(self, key: str, /, value: Any):
        if key in self.__headers:
            self.__headers[key] = value

    @property
    def build_response(self) -> bytes:
        raise RuntimeError(STREAMING_UNSUPPORTED_MSG)

    async def aiter_bytes(self) -> AsyncIterator[bytes]:
        """Yield encoded body chunks until the iterator is exhausted or closed."""
        try:
            async for chunk in self._iterate():
                if self._closed:
                    break
                yield encode_stream_chunk(chunk, sse=self._sse)
        finally:
            await self.aclose()

    async def _iterate(self) -> AsyncIterator[Chunk]:
        iterator = self._iterator
        if hasattr(iterator, '__aiter__'):
            async for item in iterator:  # type: ignore[union-attr]
                yield item
            return

        if inspect.isasyncgen(iterator):
            async for item in iterator:
                yield item
            return

        if inspect.isgenerator(iterator) or isinstance(iterator, Iterator):
            for item in iterator:
                yield item
            return

        if isinstance(iterator, Iterable):
            for item in iterator:
                yield item
            return

        raise TypeError(
            'StreamingResponse content must be an async or sync iterable '
            f'(got {type(iterator).__name__})'
        )

    async def aclose(self):
        if self._closed:
            return
        self._closed = True
        iterator = self._iterator
        aclose = getattr(iterator, 'aclose', None)
        if callable(aclose):
            result = aclose()
            if inspect.isawaitable(result):
                await result
            return
        close = getattr(iterator, 'close', None)
        if callable(close):
            close()

    def __repr__(self) -> str:
        return (
            f'StreamingResponse(status={self._status}, media_type={self._media_type!r}, '
            f'sse={self._sse})'
        )


__all__ = [
    'StreamingResponse',
    'is_streaming_response',
    'encode_stream_chunk',
    'SSE_MEDIA_TYPE',
    'NDJSON_MEDIA_TYPE',
    'STREAMING_UNSUPPORTED_MSG',
]
