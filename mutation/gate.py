"""Typed commands, snapshot validation and durable operation fencing."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import unicodedata
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from fastpath.core import transcript
from fastpath.records import flag, identifier, index, items, label, resolve
from fastpath.shopping import UNSAFE

LINES = "objects/shopping_list"
WORDS = r"[a-zäöü]+(?:[- ][a-zäöü]+){0,4}"
RESERVED = UNSAFE | frozenset(
    "korrigiere korrektur correction eigentlich nein rückgängig undo stattdessen mehrere alles alle ganz gesamte zweimal einmal zwei drei one two all some more plus not again wieder nochmal now later morgen dann zuerst löschen lösche delete clear replace change cancel stop".split()
)
PATTERNS = (
    ("de", "add", rf"setze (?:ein|eine|einen) ([a-zäöü]+) ({WORDS}) auf die einkaufsliste"),
    ("de", "remove", rf"entferne (?:ein|eine|einen) ([a-zäöü]+) ({WORDS}) von der einkaufsliste"),
)


def norm(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


@dataclass(frozen=True)
class Command:
    language: str
    action: str
    unit: str
    product: str
    quantity: int = 1


def recognize(message: object) -> Command | None:
    parsed = transcript(message)
    if not parsed or parsed[0].endswith("?"):
        return None
    # transcript() strips terminal punctuation; interrogatives are not imperatives.
    if not isinstance(message, str) or "?" in message.partition("\n")[0]:
        return None
    text = parsed[0]
    for language, action, pattern in PATTERNS:
        match = re.fullmatch(pattern, text)
        if match:
            unit, product = match.groups()
            if len(product) <= 63 and not RESERVED.intersection(
                re.split("[- ]", unit + " " + product)
            ):
                return Command(language, action, unit, product)
    return None


@dataclass(frozen=True)
class Policy:
    list_id: int = 0
    list_name: str = ""
    product_id: int = 0
    product_name: str = ""
    unit_id: int = 0
    unit_name: str = ""
    aliases: tuple[str, ...] = ()


class Api(Protocol):
    def request(self, method: str, path: str, body: dict[str, int] | None = None) -> object: ...


class Refuse(Exception):
    pass


def require(ok: object) -> None:
    if not ok:
        raise Refuse()


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs))
    return obj


def validate_scope(cfg, extra):
    # Never silently turn a misspelled or invalid product pin into catalog-wide access.
    require(set(cfg) <= {"list", "name", "aliases", "product_id"} | extra)
    require(type(cfg["list"]) is int and cfg["list"] > 0)
    if "product_id" in cfg:
        require(type(cfg["product_id"]) is int and cfg["product_id"] > 0)
    aliases = cfg.get("aliases", {})
    require(type(aliases) is dict)
    for name, key in aliases.items():
        require(name and norm(name) == name and type(key) is int and key > 0)


def fingerprint(value: object) -> str:
    data = json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(data.encode()).hexdigest()


@dataclass(frozen=True)
class Snapshot:
    digest: str
    target: int | None
    unchanged: str
    ids: frozenset[int]


def inspect(api: Api, policy: Policy, cmd: Command) -> Snapshot:
    lists = index(api.request("GET", "objects/shopping_lists"))
    target = lists[policy.list_id]
    require(target["name"] == policy.list_name)
    products = index(api.request("GET", "objects/products"))
    aliases = {norm(x): policy.product_id for x in policy.aliases}
    key = resolve(products, cmd.product, aliases)
    require(key == policy.product_id)
    product = products[policy.product_id]
    require(product["name"] == policy.product_name and flag(product["active"]))
    require(resolve(products, norm(policy.product_name), {}) == policy.product_id)
    require(
        identifier(product["qu_id_stock"])
        == identifier(product["qu_id_purchase"])
        == policy.unit_id
    )
    units = index(api.request("GET", "objects/quantity_units"))
    unit = units[policy.unit_id]
    require(unit["name"] == policy.unit_name and norm(policy.unit_name) == cmd.unit)
    require(sum(norm(label(u["name"])) == cmd.unit for u in units.values()) == 1)
    raw = api.request("GET", LINES)
    by_id = index(raw)
    entries = items(raw, policy.list_id)
    require(all(e.done or e.product in products for e in entries))
    selected = [e for e in entries if e.product == key]
    require(len(selected) <= 1)
    row_id = None
    if selected:
        item = selected[0]
        require(not item.done and item.quantity == cmd.quantity and item.unit == policy.unit_id)
        require("note" in by_id[item.id] and item.note in (None, ""))
        row_id = item.id
    # Bind the whole listing, including other lists, but never persist catalog data or notes.
    other = {i: r for i, r in by_id.items() if i != row_id}
    unchanged = fingerprint([lists, products, units, other])
    return Snapshot(
        fingerprint([unchanged, by_id[row_id] if row_id is not None else None]),
        row_id,
        unchanged,
        frozenset(by_id),
    )


def provision(directory: Path) -> None:
    """Explicit one-time initialization in a trusted, private operator directory."""
    directory.mkdir(mode=0o700, exist_ok=False)
    path = directory / "attempts.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE attempts(token TEXT PRIMARY KEY, status TEXT NOT NULL)")
    path.chmod(0o600)


def ledger(directory: Path) -> sqlite3.Connection:
    path = directory / "attempts.sqlite"
    require(path.is_file() and path.resolve() == path.absolute() and path.stat().st_nlink == 1)
    if hasattr(os, "getuid"):
        for node in (directory, path):
            require(node.stat().st_uid == os.getuid() and not node.stat().st_mode & 0o077)
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True, timeout=0.1)
    try:
        db.execute("PRAGMA synchronous=FULL")
        db.execute("PRAGMA trusted_schema=OFF")
        require(db.execute("PRAGMA quick_check").fetchall() == [("ok",)])
        return db
    except BaseException:
        db.close()
        raise


def reserve(db: sqlite3.Connection, token: str) -> bool:
    with db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute(
            "SELECT 1 FROM attempts WHERE token=? OR status NOT IN ('closed','verified') LIMIT 1",
            (token,),
        ).fetchone():
            return False
        db.execute("INSERT INTO attempts VALUES (?, 'reserved')", (token,))
    return True


def mark(db: sqlite3.Connection, token: str, before: str, after: str) -> None:
    with db:
        require(
            db.execute(
                "UPDATE attempts SET status=? WHERE token=? AND status=?", (after, token, before)
            ).rowcount
            == 1
        )
