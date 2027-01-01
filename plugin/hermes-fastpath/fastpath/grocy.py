"""Bounded, read-only Grocy access. No journal or mutation executor."""

from collections.abc import Callable
from contextlib import ExitStack
from pathlib import Path
from threading import BoundedSemaphore, Event, Thread
from time import monotonic, perf_counter

from .config import Settings
from .core import Intent, Request, log
from .records import contains_reply, index, items, resolve, shopping_reply, stock_reply
from .shopping import MUTATIONS
from .transport import Transport

LIST_READS = frozenset({"grocy.list", "grocy.contains"})


def _get_pair(
    primary: Transport, first: str, second: str, spare: Transport | None
) -> tuple[object, object]:
    """One read-only wave. Only the bounded action worker joins, never the hook thread."""
    if spare is None:
        return primary.request("GET", first), primary.request("GET", second)
    results: list[object] = []

    def fetch(other: Transport) -> None:
        try:
            results.append(other.request("GET", second))
        except Exception:
            primary.abort()

    worker = Thread(target=fetch, args=(spare,), daemon=True)
    worker.start()
    try:
        result = primary.request("GET", first)
    except Exception:
        spare.abort()
        raise
    finally:
        worker.join()
    if not results:
        raise ValueError("incomplete read wave")
    return result, results[0]


class Grocy:
    def __init__(
        self,
        settings: Settings,
        directory: Path,
        connect: Callable[[Callable[[], bool]], Transport],
    ):
        self.settings = settings
        self.connect = connect
        self.capacity = BoundedSemaphore(4)

    def execute(self, intent: Intent, request: Request) -> str | None:
        if intent.name in MUTATIONS:
            return (
                "Nur Lesezugriff. Keine Änderung."
                if intent.language == "de"
                else "Read-only mode. No change made."
            )
        if request.cancelled() or (intent.name not in LIST_READS and intent.name != "grocy.stock"):
            return None
        uncertain = None
        if intent.name == "grocy.contains":
            uncertain = (
                "Das kann ich nicht eindeutig feststellen."
                if intent.language == "de"
                else "I can't tell for sure."
            )
            if not self.settings.list_id:
                return uncertain
        if not self.capacity.acquire(blocking=False):
            return uncertain
        deadline = monotonic() + min(self.settings.timeout * 5, 10.0)
        stop, done = Event(), Event()
        answer: str | None = None
        client: Transport | None = None
        spare: Transport | None = None

        def cancelled() -> bool:
            return stop.is_set() or monotonic() >= deadline

        def run() -> None:
            nonlocal answer, client, spare
            try:
                with ExitStack() as cleanup:
                    client = self.connect(cancelled)
                    cleanup.callback(client.close)
                    if (
                        intent.name in LIST_READS
                        and self.settings.list_id
                        and self.capacity.acquire(blocking=False)
                    ):
                        cleanup.callback(self.capacity.release)
                        spare = self.connect(cancelled)
                        cleanup.callback(spare.close)
                    answer = self._read(client, intent, spare, cancelled)
            except Exception:
                if self.settings.verbose:
                    log.warning("FastPath Grocy request failed")
            finally:
                self.capacity.release()
                done.set()

        try:
            Thread(target=run, daemon=True).start()
        except Exception:
            self.capacity.release()
            raise
        try:
            while not done.wait(0.025):
                if cancelled() or request.cancelled():
                    return None
            return None if cancelled() or request.cancelled() else (answer or uncertain)
        finally:
            stop.set()
            if not done.is_set():
                for connection in (client, spare):
                    if connection is not None:
                        connection.abort()

    def _read(
        self,
        client: Transport,
        intent: Intent,
        spare: Transport | None,
        cancelled: Callable[[], bool],
    ) -> str | None:
        de = intent.language == "de"
        if intent.name in LIST_READS:
            list_id = self.settings.list_id
            if list_id is None or cancelled():
                return None
            lists, rows = _get_pair(
                client, "objects/shopping_lists", "objects/shopping_list", spare
            )
            if cancelled() or list_id not in index(lists):
                return None
            entries = [e for e in items(rows, list_id) if not e.done]
            if cancelled():
                return None
            if intent.name == "grocy.contains":
                products = index(client.request("GET", "objects/products"))
                return contains_reply(
                    entries,
                    products,
                    intent.slots[0],
                    self.settings.aliases,
                    de,
                    plural=intent.plural,
                )
            need_products = any(e.product for e in entries)
            need_units = any(e.quantity and (e.product or e.unit) for e in entries)
            if need_products and need_units:
                products_raw, units_raw = _get_pair(
                    client, "objects/products", "objects/quantity_units", spare
                )
                products, units = index(products_raw), index(units_raw)
            else:
                products = index(client.request("GET", "objects/products")) if need_products else {}
                units = index(client.request("GET", "objects/quantity_units")) if need_units else {}
            start = perf_counter()
            reply = shopping_reply(entries, products, units, de)
        elif intent.name == "grocy.stock":
            products = index(client.request("GET", "objects/products"))
            key = resolve(products, intent.slots[0], self.settings.aliases)
            if key is None:
                return None
            details = client.request("GET", f"stock/products/{key}")
            start = perf_counter()
            reply = stock_reply(details, products[key], de)
        else:
            return None
        if self.settings.metrics:
            log.info("FastPath format_ms=%.3f", (perf_counter() - start) * 1000)
        return reply
