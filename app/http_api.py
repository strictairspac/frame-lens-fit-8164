from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import logging
import socket

from app.access import authenticate
from app.errors import BusinessError, Unauthenticated
from app.jsoncodec import dump
from app.protocol import dispatch_get, dispatch_post, read_body, target

LOG = logging.getLogger("catalog.http")


class Handler(BaseHTTPRequestHandler):
    server_version = "CatalogHTTP"
    sys_version = ""

    def __init__(self, *args, service, tokens, **kwargs):
        self.service, self.tokens = service, tokens
        super().__init__(*args, **kwargs)

    def setup(self):
        self.request.settimeout(5)
        super().setup()

    def log_message(self, format, *args):
        LOG.debug("%s %s", self.command, args[1] if len(args) > 1 else "")

    def do_GET(self):
        self.handle_request()

    def do_POST(self):
        self.handle_request()

    def handle_request(self):
        status = 200
        try:
            path, query = target(self.path)
            if self.command == "GET" and path == "/healthz":
                result = self.service.status()
            else:
                actor = authenticate(self.headers.get("Authorization"), self.tokens)
                if self.command == "GET":
                    result = dispatch_get(self.service, actor, path, query)
                else:
                    result = dispatch_post(self.service, actor, path, read_body(self),
                                           self.headers.get("Idempotency-Key"))
        except BusinessError as error:
            status = error.status
            result = error.body()
        except socket.timeout:
            status = 408
            result = {"error": "timeout", "message": "Request timed out"}
        except Exception:
            LOG.exception("Unhandled request error")
            status = 500
            result = {"error": "internal_error", "message": "Request failed"}
        try:
            body = dump(result).encode("utf-8") + b"\n"
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if status == Unauthenticated.status:
                self.send_header("WWW-Authenticate", "Bearer")
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, socket.timeout):
            LOG.info("Client disconnected during response")


class LimitedServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 32

    def __init__(self, address, handler):
        from threading import BoundedSemaphore
        self.slots = BoundedSemaphore(24)
        super().__init__(address, handler)

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()


def create_server(address, service, tokens):
    return LimitedServer(address, partial(Handler, service=service, tokens=tokens))
