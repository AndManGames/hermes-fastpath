"""Private profile language revisions. No credentials, policy, journal or SDK imports."""

import hashlib
import json
import os
import re
import sqlite3
import stat
import sys
import tempfile
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .grammar import MAX_BYTES, Snapshot, builtin_bytes, compile_packs, parse_pack
from .privacy import private
from .recognition import preflight


def encode(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def check_path(path: Path) -> Path:
    """Only trusted local directories; reject indirection before opening the leaf."""
    if ".." in path.parts or str(path).startswith(("\\\\", "//")):
        raise ValueError("choose a local path without traversal")
    path = path.absolute()
    if sys.platform == "win32":
        import ctypes

        if len(path.drive) != 2 or ctypes.windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3):
            raise ValueError("local drives only")
    for component in (*reversed(path.parents), path):
        if component.name and (
            ":" in component.name
            or component.name.endswith((" ", "."))
            or re.fullmatch(
                r"(?:aux|nul|prn|con|conin\$|conout\$|(?:com|lpt)[0-9¹²³]) *",
                component.name.split(".")[0],
                re.I,
            )
        ):
            raise ValueError("unsafe file name")
        try:
            info = component.lstat()
        except FileNotFoundError:
            continue
        if (
            stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & 1024
            or not (
                stat.S_ISDIR(info.st_mode)
                or (component == path and stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
            )
        ):
            raise ValueError("links and special files are not allowed")
    return path


def read_local(path: Path) -> bytes:
    path = check_path(path)
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode) or before.st_size > MAX_BYTES:
        raise ValueError("expected local regular file up to 128 KiB")
    flags = (
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_BINARY", 0)
    )
    with os.fdopen(os.open(path, flags), "rb") as stream:
        if not os.path.samestat(before, os.fstat(stream.fileno())):
            raise ValueError("file changed during import")
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("pack exceeds 128 KiB")
    return data


def _decode(raw: bytes) -> dict[str, Any]:
    # Digests detect corruption, not hostile authors. Recheck the envelope even
    # for correctly rehashed imports before reading masks or compiling rules.
    try:
        obj = json.loads(raw)
        if (
            not isinstance(obj, dict)
            or set(obj) != {"base", "epoch", "packs", "disabled", "off", "snapshot"}
            or not isinstance(obj["base"], str)
            or type(obj["epoch"]) is not int
            or not isinstance(obj["snapshot"], str)
            or not re.fullmatch("[0-9a-f]{64}", obj["snapshot"])
            or not isinstance(obj["packs"], dict)
            or not all(isinstance(p, dict) for p in obj["packs"].values())
            or any(
                not isinstance(obj[k], list) or not all(isinstance(s, str) for s in obj[k])
                for k in ("off", "disabled")
            )
            or encode(obj) != raw
        ):
            raise ValueError("invalid revision data")
        return obj
    except RecursionError as exc:
        raise ValueError("invalid revision depth") from exc


@dataclass
class State:
    base: str = "defaults"
    token: str = ""
    packs: dict[str, dict[str, Any]] = field(default_factory=dict)
    disabled: set[str] = field(default_factory=set)
    off: set[str] = field(default_factory=set)
    epoch: int = 0
    reviewed: str = ""

    def compile(self, *, activating: bool = False) -> Snapshot:
        data = []
        masked = self.disabled.copy()
        if len(self.packs) > 14:
            raise ValueError("at most 14 local packs")
        keys: set[str] = set()
        builtins = [parse_pack(raw) for raw in builtin_bytes()]
        keys.update(str(pack["id"]) for pack in builtins)
        for key, local in sorted(self.packs.items()):
            if (
                key in keys | {"sealed", "calculator", "leading"}
                or key != local.get("id")
                or not re.fullmatch("[a-z][a-z0-9_-]{0,79}", key)
            ):
                raise ValueError("invalid or reserved pack identifier")
            keys.add(key)
            raw = encode(local)
            parse_pack(raw, empty=not activating)
            if local["rules"]:
                data.append(raw)
        if not self.off <= keys:
            raise ValueError("unknown disabled pack")
        # Validate rule structures before trusting any user-supplied rule IDs.
        snap = compile_packs(*data, disabled=frozenset(masked))
        for definition in (*builtins, *self.packs.values()):
            items = definition["rules"]
            if definition["id"] in self.off and isinstance(items, list):
                masked.update(rule["id"] for rule in items)
        if masked != snap.disabled:
            snap = compile_packs(*data, disabled=frozenset(masked))
        preflight(snap)
        if activating and self.reviewed and snap.revision != self.reviewed:
            raise ValueError(
                "resources changed; stage a draft refresh and review before activation"
            )
        return snap


