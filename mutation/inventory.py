"""Selected whole-package purchase/consumption. No inventory corrections or list changes."""

import re
import time
from contextlib import closing

from fastpath.records import amount, flag, identifier, index, label, resolve, row

from mutation.add_only import LINES, PRODUCTS, counted
from mutation.gate import fingerprint, ledger, mark, norm, require, reserve


def parse(text):
    require(isinstance(text, str) and len(text) <= 256)
    match = re.fullmatch(
        r"buche (eine packung|(?:[2-9]|10) packungen) ([a-zäöü -]{1,63}) als (einkauf|verbrauch)",
        text,
    )
    require(match)
    measure, product, action = match.groups()
    cmd = counted(f"setze {measure} {product} auf die einkaufsliste")
    require(cmd.product == product)
    return cmd, "purchase" if action == "einkauf" else "consume"


def snapshot(api, cfg, cmd):
    key = identifier(cfg["product"])
    products = index(api.request("GET", PRODUCTS))
    require(resolve(products, cmd.product, {}) == key)
    product = products[key]
    require(label(product["name"]) == cfg["name"] and norm(cfg["name"]) == cmd.product)
    require(
        flag(product["active"])
        and not flag(product["enable_tare_weight_handling"])
        and not flag(product["no_own_stock"])
        and product["parent_product_id"] is None
        and str(product["default_best_before_days"]) == "0"
        and not flag(product["auto_reprint_stock_label"])
        and str(product["default_stock_label_type"]) == "0"
    )
    require(identifier(product["location_id"]) == cfg["location"])
    require(
        all(
            identifier(product[k]) == cfg["unit"]
            for k in ("qu_id_purchase", "qu_id_stock", "qu_id_consume")
        )
    )
    details = row(api.request("GET", f"stock/products/{key}"))
    require(identifier(details["product"]["id"]) == key and not flag(details["has_childs"]))
    unit = details["quantity_unit_stock"]
    require(identifier(unit["id"]) == cfg["unit"] and norm(unit["name"]) == "pack")
    total = amount(details["stock_amount"])
    require(total == int(total) and total == amount(details["stock_amount_aggregated"]))
    require(amount(details["stock_amount_opened"]) == 0)
    entries = index(api.request("GET", f"stock/products/{key}/entries"))
    units = 0
    for entry in entries.values():
        require(
            identifier(entry["product_id"]) == key
            and identifier(entry["location_id"]) == cfg["location"]
        )
        count = amount(entry["amount"])
        require(count > 0 and count == int(count) and not flag(entry["open"]))
        units += int(count)
    require(units == total)
    lines = index(api.request("GET", LINES))
    return int(total), fingerprint([product, unit, lines])


def verify(rows, cfg, action, delta):
    entries = index(rows)
    require(1 <= len(entries) <= abs(delta))
    ids = set()
    total = 0
    for entry in entries.values():
        require(
            identifier(entry["product_id"]) == cfg["product"]
            and identifier(entry["user_id"]) == cfg["uid"]
        )
        require(
            identifier(entry["location_id"]) == cfg["location"]
            and entry["transaction_type"] == action
        )
        require(not flag(entry["undone"]) and not flag(entry["spoiled"]))
        require(re.fullmatch("[a-f0-9]{13}", entry["transaction_id"]))
        ids.add(entry["transaction_id"])
        value = entry["amount"]
        require(re.fullmatch("-?[1-9][0-9]?", str(value)) and int(value) * delta > 0)
        total += int(value)
    require(total == delta and len(ids) == 1)


def execute_stock(api, directory, policy, cfg, request, connected=lambda: True):
    sent = False
    try:
        require(set(request) == {"source", "token", "list", "command", "expires"})
        require(
            request["source"] == policy["source"] and identifier(request["list"]) == policy["list"]
        )
        token = request["token"]
        require(re.fullmatch("[a-f0-9]{64}", token))
        cmd, action = parse(request["command"])
        require(cmd.product == norm(cfg["name"]))
        expires = request["expires"]
        require(time.monotonic() < expires <= time.monotonic() + 11)
        delta = cmd.quantity if action == "purchase" else -cmd.quantity
        signature = fingerprint([cfg["product"], delta])
        with closing(ledger(directory)) as db:
            if not reserve(db, token):
                return "blocked"
            try:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS stock_last(signature TEXT PRIMARY KEY, at INTEGER NOT NULL)"
                )
                if db.execute(
                    "SELECT 1 FROM stock_last WHERE signature=? AND at>?",
                    (signature, int(time.time()) - 90),
                ).fetchone():
                    return "recent"
                before = snapshot(api, cfg, cmd)
                if before[0] + delta < 0:
                    return "insufficient"
                require(snapshot(api, cfg, cmd) == before)
                require(connected() and time.monotonic() < expires)
                mark(db, token, "reserved", "pending")
                sent = True
                result = api.change(action, cmd.quantity)
                verify(result, cfg, action, delta)
                require(snapshot(api, cfg, cmd) == (before[0] + delta, before[1]))
                with db:
                    db.execute(
                        "INSERT OR REPLACE INTO stock_last VALUES(?,?)",
                        (signature, int(time.time())),
                    )
                mark(db, token, "pending", "verified")
                return "purchased" if delta > 0 else "consumed"
            finally:
                if not sent:
                    mark(db, token, "reserved", "closed")
    except Exception:
        return "uncertain" if sent else "refused"
