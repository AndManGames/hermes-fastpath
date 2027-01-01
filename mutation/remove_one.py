"""Grocy 4.7.1: conditional removal under a single short SQLite write lock.

The caller supplies neither a path nor SQL over the wire. Unknown schema, extra
metadata, concurrent edits and partial quantities are not eligible for removal.
"""

import hashlib
import sqlite3
import time
from contextlib import closing

from mutation.add_only import LINES, LISTS, PRODUCTS, UNITS, View, counted, plan, removal_identity
from mutation.gate import require

SCHEMA = {
    "a0918a1fedee8a0360256a48786912424edec200ae62053cd7a67bd797327882",
    "7822301c2ee5bd050f7e295022621c1ea44659af994724d5aa92d0c050f69e63",
    "3e454cc4ef7424b2fcd7aa55d0395ce9ca26c2b96883e0fcbc2deb0c46a6cea3",
}
READ = {
    LINES: "SELECT id,product_id,note,amount,row_created_timestamp,shopping_list_id,done,qu_id FROM shopping_list",
    LISTS: "SELECT id,name FROM shopping_lists",
    PRODUCTS: "SELECT id,name,active,qu_id_stock,qu_id_purchase FROM products",
    UNITS: "SELECT id,name FROM quantity_units",
}


def authorize(action, table, column, database, trigger):
    if trigger is not None or database not in ("main", None):
        return sqlite3.SQLITE_DENY
    if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_TRANSACTION):
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ and table in {
        "sqlite_master",
        "products",
        "quantity_units",
        "shopping_list",
        "shopping_lists",
        "userfields",
    }:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_DELETE and table == "shopping_list":
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


class LockedView:
    def __init__(self, db):
        self.db = db

    def request(self, method, path):
        require(method == "GET")
        return [dict(row) for row in self.db.execute(READ[path])]


def conditional_remove(path, cfg, text, expected, expires, *, connected=lambda: True):
    committing = False
    try:
        cmd = counted(text)
        require(cmd and cmd.language == "de" and cmd.action == "remove")
        require(time.monotonic() < expires <= time.monotonic() + 11)
        require(path.resolve(strict=True) == path and path.stat().st_nlink == 1)
        with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=0.4)) as db:
            db.row_factory = sqlite3.Row
            db.executescript(
                "PRAGMA trusted_schema=OFF;PRAGMA foreign_keys=ON;PRAGMA synchronous=FULL;PRAGMA temp_store=MEMORY;"
            )
            require(db.execute("PRAGMA journal_mode").fetchone()[0] == "delete")
            db.set_authorizer(authorize)
            db.execute("BEGIN IMMEDIATE")
            schema = db.execute(
                "SELECT sql FROM sqlite_master WHERE tbl_name='shopping_list' AND type IN ('table','trigger')"
            )
            # Grocy ships CRLF migrations on Windows; the container stores LF.
            require(
                {hashlib.sha256(r[0].replace("\r\n", "\n").encode()).hexdigest() for r in schema}
                == SCHEMA
            )
            require(
                not db.execute(
                    "SELECT 1 FROM userfields WHERE entity IN ('shopping_list','shopping_list_items') LIMIT 1"
                ).fetchone()
            )
            view = View(LockedView(db))
            policy, _, before = plan(view, cfg, cmd)
            require(removal_identity(view, policy, before) == expected)
            require(connected() and time.monotonic() < expires)
            result = db.execute(
                """DELETE FROM shopping_list WHERE id=? AND shopping_list_id=?
                AND product_id=? AND qu_id=? AND amount=? AND done=0 AND (note IS NULL OR note='')""",
                (before.target, policy.list_id, policy.product_id, policy.unit_id, cmd.quantity),
            )
            require(result.rowcount == db.total_changes == 1)
            require(connected() and time.monotonic() < expires)
            committing = True
            db.commit()
            return "committed"
    except Exception:
        return "uncertain" if committing else "unchanged"