class Store:
    """One short transaction per edit. Compare both draft identity and selection epoch."""

    def __init__(self, directory: Path):
        self.root = check_path(directory / "commands-v1")
        self.identity = os.path.normcase(str(self.root))

    def _digest(self, *parts: object) -> str:
        return _hash(encode([1, self.identity, *parts]))

    def _init(self, db: sqlite3.Connection) -> None:
        db.executescript("""
            CREATE TABLE revisions(id TEXT PRIMARY KEY, body BLOB NOT NULL);
            CREATE TABLE pointer(current TEXT, previous TEXT, epoch INTEGER, digest TEXT);
            CREATE TABLE draft(token TEXT, body BLOB NOT NULL);
        """)
        self._point(db, "defaults", "defaults", 0)

    def _create(self) -> None:
        self.root.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self.root.parent) as tmp:
            folder = Path(tmp)
            private(folder, fresh=True)
            file = folder / "state.sqlite"
            file.touch(mode=0o600)
            with closing(sqlite3.connect(file)) as db, db:
                self._init(db)
            try:
                folder.rename(self.root)
            except OSError:
                if not self.root.is_dir():
                    raise

    @contextmanager
    def _open(self, write: bool = False) -> Iterator[sqlite3.Connection]:
        try:
            check_path(self.root)
            try:
                self.root.lstat()
            except FileNotFoundError:
                if write:
                    self._create()
                else:
                    with closing(sqlite3.connect(":memory:")) as db:
                        self._init(db)
                        yield db
                    return
            file = check_path(self.root / "state.sqlite")
            for ext in ("-journal", "-wal", "-shm"):
                check_path(file.with_name(file.name + ext))
            private(self.root)
            private(file)
            with (
                closing(sqlite3.connect(file.as_uri() + "?mode=rw", uri=True, timeout=2)) as db,
                db,
            ):
                db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 3 * 1024 * 1024)
                db.execute("PRAGMA trusted_schema=OFF")
                db.execute("PRAGMA synchronous=FULL")
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield db
        except sqlite3.Error as exc:
            raise ValueError("language store unavailable, damaged or busy") from exc

    def _point(self, db: sqlite3.Connection, current: str, previous: str, epoch: int) -> None:
        db.execute("DELETE FROM pointer")
        db.execute(
            "INSERT INTO pointer VALUES(?,?,?,?)",
            (current, previous, epoch, self._digest(current, previous, epoch)),
        )

    def _head(self, db: sqlite3.Connection) -> tuple[str, str, int]:
        rows = db.execute("SELECT current, previous, epoch, digest FROM pointer LIMIT 2").fetchall()
        if (
            len(rows) != 1
            or not all(isinstance(t, str) for t in rows[0][:2])
            or type(rows[0][2]) is not int
            or rows[0][3] != self._digest(*rows[0][:3])
        ):
            raise ValueError("invalid active revision pointer")
        current, previous, epoch, _ = rows[0]
        return current, previous, epoch

    def _read(self, db: sqlite3.Connection, revision: str, epoch: int) -> State:
        if revision == "defaults":
            return State(epoch=epoch)
        row = db.execute("SELECT body FROM revisions WHERE id=?", (revision,)).fetchone()
        if not row or not isinstance(row[0], bytes) or self._digest(_hash(row[0])) != revision:
            raise ValueError("missing or damaged revision")
        obj = _decode(row[0])
        return State(
            revision,
            "",
            obj["packs"],
            set(obj["disabled"]),
            set(obj["off"]),
            epoch,
            obj["snapshot"],
        )

    def _draft(self, db: sqlite3.Connection) -> State:
        current, _, epoch = self._head(db)
        row = db.execute("SELECT token, body FROM draft").fetchone()
        if not row:
            return self._read(db, current, epoch)
        token, raw = row
        if not isinstance(raw, bytes) or self._digest("draft", _hash(raw)) != token:
            raise ValueError("damaged draft")
        obj = _decode(raw)
        if (current, epoch) != (obj["base"], obj["epoch"]):
            raise ValueError("stale draft; review before discarding")
        return State(
            current,
            token,
            obj["packs"],
            set(obj["disabled"]),
            set(obj["off"]),
            epoch,
            obj["snapshot"],
        )

    def active(self) -> State:
        with self._open() as db:
            current, _, epoch = self._head(db)
            return self._read(db, current, epoch)

    def draft(self) -> State:
        with self._open() as db:
            return self._draft(db)

    def save(self, state: State) -> None:
        snap = state.compile()
        raw = encode(
            dict(
                base=state.base,
                epoch=state.epoch,
                packs=state.packs,
                disabled=sorted(state.disabled),
                off=sorted(state.off),
                snapshot=snap.revision,
            )
        )
        token = self._digest("draft", _hash(raw))
        with self._open(True) as db:
            old = self._draft(db)
            if (old.base, old.epoch, old.token) != (state.base, state.epoch, state.token):
                raise ValueError("stale draft; read the latest selection")
            db.execute("DELETE FROM draft")
            db.execute("INSERT INTO draft VALUES(?,?)", (token, raw))
        state.token = token
        state.reviewed = snap.revision

    def discard(self, expected: str | None = None) -> None:
        with self._open(True) as db:
            if expected is not None and self._draft(db).token != expected:
                raise ValueError("stale draft")
            db.execute("DELETE FROM draft")

    def discard_damaged(self) -> None:
        with self._open(True) as db:
            if not db.execute("SELECT 1 FROM draft").fetchone():
                raise ValueError("no draft")
            try:
                self._draft(db)
            except ValueError:
                db.execute("DELETE FROM draft")
            else:
                raise ValueError("draft is readable; review and discard normally")

    def activate(self, expected: str) -> str:
        with self._open(True) as db:
            state = self._draft(db)
            if not expected or expected != state.token:
                raise ValueError("missing or stale draft")
            raw = db.execute("SELECT body FROM draft").fetchone()[0]
            state.compile(activating=True)
            revision = self._digest(_hash(raw))
            db.execute("INSERT INTO revisions VALUES(?,?)", (revision, raw))
            self._point(db, revision, state.base, state.epoch + 1)
            db.execute("DELETE FROM draft")
        return revision

    def history(self) -> list[str]:
        with self._open() as db:
            return [
                "defaults",
                *(row[0] for row in db.execute("SELECT id FROM revisions ORDER BY rowid")),
            ]

    def get(self, revision: str) -> State:
        with self._open() as db:
            return self._read(db, revision, -1)

    def rollback(self, revision: str | None = None) -> str:
        with self._open(True) as db:
            if db.execute("SELECT 1 FROM draft").fetchone():
                raise ValueError("draft exists; explicitly discard or activate it first")
            try:
                current, previous, epoch = self._head(db)
            except ValueError:
                if revision is None:
                    raise
                current = previous = revision
                epoch = int.from_bytes(os.urandom(7))
            target = previous if revision is None else revision
            self._read(db, target, epoch).compile(activating=True)
            self._point(db, target, current, epoch + 1)
        return target


def load(directory: Path) -> Snapshot:
    return Store(directory).active().compile(activating=True)
