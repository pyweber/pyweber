import asyncio
import json

import pytest

from pyweber.models.run import encode_header, run_as_asgi
from pyweber.models.streaming import StreamingResponse
from pyweber.pyweber.pyweber import Pyweber
from pyweber.core.template import Template
import pyweber.models.run as run_module


@pytest.fixture(autouse=True)
def reset_ws_state():
    run_module.WS_RUNNING = False
    yield
    run_module.WS_RUNNING = False


@pytest.fixture
def asgi_app():
    app = Pyweber()
    app.add_route(
        route='/',
        template=Template(template='<html><body>ASGI OK</body></html>'),
        methods=['GET'],
    )
    return app


class TestEncodeHeader:
    def test_skips_ignored_headers_case_insensitive(self):
        headers = {
            'Content-Type': 'text/html',
            'Set-Cookie': {'a': 'a=1'},
            'Code': 200,
        }
        encoded = encode_header(headers, 'set-cookie', 'code')
        names = [h[0] for h in encoded]
        assert b'content-type' in names
        assert b'set-cookie' not in names
        assert b'code' not in names

    def test_strips_internal_bookkeeping_headers(self):
        headers = {
            'Content-Type': 'text/html',
            'Method': 'GET',
            'Status': 200,
            'Request-Path': '/',
            'Response-Path': '/',
            'Http-Version': 'HTTP/1.1',
            'Access-Control-Allow-Origin': 'https://app.example',
        }
        encoded = encode_header(headers)
        names = {h[0] for h in encoded}
        assert b'content-type' in names
        assert b'access-control-allow-origin' in names
        assert b'method' not in names
        assert b'status' not in names
        assert b'request-path' not in names


class TestRunAsAsgiHttp:
    @pytest.mark.asyncio
    async def test_http_request_response_cycle(self, asgi_app):
        scope = {
            'type': 'http',
            'method': 'GET',
            'scheme': 'http',
            'http_version': '1.1',
            'raw_path': b'/',
            'query_string': b'',
            'headers': [(b'host', b'localhost:8800')],
        }
        body_chunks = [{'type': 'http.request', 'body': b'', 'more_body': False}]
        sent = []

        async def receive():
            return body_chunks.pop(0)

        async def send(message):
            sent.append(message)

        await run_as_asgi(scope, receive, send, app=asgi_app)

        start = next(m for m in sent if m['type'] == 'http.response.start')
        body = next(m for m in sent if m['type'] == 'http.response.body')

        assert start['status'] == 200
        assert b'ASGI OK' in body['body']

    @pytest.mark.asyncio
    async def test_http_with_set_cookie(self, asgi_app):
        def handler(request, **kwargs):
            asgi_app.set_cookie('token', 'secret')
            return Template(template='logged')

        asgi_app.add_route(route='/login', template=handler, methods=['GET'])

        scope = {
            'type': 'http',
            'method': 'GET',
            'scheme': 'http',
            'http_version': '1.1',
            'raw_path': b'/login',
            'query_string': b'',
            'headers': [(b'host', b'localhost:8800')],
        }

        async def receive():
            return {'type': 'http.request', 'body': b'', 'more_body': False}

        sent = []

        async def send(message):
            sent.append(message)

        await run_as_asgi(scope, receive, send, app=asgi_app)

        start = next(m for m in sent if m['type'] == 'http.response.start')
        cookie_headers = [h for h in start['headers'] if h[0] == b'set-cookie']
        assert any(b'token=secret' in h[1] for h in cookie_headers)

    @pytest.mark.asyncio
    async def test_lifespan_startup_and_shutdown(self, asgi_app):
        scope = {'type': 'lifespan'}
        pending = [
            {'type': 'lifespan.startup'},
            {'type': 'lifespan.shutdown'},
        ]
        sent = []

        async def receive():
            return pending.pop(0)

        async def send(message):
            sent.append(message)

        await run_as_asgi(scope, receive, send, app=asgi_app)
        assert [message['type'] for message in sent] == [
            'lifespan.startup.complete',
            'lifespan.shutdown.complete',
        ]

    @pytest.mark.asyncio
    async def test_cors_headers_on_asgi_wire(self, asgi_app, monkeypatch):
        monkeypatch.setenv('PYWEBER_ALLOWED_ORIGINS', 'https://app.example')
        scope = {
            'type': 'http',
            'method': 'GET',
            'scheme': 'http',
            'http_version': '1.1',
            'raw_path': b'/',
            'query_string': b'',
            'headers': [
                (b'host', b'localhost:8800'),
                (b'origin', b'https://app.example'),
            ],
        }
        body_chunks = [{'type': 'http.request', 'body': b'', 'more_body': False}]
        sent = []

        async def receive():
            return body_chunks.pop(0)

        async def send(message):
            sent.append(message)

        await run_as_asgi(scope, receive, send, app=asgi_app)
        start = next(m for m in sent if m['type'] == 'http.response.start')
        header_map = {k: v for k, v in start['headers']}
        assert header_map.get(b'access-control-allow-origin') == b'https://app.example'
        assert b'method' not in header_map
        assert b'status' not in header_map
        assert b'request-path' not in header_map


