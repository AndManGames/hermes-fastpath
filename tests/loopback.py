"""Small synthetic Grocy for HTTP tests and repeatable loopback benchmarks."""

import json
from contextlib import contextmanager, suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from time import sleep


@contextmanager
def server():
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        entries = []
        calls = []
        failure = None
        trickle = False
        delays = {}
        rows = {
            "objects/shopping_lists": [{"id": 2}],
            "objects/products": [{"id": 8, "name": "Tea", "qu_id_stock": 1}],
            "objects/quantity_units": [{"id": 1, "name": "box", "name_plural": "boxes"}],
            "objects/shopping_list": entries,
        }

        def log_message(self, *args):
            pass

        def handle(self):
            # Aborting a peer GET intentionally tears down the loopback connection.
            with suppress(ConnectionError):
                super().handle()

        def handle_request(self):
            path = self.path.removeprefix("/api/")
            self.calls.append((self.command, self.path))
            if path in self.delays:
                sleep(self.delays[path])
            status = 200
            body = b""
            if self.headers.get("GROCY-API-KEY") != "fixture":
                status = 403
            elif self.failure:
                status, body = self.failure
            elif self.command == "GET" and path in self.rows:
                body = json.dumps(self.rows[path]).encode()
            else:
                status = 400
            self.send_response(status)
            if status == 302:
                self.send_header("Location", "/forbidden")
            self.send_header("Content-Type", "application/json")
            if status != 204:
                self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.trickle:
                for byte in body + b" " * 60:
                    try:
                        self.wfile.write(bytes([byte]))
                    except OSError:
                        return
                    sleep(0.03)
            else:
                self.wfile.write(body)

        def parse_request(self):
            if not super().parse_request():
                return False
            if self.command != "GET":
                self.calls.append((self.command, self.path))
                self.send_error(405)
                return False
            return True

        do_GET = handle_request

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as httpd:
        thread = Thread(target=httpd.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{httpd.server_port}", Handler
        finally:
            httpd.shutdown()
            thread.join(1)
            assert all(method == "GET" for method, _ in Handler.calls)
