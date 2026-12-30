"""Collection protocol only. No provider transport or live CLI is distributed."""

import json
import os
import socket
import struct
import sys
import threading
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from queue import Queue
from time import monotonic, sleep, time

from .gateway_probe import isolated
from .openrouter import KEY, PILOT_USD, Meter, preflight, require
from .pilot import CAP, Stop
from .plan import template


def ntp_sample():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(4)
        sock.connect(("time.windows.com", 123))
        start = time()
        origin = struct.pack("!Q", int((start + 2208988800) * 2**32))
        sock.send(b"\x23" + bytes(39) + origin)
        data = sock.recv(512)
        end = time()
    require(len(data) >= 48 and data[0] & 7 == 4 and data[0] >> 6 != 3 and 0 < data[1] < 16)
    require(data[24:32] == origin and 0 <= end - start < 1)
    received, sent = struct.unpack("!QQ", data[32:48])
    offset = (received + sent) / 2**33 - 2208988800 - (start + end) / 2
    return offset, end - start


class Session:
    def __init__(self, journal, private, stage, post):
        self.post = post
        self.meter = Meter(journal, stage=stage)
        self.private = private
        self.spend = Decimal(0)

    def check_clock(self, block):
        for attempt in range(3):
            try:
                offset, rtt = ntp_sample()
                break
            except OSError:
                if attempt == 2:
                    raise
                sleep(1)
        self.meter.record(event="clock", block=block, offset_s=offset, rtt_s=rtt)
        require(abs(offset) < 1)

    def dispatch(self, wire):
        # Only called by Meter after a durable reservation. No raw gateway dump on failure.
        require(self.meter.failed and self.meter.pending and self.meter.starts)
        for field in ("USERPROFILE", "HOME", "USERNAME", KEY):
            value = os.getenv(field)
            if value and len(value) >= 4:
                require(value.lower().encode() not in wire.lower())
        remaining = 59 - (monotonic() - self.meter.last)
        require(remaining > 0)
        result = Queue()

        def once():
            try:
                result.put(self.post(wire, remaining))
            except Exception:
                result.put(None)

        threading.Thread(target=once, daemon=True).start()
        reply = result.get(timeout=remaining)
        if reply is None:
            raise Stop("unconfirmed provider outcome; reconcile before doing anything else")
        self.spend += Decimal(str(reply["usage"]["cost"]))
        return reply

    def capture(self, result):
        self.meter.record(
            event="response",
            response_ms=result["response_ms"],
            received_utc=result["received_utc"],
            recognition=result["recognition"],
            execution=result["execution"],
            tool_calls=len(result["tools"]),
            tool_names=result["tools"],
            grocy_gets=result["gets"],
        )
        self.private.write(
            json.dumps(
                dict(
                    index=result["index"],
                    answer=result["answer"],
                    ready_utc=datetime.now(UTC).isoformat(),
                )
            )
            + "\n"
        )
        self.private.flush()
        os.fsync(self.private.fileno())
        require(result["recognition"] is not None and result["execution"] is not None)


def run(transport, *, authorize_main=False, max_micro_usd=None):
    """Historical contract. A new approved study needs its own private transport and baseline."""
    require(not os.environ.get("CI") and not os.environ.get("GITHUB_ACTIONS"))
    require(authorize_main is True and max_micro_usd == CAP)
    require(sys.version_info >= (3, 14) and bool(os.getenv(KEY)))
    stage = "main"
    root = Path(os.environ["D05_PRIVATE_DIR"]).resolve(strict=True)
    require(root.is_dir() and not root.is_relative_to(Path(__file__).resolve().parents[2]))
    if os.name == "posix":
        require(root.stat().st_uid == os.getuid() and root.stat().st_mode & 0o077 == 0)
    # On Windows the required Python version honors 0o700 on mkdir. Also verify
    # the operator's parent ACL; don't treat POSIX mode bits as a Windows ACL.
    else:
        require(os.name == "nt" and transport.private_acl_verified(root) is True)
    preflight(transport.metadata, stage)
    folder = root / "d05-openrouter-main"
    folder.mkdir(mode=0o700, exist_ok=False)
    (folder / "assigned.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in template(stage)), encoding="utf8"
    )
    with (
        (folder / "events.jsonl").open("x", encoding="utf8") as journal,
        (folder / "grading-private.jsonl").open("x", encoding="utf8") as private,
    ):
        session = Session(journal, private, stage, transport.post)
        try:
            isolated(session, stage)
            for delay in (0, 10, 20, 30, 60, 60):
                sleep(delay)
                usage = transport.metadata("key")["usage"]
                if usage == PILOT_USD + session.spend:
                    break
            require(usage == PILOT_USD + session.spend)
            session.meter.record(event="reconciled", cost_usd=str(session.spend))
        except Exception:
            session.meter.record(event="halted")
            raise


if __name__ == "__main__":
    sys.exit("No live CLI. Use the offline gateway rehearsal or analyze the public ledger.")
