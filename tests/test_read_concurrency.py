"""Black-box scheduling checks independent of HTTP timings and the Grocy test store."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event, Lock

import pytest
from fastpath.config import Settings
from fastpath.core import Intent, Request
from fastpath.grocy import Grocy

LIST = Intent("grocy.list", "en")
CATALOG = "objects/shopping_lists"
ROWS = "objects/shopping_list"
PRODUCTS = "objects/products"
UNITS = "objects/quantity_units"


class Probe:
    def __init__(self, *, list_read=True):
        self.list_read = list_read
        self.data = {
            CATALOG: [{"id": 3}],
            ROWS: [{"id": 1, "shopping_list_id": 3, "product_id": 8, "amount": 1, "done": 0}],
            PRODUCTS: [{"id": 8, "name": "Tea", "qu_id_stock": 1}],
            UNITS: [{"id": 1, "name": "box"}],
        }
        self.connections = []
        self.calls = []
        self.finished = set()
        self.lock = Lock()
        self.wait = lambda path, stop: None

    def connect(self, cancelled):
        probe = self

        class Connection:
            def __init__(self):
                self.busy = Lock()
                self.abort_signal = Event()
                self.closed = Event()
                probe.connections.append(self)

            def request(self, method, path, body=None):
                assert self.busy.acquire(False), "concurrent use of one connection"
                try:
                    assert not self.closed.is_set() and not cancelled()
                    assert method == "GET" and body is None
                    with probe.lock:
                        if probe.list_read and path in (PRODUCTS, UNITS):
                            assert {CATALOG, ROWS} <= probe.finished
                        probe.calls.append(path)
                    probe.wait(path, self.abort_signal)
                    with probe.lock:
                        probe.finished.add(path)
                    return probe.data[path]
                finally:
                    self.busy.release()

            def abort(self):
                self.abort_signal.set()

            def close(self):
                assert not self.busy.locked()
                self.closed.set()

        return Connection()


def test_two_waves_reuse_two_connections(tmp_path):
    p = Probe()
    both = Barrier(2, timeout=1)
    p.wait = lambda path, stop: both.wait()
    result = Grocy(Settings(list_id=3), tmp_path, p.connect).execute(LIST, Request())
    assert result == "On your shopping list: 1 box “Tea”."
    assert set(p.calls[:2]) == {CATALOG, ROWS} and set(p.calls[2:]) == {PRODUCTS, UNITS}
    assert len(p.connections) == 2 and all(c.closed.is_set() for c in p.connections)


@pytest.mark.parametrize("bad", [CATALOG, ROWS, PRODUCTS, UNITS])
def test_failure_never_renders_partial_data(tmp_path, bad):
    p = Probe()
    p.data[bad] = None
    assert Grocy(Settings(list_id=3), tmp_path, p.connect).execute(LIST, Request()) is None
    if bad in (CATALOG, ROWS):
        assert not {PRODUCTS, UNITS}.intersection(p.calls)
    assert all(c.closed.is_set() for c in p.connections)


@pytest.mark.parametrize("wave", [1, 2])
def test_abort_both_readers_without_partial_result(tmp_path, wave):
    p = Probe()
    active = Event()
    both = Barrier(2, action=active.set, timeout=1)

    def pause(path, stop):
        if wave == 2 and path in (CATALOG, ROWS):
            return
        both.wait()
        assert stop.wait(1)
        raise TimeoutError

    p.wait = pause
    assert (
        Grocy(Settings(list_id=3), tmp_path, p.connect).execute(
            LIST, Request(cancelled=active.is_set)
        )
        is None
    )
    assert active.is_set() and len(p.connections) == 2
    assert all(c.abort_signal.wait(1) and c.closed.wait(1) for c in p.connections)
    assert set(p.calls) == ({CATALOG, ROWS} if wave == 1 else {CATALOG, ROWS, PRODUCTS, UNITS})


@pytest.mark.parametrize("bad", [CATALOG, ROWS, PRODUCTS, UNITS])
def test_failed_get_aborts_inflight_peer(tmp_path, bad):
    p = Probe()
    both = Barrier(2, timeout=1)
    observed = Event()

    def fail_one(path, stop):
        if (path in (CATALOG, ROWS)) != (bad in (CATALOG, ROWS)):
            return
        both.wait()
        if path == bad:
            raise TimeoutError
        if stop.wait(1):
            observed.set()

    p.wait = fail_one
    assert Grocy(Settings(list_id=3), tmp_path, p.connect).execute(LIST, Request()) is None
    assert observed.is_set() and all(c.closed.is_set() for c in p.connections)
    assert len(p.calls) == (2 if bad in (CATALOG, ROWS) else 4)


def test_four_socket_ceiling_and_recovery(tmp_path):
    p = Probe()
    full = Event()
    release = Event()

    def pause(path, stop):
        if len(p.calls) == 4:
            full.set()
        assert release.wait(2)

    p.wait = pause
    action = Grocy(Settings(list_id=3, writes=True, senders=("device",)), tmp_path, p.connect)
    with ThreadPoolExecutor(12) as pool:
        calls = [pool.submit(action.execute, LIST, Request()) for _ in range(12)]
        try:
            assert full.wait(1)
            assert len(p.connections) == 4
            assert action.execute(LIST, Request()) is None
            for name in ("grocy.add", "grocy.remove"):
                assert action.execute(Intent(name, "en", ("tea",)), Request(name)).startswith(
                    "Read-only"
                )
            assert len(p.connections) == 4 and not list(tmp_path.iterdir())
        finally:
            release.set()
        assert any(c.result() for c in calls)
    assert "Tea" in action.execute(LIST, Request())
    assert all(c.closed.is_set() for c in p.connections)


def test_busy_spare_slot_degrades_to_sequential(tmp_path):
    p = Probe()
    action = Grocy(Settings(list_id=3), tmp_path, p.connect)
    with action.capacity, action.capacity, action.capacity:
        assert "Tea" in action.execute(LIST, Request())
    assert p.calls == [CATALOG, ROWS, PRODUCTS, UNITS] and len(p.connections) == 1


def test_spare_creation_failure_returns_both_slots(tmp_path):
    p = Probe()

    def factory(cancelled):
        if len(p.connections) % 2:
            p.connections.append(None)
            raise OSError("synthetic")
        return p.connect(cancelled)

    action = Grocy(Settings(list_id=3), tmp_path, factory)
    for _ in range(6):
        assert action.execute(LIST, Request()) is None
    assert len(p.connections) == 12 and all(c.closed.is_set() for c in p.connections if c)


def test_read_optimization_does_not_fan_out_mutations_or_stock(tmp_path):
    # A refused write no longer primes the list-wave barrier before a stock read.
    p = Probe(list_read=False)
    action = Grocy(Settings(list_id=3, writes=True, senders=("device",)), tmp_path, p.connect)
    assert (
        action.execute(Intent("grocy.add", "en", ("tea",)), Request("first"))
        == "Read-only mode. No change made."
    )
    assert not p.calls and not p.connections
    assert action.execute(Intent("grocy.stock", "en", ("missing",)), Request()) is None
    assert p.calls == [PRODUCTS] and len(p.connections) == 1
