"""One systemd connection, one admitted request, no reusable gateway credential."""

import http.client
import json
import os
import re
import select
import socket
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "plugin/hermes-fastpath")]


from mutation.add_only import LINES, READS, counted, execute  # noqa: E402
from mutation.gate import require, unique, validate_scope  # noqa: E402
from mutation.inventory import execute_stock, parse  # noqa: E402


def listener(port):
    # Require a root-owned listener before and after connecting.
    sockets = Path("/proc/net/tcp").read_text().splitlines()[1:]
    listeners = [
        x.split()
        for x in sockets
        if x.split()[3] == "0A" and int(x.split()[1].split(":")[1], 16) == port
    ]
    require(len(listeners) == 1)
    row = listeners[0]
    # /proc/net/tcp renders the IPv4 address as a native-endian word.
    loopback = int.from_bytes(socket.inet_aton("127.0.0.1"), sys.byteorder)
    require(row[7] == "0" and int(row[1].split(":")[0], 16) == loopback and int(row[9]) > 0)
    return row[9]


def read(port, key, path):
    # No client headers, redirects, cookies, proxies, bodies, or retry logic.
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        before = listener(port)
        conn.connect()
        require(listener(port) == before)
        conn.request(
            "GET", "/api/" + path, headers={"GROCY-API-KEY": key, "Accept": "application/json"}
        )
        with conn.getresponse() as response:
            require(
                response.status == 200 and response.headers.get_content_type() == "application/json"
            )
            maximum = 4 * 1024 * 1024
            require(response.length is None or response.length <= maximum)
            data = response.read(maximum + 1)
            require(len(data) <= maximum and response.length in (None, 0))
            return json.loads(data.decode("utf-8"), object_pairs_hook=unique)
    finally:
        conn.close()


class LocalGrocy:
    def __init__(self, cfg):
        self.port = cfg["port"]
        self.list_id = cfg["list"]
        self.key = cfg["key"]
        require(1024 < self.port < 65536)
        require(re.fullmatch("[a-f0-9]{48}", self.key))

    def request(self, method, path, body=None):
        if method == "GET":
            require(path in READS and body is None)
            return read(self.port, self.key, path)
        require(method == "POST" and path == LINES and type(body) is dict)
        require(set(body) == {"product_id", "qu_id", "amount", "done", "shopping_list_id"})
        require(all(type(v) is int for v in body.values()))
        require(body["product_id"] > 0 and body["qu_id"] > 0 and 1 <= body["amount"] <= 10)
        payload = dict(
            shopping_list_id=self.list_id,
            product_id=body["product_id"],
            qu_id=body["qu_id"],
            amount=body["amount"],
            done=0,
        )
        require(body == payload)
        return self._post(LINES, payload)

    def _post(self, path, payload):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        try:
            inode = listener(self.port)
            conn.connect()
            require(listener(self.port) == inode)
            conn.request(
                "POST",
                "/api/" + path,
                json.dumps(payload),
                {
                    "GROCY-API-KEY": self.key,
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
            )
            with conn.getresponse() as response:
                require(
                    response.status in (200, 201)
                    and response.headers.get_content_type() == "application/json"
                )
                raw = response.read(4097)
                require(len(raw) <= 4096 and response.length in (None, 0))
                return json.loads(raw, object_pairs_hook=unique)
        finally:
            conn.close()


class SelectedStock(LocalGrocy):
    def __init__(self, policy, cfg):
        super().__init__(dict(port=policy["port"], list=policy["list"], key=cfg["key"]))
        self.product = cfg["product"]
        self.location = cfg["location"]
        require(all(type(i) is int and i > 0 for i in (self.product, self.location)))
        self.path = f"stock/products/{self.product}"

    def request(self, method, path, body=None):
        require(
            method == "GET"
            and body is None
            and path in (LINES, "objects/products", self.path, self.path + "/entries")
        )
        return read(self.port, self.key, path)

    def change(self, action, quantity):
        require(type(quantity) is int and 1 <= quantity <= 10)
        body = dict(amount=quantity, location_id=self.location)
        if action == "purchase":
            # Selected product is a countable non-food supply, not a perishable product.
            return self._post(
                self.path + "/add", dict(body, best_before_date="2999-12-31", stock_label_type=0)
            )
        require(action == "consume")
        return self._post(
            self.path + "/consume",
            dict(body, exact_amount=True, allow_subproduct_substitution=False),
        )


def remove_one(command, expected, expires):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
        peer.settimeout(4)
        try:
            peer.connect("/run/fastpath-remove.sock")
        except OSError:
            return "unavailable"
        data = dict(command=command, expected=expected, expires=expires)
        peer.sendall(json.dumps(data).encode())
        peer.shutdown(socket.SHUT_WR)
        with peer.makefile("rb") as stream:
            return stream.read(32).decode("ascii")


def authorize(cfg, command):
    actions = cfg.get("actions")
    require(type(actions) is list and set(actions) <= {"add", "remove", "purchase", "consume"})
    validate_scope(cfg, {"gateway_uid", "port", "key", "source", "actions"})
    require(re.fullmatch("[a-f0-9]{64}", cfg["source"]))
    action = parse(command)[1] if command.startswith("buche ") else counted(command).action
    require(action in actions)
    return action


def serve(conn, cfg, directory):
    pid, uid, _ = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    require(
        uid == cfg["gateway_uid"] and pid > 1 and uid != os.getuid() and min(uid, os.getuid()) > 0
    )
    main = subprocess.check_output(
        ["/usr/bin/systemctl", "show", "-p", "MainPID", "--value", "hermes-gateway.service"],
        timeout=2,
    )
    require(pid == int(main))
    conn.settimeout(2)
    raw = conn.makefile("rb").read(4097)
    require(0 < len(raw) <= 4096)
    request = json.loads(raw, object_pairs_hook=unique)
    poll = select.poll()
    poll.register(conn, select.POLLHUP | select.POLLERR)
    if authorize(cfg, request["command"]) in ("purchase", "consume"):
        path = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "inventory"
        stock = json.loads(path.read_bytes(), object_pairs_hook=unique)
        require(set(stock) == {"key", "uid", "product", "name", "location", "unit"})
        require(all(type(stock[k]) is int and stock[k] > 0 for k in ("uid", "unit")))
        require(stock["key"] != cfg.get("key"))
        result = execute_stock(
            SelectedStock(cfg, stock), directory, cfg, stock, request, lambda: not poll.poll(0)
        )
    else:
        result = execute(
            LocalGrocy(cfg), directory, cfg, request, lambda: not poll.poll(0), remove=remove_one
        )
    print("FastPath writer:", result, file=sys.stderr, flush=True)
    conn.sendall(result.encode("ascii"))


if __name__ == "__main__":
    try:
        cred = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "policy"
        with socket.socket(fileno=0) as peer:
            serve(
                peer,
                json.loads(cred.read_bytes(), object_pairs_hook=unique),
                Path("/var/lib/fastpath-writer/ledger"),
            )
    except Exception:
        sys.exit(1)
