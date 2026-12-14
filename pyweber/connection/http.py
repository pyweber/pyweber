import socket
import ssl
import os
import shutil
import re
import errno
import asyncio
import threading

from typing import Union, Any
from concurrent.futures import ThreadPoolExecutor

from pyweber.pyweber.pyweber import Pyweber
from pyweber.utils.async_utils import async_timeout
from pyweber.utils.utils import Colors, PrintLine
from pyweber.utils.security import assert_runtime_binding, decode_cookie_value, get_max_body_size
from pyweber.models.request import Request, ClientInfo
from pyweber.models.streaming import STREAMING_UNSUPPORTED_MSG, is_streaming_response
from pyweber.connection.websocket import WebsocketUpgrade, WebsocketServer
from pyweber.connection.selector import IOSelector
from pyweber.utils.types import ContentTypes, HTTPStatusCode

def _is_loopback_peer(host: str) -> bool:
    value = str(host or '').strip().lower()
    if value.startswith('::ffff:'):
        value = value[7:]
    return value in {'127.0.0.1', '::1', 'localhost'} or value.startswith('127.')


class HttpServer:
    def __init__(self, *args, **kwargs):
        self.port: int = None
        self.host: str = None
        self.route: str = None
        self.mobile: bool = False
        self.timeout: float = None
        self.ssl_context: ssl.SSLContext = None
        self.__app: Pyweber = None
        self._pool = ThreadPoolExecutor(max_workers=100)  # só para HTTP
        self._stop = threading.Event()
        self._ready = threading.Event()

    def wait_until_ready(self, timeout: float = 20) -> bool:
        return self._ready.wait(timeout)

    def stop(self) -> None:
        self._stop.set()

    @property
    def app(self): return self.__app

    @app.setter
    def app(self, value):
        self.__app = value

    async def send_data(self, client: Union[socket.socket, ssl.SSLSocket], data: bytes):
        client.sendall(data)

    def setup_ssl(self, cert_file: str, key_file: str):
        context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        context.load_cert_chain(certfile=cert_file, keyfile=key_file)
        self.ssl_context = context
        PrintLine(text=f"{Colors.GREEN}SSL configuration successful{Colors.RESET}")

    async def read_data(self, client, length: int):
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, client.recv, length)

    def _parse_cookies(self, header_text: str) -> dict[str, str]:
        cookies = {}
        match = re.search(r'(?im)^Cookie:\s*(.+)$', header_text)
        if not match:
            return cookies
        for part in match.group(1).split(';'):
            if '=' not in part:
                continue
            name, value = part.split('=', 1)
            cookies[name.strip()] = decode_cookie_value(value.strip())
        return cookies

    async def _send_simple_error(self, client, code: int, body: bytes, content_type: str = 'text/plain'):
        reason = HTTPStatusCode.search_by_code(code) if hasattr(HTTPStatusCode, 'search_by_code') else f'{code}'
        response = (
            f'HTTP/1.1 {reason}\r\n'
            f'Content-Type: {content_type}; charset=UTF-8\r\n'
            f'Content-Length: {len(body)}\r\n'
            'Connection: close\r\n\r\n'
        ).encode() + body
        await self.send_data(client, response)

    async def process_request(self, client: Union[socket.socket, ssl.SSLSocket]):
        try:
            request_data = bytearray()
            async with async_timeout(self.timeout):
                while b'\r\n\r\n' not in request_data:
                    chunk = await self.read_data(client, 4096)
                    if not chunk: break
                    request_data.extend(chunk)

            header_bytes, _, body_start = request_data.partition(b'\r\n\r\n')
            header_text = header_bytes.decode('iso-8859-1')

            content_length = 0
            content_match = re.search(r"Content-Length: (\d+)", header_text, re.IGNORECASE)
            if content_match:
                content_length = int(content_match.group(1))

            max_body = get_max_body_size()
            if content_length > max_body:
                await self._send_simple_error(
                    client,
                    413,
                    b'Payload Too Large',
                )
                return None, None

            body = bytearray(body_start)
            if len(body) > max_body:
                await self._send_simple_error(client, 413, b'Payload Too Large')
                return None, None

            async with async_timeout(self.timeout):
                while len(body) < content_length:
                    remaining = min(content_length - len(body), max_body - len(body) + 1)
                    chunk = await self.read_data(client, remaining)
                    if not chunk:
                        break
                    body.extend(chunk)
                    if len(body) > max_body:
                        await self._send_simple_error(client, 413, b'Payload Too Large')
                        return None, None

            return header_bytes, bytes(body)

        except (asyncio.TimeoutError, TimeoutError):
            PrintLine(text="Request timeout — client too slow or connection hung", level="WARNING")
            return b'', b''

    async def handle_http(self, client: Union[socket.socket, ssl.SSLSocket]):
        """Requisições HTTP normais — curta duração, corre no pool."""
        try:
            headers, body = await self.process_request(client)

            if headers is None or not headers:
                return

            client_details = client.getpeername()
            client_info = ClientInfo(
                host=client_details[0] or 'unknown',
                port=client_details[-1] or 0
            )

            request = Request(
                headers=headers.decode('iso-8859-1'),
                body=body,
                client_info=client_info
            )

            response = await self.app.get_response(request)
            if is_streaming_response(response):
                raise RuntimeError(STREAMING_UNSUPPORTED_MSG)
            await self.send_data(client, response.build_response)

        except TypeError:
            pass
        except Exception as e:
            PrintLine(f'HTTP Error: {e}', level='ERROR')
        finally:
            client.close()

    async def handle_websocket(self, client: Union[socket.socket, ssl.SSLSocket]):
        """WebSocket — longa duração, corre em thread dedicada fora do pool."""
        try:
            headers, body = await self.process_request(client)

            if headers is None or not headers:
                return

            request = Request(
                headers=headers.decode('iso-8859-1'),
                body=body,
                client_info=ClientInfo(host='unknown', port=0)
            )

            upgrade = WebsocketUpgrade(headers=headers)
            await self.send_data(client, upgrade.upgrade_response.encode('utf-8'))

            ws_connection = WebsocketServer(client, cookies=dict(request.cookies))
            await self.app.ws_server.connect_wsgi(ws_connection=ws_connection)

        except TypeError:
            pass
        except Exception as e:
            PrintLine(f'WebSocket Error: {e}', level='ERROR')
        finally:
            client.close()

    def _peek_is_websocket(self, client: Union[socket.socket, ssl.SSLSocket]) -> tuple[bool, bytes]:
        """Lê os headers sem consumir — detecta se é WS ou HTTP."""
        try:
            client.settimeout(5)  # 5s é mais que suficiente para headers chegarem
            request_data = bytearray()

            while b'\r\n\r\n' not in request_data:
                chunk = client.recv(4096)
                if not chunk:
                    break
                request_data.extend(chunk)

            return b'Connection: Upgrade' in request_data, bytes(request_data)

        except Exception:
            return False, b''

    def _dispatch_client(self, client: Union[socket.socket, ssl.SSLSocket]):
        """Decide se é WS ou HTTP e despacha para o sítio certo.
        Corre numa thread dedicada — NÃO ocupa o pool HTTP durante o peek."""
        try:
            is_ws, raw = self._peek_is_websocket(client)

            # Browsers open speculative (preconnect) sockets that never send a request.
            if b'\r\n\r\n' not in raw:
                client.close()
                return

            if is_ws:
                # Thread dedicada para WS — longa duração
                threading.Thread(
                    target=asyncio.run,
                    args=(self._handle_websocket_raw(client, raw),),
                    daemon=True
                ).start()
            else:
                # Só submete ao pool DEPOIS do peek — pool livre para processar
                self._pool.submit(asyncio.run, self._handle_http_raw(client, raw))

        except Exception as e:
            PrintLine(f'Dispatch Error: {e}', level='ERROR')
            client.close()

    async def _handle_http_raw(self, client, raw: bytes):
        """HTTP com dados já lidos."""
        try:
            header_bytes, _, body_start = raw.partition(b'\r\n\r\n')
            header_text = header_bytes.decode('iso-8859-1')

            content_length = 0
            match = re.search(r"Content-Length: (\d+)", header_text, re.IGNORECASE)
            if match:
                content_length = int(match.group(1))

            max_body = get_max_body_size()
            if content_length > max_body:
                await self._send_simple_error(client, 413, b'Payload Too Large')
                return

            body = bytearray(body_start)
            async with async_timeout(self.timeout):
                while len(body) < content_length:
                    remaining = min(content_length - len(body), max_body - len(body) + 1)
                    chunk = await asyncio.get_event_loop().run_in_executor(
                        None, client.recv, remaining
                    )
                    if not chunk:
                        break
                    body.extend(chunk)
                    if len(body) > max_body:
                        await self._send_simple_error(client, 413, b'Payload Too Large')
                        return

            client_details = client.getpeername()
            client_info = ClientInfo(
                host=client_details[0] or 'unknown',
                port=client_details[-1] or 0
            )

            request = Request(
                headers=header_bytes.decode('iso-8859-1'),
                body=bytes(body),
                client_info=client_info
            )

            response = await self.app.get_response(request)
            if is_streaming_response(response):
                raise RuntimeError(STREAMING_UNSUPPORTED_MSG)
            client.sendall(response.build_response)

        except TypeError:
            pass
        except Exception as e:
            PrintLine(f'HTTP Error: {e}', level='ERROR')
        finally:
            client.close()

    async def _handle_websocket_raw(self, client, raw: bytes):
        """WebSocket com headers já lidos."""
        try:
            header_bytes = raw.partition(b'\r\n\r\n')[0]
            header_text = header_bytes.decode('iso-8859-1')
            cookies = self._parse_cookies(header_text)

            upgrade = WebsocketUpgrade(headers=header_bytes)
            client.sendall(upgrade.upgrade_response.encode('utf-8'))

            ws_connection = WebsocketServer(client, cookies=cookies)
            await self.app.ws_server.connect_wsgi(ws_connection=ws_connection)

        except TypeError:
            pass
        except Exception as e:
            PrintLine(f'WebSocket Error: {e}', level='ERROR')
        finally:
            client.close()

    def _accept_clients(self, client_server: socket.socket):
        """Drain the accept queue — required with EPOLLET on Linux."""
        while True:
            try:
                client, addr = client_server.accept()

                if os.environ.get('PYWEBER_DESKTOP_LOCAL') == '1' and not _is_loopback_peer(addr[0] if addr else ''):
                    client.close()
                    continue

                if self.ssl_context:
                    try:
                        client = self.ssl_context.wrap_socket(
                            client, server_side=True
                        )
                    except Exception as error:
                        PrintLine(f"SSL configuration failed {error}", level='ERROR')
                        client.close()
                        continue

                threading.Thread(
                    target=self._dispatch_client,
                    args=(client,),
                    daemon=True
                ).start()
            except BlockingIOError:
                break
            except OSError as error:
                if error.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                    break
                PrintLine(text=f'Accept error: {error}', level='ERROR')
                break

    def start_server(self):
        assert_runtime_binding(self.host)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as client_server:
            client_server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            client_server.settimeout(self.timeout)

            try:
                client_server.bind((self.host, self.port))
                self.port = client_server.getsockname()[1]
                self._ready.set()
                client_server.listen(socket.SOMAXCONN)
                client_server.setblocking(False)
                protocol = 'https' if self.ssl_context else 'http'

                public_url = f"Server online in {Colors.GREEN}{protocol}://{self.host if self.host != '0.0.0.0' else '127.0.0.1'}:{self.port}{self.route}{Colors.RESET}"
                local_url = f"{protocol}://{self.get_local_ip()}:{self.port}{self.route}"

                if self.host not in ['localhost', '127.0.0.1']:
                    PrintLine(f"{public_url} or {Colors.GREEN}{local_url}{Colors.RESET}")
                else:
                    PrintLine(public_url)

                if self.mobile:
                    self.generate_qrcode(local_url)

                selector = IOSelector()
                selector.register(client_server)

                try:
                    while not self._stop.is_set():
                        try:
                            ready = selector.select(timeout=1)

                            for sock in ready:
                                if sock is client_server:
                                    self._accept_clients(client_server)

                        except KeyboardInterrupt:
                            self.clear_cache(path='.')
                            PrintLine(text='Server offline')
                            break
                        except OSError:
                            continue

                finally:
                    selector.close()
                    self._pool.shutdown(wait=False)

            except OSError as e:
                PrintLine(text=f'Error to running server: {e}', level='ERROR')
                raise e
            finally:
                client_server.close()

    def run(
        self,
        host: str = 'localhost',
        port: int = 8800,
        route: str = '/',
        cert_file: str = None,
        key_file: str = None,
        timeout: float = 30,
        mobile: bool = False
    ):
        self.host = host
        self.port = port
        self.route = route
        self.timeout = timeout
        self.mobile = mobile

        if key_file and cert_file:
            self.setup_ssl(cert_file, key_file)

        try:
            self.start_server()
        except KeyboardInterrupt:
            self.clear_cache()
            PrintLine('Server offline')

    def clear_cache(self, path: str = '.'):
        for root, folders, files in os.walk(path):
            if any(p in root for p in ['__pycache__', 'tests/config', '.pyweber/cert']):
                shutil.rmtree(root, ignore_errors=True)

    def get_local_ip(self) -> str:
        """Return a LAN-facing IPv4 address without requiring internet access."""
        return self._resolve_local_ip()

    @staticmethod
    def _resolve_local_ip() -> str:
        # Preferred: UDP trick to 8.8.8.8 (fast when online; must not block offline)
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.settimeout(0.5)
                s.connect(('8.8.8.8', 80))
                return s.getsockname()[0]
        except OSError:
            pass

        # Offline / firewalled: derive from hostname
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                ip = info[4][0]
                if not ip.startswith('127.'):
                    return ip
        except OSError:
            pass

        return '127.0.0.1'

    def generate_qrcode(self, text: str):
        import qrcode
        qr = qrcode.QRCode(
            version=1,
            error_correction=qrcode.constants.ERROR_CORRECT_L,
            box_size=10,
            border=4
        )
        qr.add_data(data=text)
        qr.make(fit=True)
        PrintLine(text='Or connect using qrcode bellow:', level='INFO')
        qr.print_ascii()
