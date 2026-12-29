"""One direct HTTP connection per operation. No redirects, retries, cookies or proxy discovery."""

import http.client
import json
import re
import socket
from collections.abc import Callable
from contextlib import suppress
from decimal import Decimal
from time import perf_counter
from typing import Protocol
from urllib.parse import urlsplit

from .core import log

MAX_BYTES = 4 * 1024 * 1024


class Transport(Protocol):
    def request(self, method: str, path: str, body: dict[str, int] | None = None) -> object: ...
    def close(self) -> None: ...
    def abort(self) -> None: ...


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    data = dict(pairs)
    if len(pairs) != len(data):
        raise ValueError("duplicate JSON key")
    return data


class HTTP:
    def __init__(
        self, base: str, key: str, timeout: float, metrics: bool, cancelled: Callable[[], bool]
    ):
        url = urlsplit(base)
        if (
            url.scheme not in ("http", "https")
            or not url.hostname
            or url.username is not None
            or url.query
            or url.fragment
            or not base.isascii()
            or not base.isprintable()
            or " " in base
            or "\\" in base
            or not key
            or not key.isascii()
            or not key.isprintable()
        ):
            raise ValueError("invalid connection settings")
        connection = (
            http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
        )
        self.conn = connection(url.hostname, url.port, timeout=timeout)
        self.conn.set_debuglevel(0)
        self.prefix = url.path.rstrip("/") + "/api/"
        self.headers = {
            "GROCY-API-KEY": key,
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        self.metrics = metrics
        self.cancelled = cancelled
        self.active: socket.socket | None = None

    def request(self, method: str, path: str, body: dict[str, int] | None = None) -> object:
        if (
            method != "GET"
            or body is not None
            or not re.fullmatch(
                r"objects/(?:products|quantity_units|shopping_lists?)|stock/products/[1-9][0-9]{0,18}",
                path,
            )
        ):
            raise ValueError("unsupported read")
        start = perf_counter()
        if self.cancelled():
            raise TimeoutError
        if self.conn.sock is None:
            self.conn.connect()
        self.active = self.conn.sock
        if self.cancelled():
            raise TimeoutError
        self.conn.request("GET", self.prefix + path, headers=self.headers)
        with self.conn.getresponse() as response:
            if response.status != 200:
                raise ValueError("unexpected HTTP status")
            raw = bytearray()
            while len(raw) <= MAX_BYTES:
                if self.cancelled():
                    raise TimeoutError
                chunk = response.read1(min(65536, MAX_BYTES + 1 - len(raw)))
                if not chunk:
                    break
                raw.extend(chunk)
            if len(raw) > MAX_BYTES or response.length not in (0, None):
                raise ValueError("oversized or truncated response")
        if self.metrics:
            log.info("FastPath %s http_ms=%.3f", method, (perf_counter() - start) * 1000)
        return json.loads(raw.decode("utf-8"), parse_float=Decimal, object_pairs_hook=_unique)

    def abort(self) -> None:
        # Wake a blocked read, even during response headers. The worker owns close().
        active = self.active
        if active is not None:
            with suppress(OSError):
                active.shutdown(socket.SHUT_RDWR)

    def close(self) -> None:
        self.conn.close()
