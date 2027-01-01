"""One fixed list and device. Removal requires a separate conditional operation."""

import re
import time
from contextlib import closing
from dataclasses import replace

from fastpath.records import flag, identifier, index, items, label, resolve, row

from mutation.gate import (
    LINES,
    Policy,
    fingerprint,
    inspect,
    ledger,
    mark,
    norm,
    recognize,
    require,
    reserve,
)

PRODUCTS = "objects/products"
UNITS = "objects/quantity_units"
LISTS = "objects/shopping_lists"
READS = (LISTS, PRODUCTS, UNITS, LINES)


class View:
    def __init__(self, api):
        self.data = {path: api.request("GET", path) for path in READS}

    def request(self, method, path, body=None):
        require(method == "GET" and body is None)
        return self.data[path]


def counted(text):
    # The gateway emits digits only for multiple units. Parse again on both sides
    # of the privilege boundary; never turn unrecognized counts into one.
    require(isinstance(text, str) and len(text) <= 256)
    match = re.fullmatch(r"(setze|entferne) ([2-9]|10) (packungen|packs|liter) (.+)", text)
    if not match:
        cmd = recognize(text)
        require(cmd and cmd.unit not in ("packungen", "packs"))
        return cmd
    verb, amount, unit, tail = match.groups()
    cmd = recognize(f"{verb} eine {unit} {tail}")
    require(cmd and cmd.unit == unit)
    return replace(cmd, quantity=int(amount))


def plan(view, cfg, cmd):
    lists = index(view.data[LISTS])
    target = cfg["list"]
    require(lists[target]["name"] == cfg["name"])
    products = index(view.data[PRODUCTS])
    key = resolve(products, cmd.product, cfg["aliases"])
    require(key is not None and (not cfg.get("product_id") or cfg["product_id"] == key))
    product = products[key]
    require(flag(product["active"]))
    unit = identifier(product["qu_id_stock"])
    require(unit == identifier(product["qu_id_purchase"]))
    units = index(view.data[UNITS])
    names = {i: norm(label(u["name"])) for i, u in units.items()}
    require(type(cmd.quantity) is int and 1 <= cmd.quantity <= 10)
    wanted = cmd.unit
    if cmd.quantity > 1:
        require(wanted in ("packungen", "packs", "liter"))
        if wanted != "liter":
            require(wanted not in names.values())
            wanted = "packung" if wanted == "packungen" else "pack"
    if wanted == "packung" and wanted not in names.values():
        wanted = "pack"
    require([i for i, name in names.items() if name == wanted] == [unit])
    lines = items(view.data[LINES], target)
    require(all(line.done or line.product in products for line in lines))
    hits = [line for line in lines if line.product == key]
    require(cmd.action in ("add", "remove"))
    if hits:
        require(len(hits) == 1 and not hits[0].done)
        if cmd.action == "add":
            return None
    elif cmd.action == "remove":
        return None
    policy = Policy(
        target,
        cfg["name"],
        key,
        product["name"],
        unit,
        units[unit]["name"],
        (cmd.product,),
    )
    command = replace(cmd, unit=norm(policy.unit_name))
    return policy, command, inspect(view, policy, command)


def removal_identity(view, policy, before):
    line = index(view.data[LINES])[before.target]
    require(isinstance(line["row_created_timestamp"], str) and line["row_created_timestamp"])
    return fingerprint(
        [
            policy.list_id,
            policy.list_name,
            policy.product_id,
            policy.product_name,
            policy.unit_id,
            policy.unit_name,
            before.target,
            int(items([line], policy.list_id)[0].quantity),
            line["row_created_timestamp"],
            line["note"],
        ]
    )


def execute(api, directory, cfg, request, connected=lambda: True, *, remove=None):
    sent = False
    try:
        require(set(request) == {"source", "list", "token", "command", "expires"})
        require(request["source"] == cfg["source"] and identifier(request["list"]) == cfg["list"])
        token = request["token"]
        require(re.fullmatch("[a-f0-9]{64}", token))
        cmd = counted(request["command"])
        require(cmd and cmd.language == "de")
        deleting = cmd.action == "remove"
        require(cmd.action == "add" or (deleting and remove is not None))
        expires = request["expires"]
        require(time.monotonic() < expires <= time.monotonic() + 11)
        with closing(ledger(directory)) as db:
            if not reserve(db, token):
                return "blocked"
            try:
                view = View(api)
                proposal = plan(view, cfg, cmd)
                if proposal is None:
                    return "absent" if deleting else "present"
                policy, command, before = proposal
                require(
                    (before.target is not None) == deleting
                    and plan(View(api), cfg, cmd) == proposal
                )
                if deleting:
                    expected = removal_identity(view, policy, before)
                require(connected() and time.monotonic() < expires)
                mark(db, token, "reserved", "pending")
                sent = True
                if deleting:
                    status = remove(request["command"], expected, expires)
                    if status in ("unchanged", "unavailable"):
                        mark(db, token, "pending", "closed")
                        return "refused"
                    require(status == "committed")
                    after = inspect(View(api), policy, command)
                    require(after.target is None and before.target not in after.ids)
                else:
                    payload = dict(
                        shopping_list_id=policy.list_id,
                        product_id=policy.product_id,
                        qu_id=policy.unit_id,
                        amount=command.quantity,
                        done=0,
                    )
                    result = row(api.request("POST", LINES, payload))
                    created = identifier(result["created_object_id"])
                    after = inspect(View(api), policy, command)
                    require(created not in before.ids and after.target == created)
                require(before.unchanged == after.unchanged)
                mark(db, token, "pending", "verified")
                return "removed" if deleting else "verified"
            finally:
                if not sent:
                    mark(db, token, "reserved", "closed")
    except Exception:
        return "uncertain" if sent else "refused"
