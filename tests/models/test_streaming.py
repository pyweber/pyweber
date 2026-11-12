"""Unit tests for StreamingResponse and SSE/NDJSON framing."""

from __future__ import annotations

import asyncio

import pytest

from pyweber.models.streaming import (
    STREAMING_UNSUPPORTED_MSG,
    StreamingResponse,
    encode_stream_chunk,
    is_streaming_response,
)
from pyweber.models.request import Request, ClientInfo
from pyweber.pyweber.pyweber import Pyweber
from pyweber.services.response_pipeline import ResponsePipeline


def _req(path: str = '/stream') -> Request:
    return Request(
        headers=f'GET {path} HTTP/1.1\r\nHost: localhost\r\nAccept-Encoding: gzip\r\n\r\n',
        body=b'',
        client_info=ClientInfo(host='127.0.0.1', port=0),
    )


class TestEncodeStreamChunk:
    def test_ndjson_dict(self):
        assert encode_stream_chunk({'step': 1}) == b'{"step": 1}\n'

    def test_raw_bytes_and_str(self):
        assert encode_stream_chunk(b'abc') == b'abc'
        assert encode_stream_chunk('hi') == b'hi'

    def test_sse_structured(self):
        framed = encode_stream_chunk(
            {'event': 'progress', 'data': {'pct': 10}, 'id': '1'},
            sse=True,
        )
        assert framed == b'event: progress\nid: 1\ndata: {"pct": 10}\n\n'

    def test_sse_plain_dict(self):
        framed = encode_stream_chunk({'pct': 10}, sse=True)
        assert framed == b'data: {"pct": 10}\n\n'

    def test_sse_string(self):
        assert encode_stream_chunk('hello', sse=True) == b'data: hello\n\n'


class TestStreamingResponse:
    @pytest.mark.asyncio
    async def test_aiter_ndjson(self):
        async def gen():
            yield {'a': 1}
            yield {'b': 2}

        resp = StreamingResponse(gen(), media_type='application/x-ndjson')
        assert is_streaming_response(resp)
        assert 'Content-Length' not in resp.headers
        chunks = [chunk async for chunk in resp.aiter_bytes()]
        assert chunks == [b'{"a": 1}\n', b'{"b": 2}\n']

    @pytest.mark.asyncio
    async def test_sse_factory(self):
        def gen():
            yield {'event': 'done', 'data': {'ok': True}}

        resp = StreamingResponse.sse(gen())
        assert resp.is_sse is True
        assert 'text/event-stream' in resp.headers['Content-Type']
        assert resp.headers.get('X-Accel-Buffering') == 'no'
        chunks = [chunk async for chunk in resp.aiter_bytes()]
        assert chunks == [b'event: done\ndata: {"ok": true}\n\n']

    def test_build_response_raises(self):
        resp = StreamingResponse(iter([b'x']))
        with pytest.raises(RuntimeError, match='ASGI'):
            _ = resp.build_response

    @pytest.mark.asyncio
    async def test_pipeline_skips_gzip(self):
        app = Pyweber()
        pipeline = ResponsePipeline(app)

        async def gen():
            yield b'x' * 1000

        resp = StreamingResponse(gen(), media_type='text/plain')
        out = pipeline.finalize(_req(), resp)
        assert out is resp
        assert 'Content-Encoding' not in resp.headers


class TestStreamingViaGetResponse:
    @pytest.mark.asyncio
    async def test_route_returns_streaming_response(self):
        app = Pyweber()

        async def handler(**kwargs):
            async def gen():
                yield {'n': 1}
                yield {'n': 2}

            return StreamingResponse(gen(), media_type='application/x-ndjson')

        app.add_route(route='/events', template=handler, methods=['GET'])
        response = await app.get_response(_req('/events'))
        assert is_streaming_response(response)
        body = b''.join([chunk async for chunk in response.aiter_bytes()])
        assert body == b'{"n": 1}\n{"n": 2}\n'

    @pytest.mark.asyncio
    async def test_aclose_closes_async_generator(self):
        closed = asyncio.Event()

        async def gen():
            try:
                yield b'one'
                await asyncio.sleep(10)
                yield b'two'
            finally:
                closed.set()

        resp = StreamingResponse(gen())
        agen = resp.aiter_bytes()
        assert await agen.__anext__() == b'one'
        await resp.aclose()
        await agen.aclose()
        assert resp._closed is True
        await asyncio.wait_for(closed.wait(), timeout=1)


def test_streaming_unsupported_message():
    assert 'ASGI' in STREAMING_UNSUPPORTED_MSG