class TestRunAsAsgiStreaming:
    @pytest.mark.asyncio
    async def test_ndjson_multiple_body_chunks(self):
        app = Pyweber()

        async def handler(**kwargs):
            async def gen():
                yield {'step': 1}
                yield {'step': 2}

            return StreamingResponse(gen(), media_type='application/x-ndjson')

        app.add_route(route='/events', template=handler, methods=['GET'])

        scope = {
            'type': 'http',
            'method': 'GET',
            'scheme': 'http',
            'http_version': '1.1',
            'raw_path': b'/events',
            'query_string': b'',
            'headers': [(b'host', b'localhost:8800')],
        }
        pending = [{'type': 'http.request', 'body': b'', 'more_body': False}]
        sent = []

        async def receive():
            if pending:
                return pending.pop(0)
            await asyncio.Future()

        async def send(message):
            sent.append(message)

        await run_as_asgi(scope, receive, send, app=app)

        start = next(m for m in sent if m['type'] == 'http.response.start')
        header_map = {k: v for k, v in start['headers']}
        assert b'content-length' not in header_map
        assert b'application/x-ndjson' in header_map[b'content-type']

        bodies = [m for m in sent if m['type'] == 'http.response.body']
        assert len(bodies) >= 3
        assert bodies[0]['more_body'] is True
        assert bodies[0]['body'] == b'{"step": 1}\n'
        assert bodies[1]['body'] == b'{"step": 2}\n'
        assert bodies[-1]['more_body'] is False
        assert bodies[-1]['body'] == b''

    @pytest.mark.asyncio
    async def test_sse_content_type(self):
        app = Pyweber()

        async def handler(**kwargs):
            async def gen():
                yield {'event': 'ping', 'data': 'ok'}

            return StreamingResponse.sse(gen())

        app.add_route(route='/sse', template=handler, methods=['GET'])

        scope = {
            'type': 'http',
            'method': 'GET',
            'scheme': 'http',
            'http_version': '1.1',
            'raw_path': b'/sse',
            'query_string': b'',
            'headers': [(b'host', b'localhost:8800')],
        }
        pending = [{'type': 'http.request', 'body': b'', 'more_body': False}]
        sent = []

        async def receive():
            if pending:
                return pending.pop(0)
            await asyncio.Future()

        async def send(message):
            sent.append(message)

        await run_as_asgi(scope, receive, send, app=app)
        start = next(m for m in sent if m['type'] == 'http.response.start')
        header_map = {k: v for k, v in start['headers']}
        assert b'text/event-stream' in header_map[b'content-type']
        bodies = [m['body'] for m in sent if m['type'] == 'http.response.body' and m['body']]
        assert bodies[0] == b'event: ping\ndata: ok\n\n'

    @pytest.mark.asyncio
    async def test_disconnect_cancels_generator(self):
        app = Pyweber()
        closed = asyncio.Event()

        async def handler(**kwargs):
            async def gen():
                try:
                    yield {'n': 1}
                    await asyncio.sleep(30)
                    yield {'n': 2}
                finally:
                    closed.set()

            return StreamingResponse(gen(), media_type='application/x-ndjson')

        app.add_route(route='/slow', template=handler, methods=['GET'])

        scope = {
            'type': 'http',
            'method': 'GET',
            'scheme': 'http',
            'http_version': '1.1',
            'raw_path': b'/slow',
            'query_string': b'',
            'headers': [(b'host', b'localhost:8800')],
        }
        queue = asyncio.Queue()
        await queue.put({'type': 'http.request', 'body': b'', 'more_body': False})
        sent = []

        async def receive():
            return await queue.get()

        async def send(message):
            sent.append(message)
            if (
                message.get('type') == 'http.response.body'
                and message.get('more_body')
                and message.get('body')
            ):
                await queue.put({'type': 'http.disconnect'})

        await run_as_asgi(scope, receive, send, app=app)
        await asyncio.wait_for(closed.wait(), timeout=2)
        bodies = [m for m in sent if m['type'] == 'http.response.body']
        assert any(b'{"n": 1}' in m.get('body', b'') for m in bodies)
        assert not any(b'{"n": 2}' in m.get('body', b'') for m in bodies)


class TestRunFunction:
    def test_run_rejects_non_callable_target(self):
        from pyweber.models.run import run

        with pytest.raises(TypeError, match='callable'):
            run(target='not-callable')
