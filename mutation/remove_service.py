"""One fixed conditional operation. No Grocy API key and no general query interface."""

import json
import os
import select
import socket
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "plugin/hermes-fastpath")]
from mutation.gate import require, unique, validate_scope  # noqa: E402
from mutation.remove_one import conditional_remove  # noqa: E402


def serve(conn, cfg, path):
    _, uid, _ = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    require(uid == cfg["writer_uid"] and uid > 0 and uid != os.getuid() != 0)
    validate_scope(cfg, {"writer_uid"})
    conn.settimeout(2)
    with conn.makefile("rb") as stream:
        raw = stream.read(2049)
    require(len(raw) <= 2048)
    data = json.loads(raw, object_pairs_hook=unique)
    require(set(data) == {"command", "expected", "expires"})
    poll = select.poll()
    poll.register(conn, select.POLLHUP | select.POLLERR)
    status = conditional_remove(
        path,
        cfg,
        data["command"],
        data["expected"],
        data["expires"],
        connected=lambda: not poll.poll(0),
    )
    conn.sendall(status.encode("ascii"))


if __name__ == "__main__":
    try:
        cred = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "removal"
        with socket.socket(fileno=0) as peer:
            serve(
                peer,
                json.loads(cred.read_bytes(), object_pairs_hook=unique),
                Path("/var/lib/grocy/data/grocy.db"),
            )
    except Exception:
        sys.exit(1)
