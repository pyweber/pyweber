import asyncio
import os
from typing import TYPE_CHECKING, Callable, Any

from pyweber.models.create_app import CreateApp, CreatApp
from pyweber.models.request import Request, ClientInfo
from pyweber.connection.websocket import WebsocketManager

if TYPE_CHECKING:
    from pyweber.pyweber.pyweber import Pyweber

WS_RUNNING = False
ws_server = WebsocketManager(app=lambda: ..., protocol='uvicorn')

def run(
        target: Callable = None,
        reload_mode: bool = False,
        cert_file: str = None,
        key_file: str = None,
        host: str = None,
        port: int = None,
        route: str = None,
        disable_ws: bool = False,
        reload_extensions: list[str] = None,
        ignore_reload_time: int = 10,
        mobile: bool = False,
        **kwargs
    ):
    """
    For running the pyweber project.
    ```python
    import pyweber as pw

    def main(app: pw.Pyweber):
        app.add_route(
            route='/',
            template=pw.Template(template='Hello, world')
        )

    if __name__ == '__main__':
        pw.run(target=main)
    ```

    Or, your can create the project using route decoratores
    ```python
    import pyweber as pw

    app = pw.Pyweber()

    @route('/')
    def home():
        return pw.Template(template='Hello, world')

    if __name__ == '__main__':
        app.run()
    ```

    To serve static files, you need to specify all directories as argument when create the app or use **static** method

    ```
    import pyweber as pw

    app = pw.Pyweber('static')

    # Or using Pyweber method to add static directory
    app.static('assets')
    ```
    ---
    More details: https://pyweber.dev
    """

    kwargs = {
        'reload_mode': reload_mode,
        'cert_file': cert_file,
        'key_file': key_file,
        'host': host,
        'port': port,
        'route': route,
        'disable_ws': disable_ws,
        'reload_extensions': reload_extensions or [],
        'ignore_reload_time': ignore_reload_time,
        'mobile': mobile,
        **kwargs
    }

    if target and not callable(target):
        raise TypeError('The target must be callable function')

    CreateApp(target=target, **kwargs).run()

def encode_header(headers: dict[str, Any], /, *ignore_headers: str):
    """Encode response headers for ASGI, skipping internal bookkeeping keys."""
    from pyweber.models.response import INTERNAL_RESPONSE_HEADERS

    ignored = {h.strip().lower() for h in ignore_headers} | set(INTERNAL_RESPONSE_HEADERS)
    byte_headers: list[tuple[bytes, bytes]] = []

    for header, value in headers.items():
        key = header.strip().lower()
        if key in ignored:
            continue
        byte_headers.append((key.encode(), str(value).encode()))

    return byte_headers

async def run_as_asgi(scope, receive, send, app: 'Pyweber', target: Callable = None):
    global WS_RUNNING
    global ws_server

    from pyweber.utils.security import assert_asgi_runtime

    if scope.get('type') == 'lifespan':
        while True:
            message = await receive()
            kind = message.get('type')
            if kind == 'lifespan.startup':
                try:
                    assert_asgi_runtime()
                except Exception as exc:
                    await send({'type': 'lifespan.startup.failed', 'message': str(exc)})
                    return
                await send({'type': 'lifespan.startup.complete'})
            elif kind == 'lifespan.shutdown':
                await send({'type': 'lifespan.shutdown.complete'})
                return
        return

    assert_asgi_runtime()

    body = b""
    if scope["type"] == "http":
        more_body = True
        while more_body:
            message = await receive()
            body += message.get("body", b"")
            more_body = message.get("more_body", False)

    client_info = scope.get('client', (None, 0))
    request = Request(
        headers=scope,
        body=body,
        client_info=ClientInfo(
            host=client_info[0],
            port=client_info[-1]
        )
    )

    ws_server.protocol = 'uvicorn'

    if not WS_RUNNING:
        WS_RUNNING = True

        ws_server.app = app
        app.ws_server = ws_server

        if target and callable(target):
            target(app)

    if scope.get('type') == 'websocket':
        await ws_server(scope, receive, send)

    elif scope.get('type') == 'lifespan':
        pass

    elif scope.get('type') == 'http':
        os.environ['PYWEBER_WS_PORT'] = str(request.port)
        response = await app.get_response(request=request)

        headers = encode_header(response.headers, 'set-cookie', 'code')

        set_cookies = response.headers.get('Set-Cookie', {})
        if isinstance(set_cookies, dict):
            for cookie in set_cookies.values():
                headers.append((b'set-cookie', cookie.encode()))

        await send({
            'type': 'http.response.start',
            'status': response.status_code,
            'headers': headers
        })

        from pyweber.models.streaming import is_streaming_response

        if is_streaming_response(response):
            await _send_streaming_body(response, receive, send)
        else:
            await send({
                'type': 'http.response.body',
                'body': response.response_content
            })


async def _send_streaming_body(response, receive, send):
    """Send StreamingResponse chunks; cancel the iterator on client disconnect."""

    async def watch_disconnect():
        while True:
            message = await receive()
            if message.get('type') == 'http.disconnect':
                return

    async def pump_body():
        async for chunk in response.aiter_bytes():
            await send({
                'type': 'http.response.body',
                'body': chunk,
                'more_body': True,
            })
        await send({
            'type': 'http.response.body',
            'body': b'',
            'more_body': False,
        })

    body_task = asyncio.create_task(pump_body())
    disconnect_task = asyncio.create_task(watch_disconnect())
    done, pending = await asyncio.wait(
        {body_task, disconnect_task},
        return_when=asyncio.FIRST_COMPLETED,
    )
    for task in pending:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    if body_task.cancelled():
        await response.aclose()
        return

    exc = body_task.exception()
    if exc is not None:
        raise exc
