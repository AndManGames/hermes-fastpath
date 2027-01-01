"""Disposable Windows Grocy 4.7.1. No externally supplied URL, credentials or profile."""

import hashlib
import http.client
import json
import os
import secrets
import socket
import sqlite3
import subprocess
import tempfile
import threading
import time
import zipfile
from contextlib import closing, contextmanager
from pathlib import Path

ROOT = Path(os.environ.get("FASTPATH_LAB", ".scratch/grocy"))
GROCY = "c4a10e96ed76664baf465e9b27dc7a31aa08c0e3ad876afdfae4f1ff9ab2fc19"
PHP = "4cebe0d74f4945e2713062466d5d7cd32c50868ea38bc5606fe95360d582d8ae"


def unpack(name, expected, dest):
    p = ROOT / name
    if hashlib.sha256(p.read_bytes()).hexdigest() != expected:
        raise ValueError("Unverified lab archive")
    with zipfile.ZipFile(p) as z:
        z.extractall(dest)


class Api:
    def __init__(self, process, port, session):
        self.process, self.port, self.session = process, port, session
        self.key = secrets.token_hex(24)
        self.roles = {}
        self.lock = threading.RLock()
        self.calls = []

    @contextmanager
    def as_role(self, role):
        with self.lock:
            admin = self.key
            self.key = self.roles[role]
            try:
                yield self
            finally:
                self.key = admin

    def http(self, method, path, body=None):
        # Every synthetic client, including the competing editor, shares this lease.
        with self.lock:
            return self._http(method, path, body)

    def _http(self, method, path, body=None):
        if self.process.poll() is not None:
            raise RuntimeError("Lab stopped")
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        try:
            connection.request(
                method,
                path,
                json.dumps(body) if body is not None else None,
                {
                    "GROCY-API-KEY": self.key,
                    "X-Lab": self.session,
                    "Content-Type": "application/json",
                },
            )
            r = connection.getresponse()
            return r.status, r.read(1000001)
        finally:
            connection.close()

    def request(self, method, path, body=None):
        self.calls.append((method, path))
        status, data = self.http(method, "/api/" + path, body)
        if status not in (200, 201, 204) or len(data) > 1000000:
            raise RuntimeError(f"Grocy HTTP {status} {method} {path}")
        return json.loads(data) if data else None

    def add(self, table, **values):
        return int(self.request("POST", "objects/" + table, values)["created_object_id"])


@contextmanager
def instance():
    with tempfile.TemporaryDirectory(dir=ROOT) as folder:
        tmp = Path(folder)
        ref, engine = tmp / "app", tmp / "php"
        unpack("grocy.zip", GROCY, ref)
        unpack("php85.zip", PHP, engine)
        # SQLite 3.54.1 shipped with this PHP build rejects Grocy's nested product views.
        unpack(
            "sqlite.zip",
            "56b8751cdbf6dcd8ac9a35508039e456692a402bc5ddf576c2b0eddb0fed8536",
            tmp / "sqlite",
        )
        (tmp / "sqlite/sqlite3.dll").replace(engine / "libsqlite3.dll")
        data = ref / "data"
        (data / "config.php").write_text("<?php\n")
        token = secrets.token_hex(32)
        router = tmp / "router.php"
        router.write_text("""<?php
if (!hash_equals(getenv('LAB_ID'), $_SERVER['HTTP_X_LAB'] ?? '') ||
    !preg_match('~^/(?:api/(?:stock/products/[0-9]+(?:/(?:add|consume|entries))?|system/info|user|objects/(?:products|quantity_units|shopping_lists?|locations|product_groups)(?:/[0-9]+)?))?$~D', $_SERVER['REQUEST_URI'])) {
    http_response_code(403); exit;
}
require __DIR__.'/app/public/index.php';
""")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        cmd = [
            str(engine / "php.exe"),
            "-n",
            "-d",
            f"extension_dir={engine / 'ext'}",
            "-d",
            "allow_url_fopen=0",
            "-d",
            "display_errors=0",
            "-d",
            "log_errors=1",
            "-d",
            "disable_functions=exec,shell_exec,system,passthru,popen,proc_open,fsockopen,stream_socket_client",
        ]
        for ext in ["fileinfo", "pdo_sqlite", "gd", "intl", "mbstring"]:
            cmd += ["-d", "extension=" + ext]
        cmd += ["-S", f"127.0.0.1:{port}", "-t", str(ref / "public"), str(router)]
        env = {
            "SystemRoot": os.environ["SystemRoot"],
            "TEMP": folder,
            "TMP": folder,
            "LAB_ID": token,
            "PATH": str(engine),
        }
        with (tmp / "php.log").open("wb") as log:
            p = subprocess.Popen(  # noqa: S603 - fixed CLI and hash-pinned lab runtime, no shell
                cmd, cwd=ref / "public", env=env, stdout=log, stderr=log, stdin=subprocess.DEVNULL
            )
            api = Api(p, port, token)
            try:
                for _ in range(40):
                    try:
                        status, _ = api.http("GET", "/")
                        break
                    except ConnectionRefusedError:
                        time.sleep(0.1)
                else:
                    raise RuntimeError("No lab listener")
                for _ in range(2):
                    status, _ = api.http("GET", "/")
                db = data / "grocy.db"
                if not db.is_file():
                    raise RuntimeError(f"No fresh synthetic database ({status})")
                # Bootstrap only an ephemeral local API identity. All business objects use Grocy REST.
                with closing(sqlite3.connect(db)) as c, c:
                    c.execute(
                        "INSERT INTO api_keys(api_key,user_id,expires,key_type) VALUES(?,1,'2999-12-31 23:59:59','default')",
                        (api.key,),
                    )
                    for role, grants in {
                        "reader": (),
                        "add": ("ADD",),
                    }.items():
                        uid = c.execute(
                            "INSERT INTO users(username,password) VALUES(?,?)",
                            ("lab-" + role, secrets.token_hex(32)),
                        ).lastrowid
                        api.roles[role] = secrets.token_hex(24)
                        c.execute(
                            "INSERT INTO api_keys(api_key,user_id,expires,key_type) VALUES(?,?,'2999-12-31 23:59:59','default')",
                            (api.roles[role], uid),
                        )
                        for grant in grants:
                            c.execute(
                                "INSERT INTO user_permissions(user_id,permission_id) SELECT ?,id FROM permission_hierarchy WHERE name=?",
                                (uid, "SHOPPINGLIST_ITEMS_" + grant),
                            )
                if api.request("GET", "system/info")["grocy_version"]["Version"] != "4.7.1":
                    raise RuntimeError("wrong Grocy version")
                yield api
            finally:
                p.terminate()
                p.wait(timeout=10)
