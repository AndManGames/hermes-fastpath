"""Synthetic, real Grocy 4.7.1 + fixed HTTP adapter. No live targets."""

import hashlib
import http.client
import importlib
import json
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import pytest
from fastpath.writer import canonical_command

from mutation import service
from mutation.gate import LINES, Refuse, provision
from mutation.inventory import execute_stock
from mutation.lab import Api, instance

ROLE = "lab-stock"
AUTO = "shopping_list_auto_add_below_min_stock_amount"
GRANTS = {"STOCK_PURCHASE", "STOCK_CONSUME"}


def selected(db, list_id):
    # Bind the synthetic product by its single open row.
    (product,) = db.execute(
        """SELECT p.id,p.name,p.qu_id_stock,p.location_id FROM shopping_list s
        JOIN products p ON p.id=s.product_id JOIN quantity_units q ON q.id=p.qu_id_stock
        WHERE s.shopping_list_id=? AND s.done=0 AND s.amount=1 AND s.qu_id=p.qu_id_stock
        AND lower(q.name)='pack' AND p.active=1""",
        (list_id,),
    ).fetchall()
    return product


def register(db, product):
    with db:
        db.execute("BEGIN IMMEDIATE")
        assert db.execute(
            """SELECT p.id,p.name,p.qu_id_stock,p.location_id FROM products p
            JOIN quantity_units q ON p.qu_id_stock=q.id WHERE p.id=? AND p.active=1 AND p.qu_id_purchase=q.id
            AND p.qu_id_consume=q.id AND lower(q.name)='pack' AND p.enable_tare_weight_handling=0
            AND p.no_own_stock=0 AND p.parent_product_id IS NULL AND p.default_best_before_days=0
            AND p.default_stock_label_type=0 AND p.auto_reprint_stock_label=0""",
            (product[0],),
        ).fetchall() == [product]
        found = db.execute("SELECT id FROM users WHERE username=?", (ROLE,)).fetchall()
        if not found:
            uid = db.execute(
                "INSERT INTO users(username,password) VALUES(?,?)", (ROLE, secrets.token_hex(32))
            ).lastrowid
            db.execute(
                "INSERT INTO user_permissions(user_id,permission_id) SELECT ?,id FROM permission_hierarchy WHERE name IN ('STOCK_PURCHASE','STOCK_CONSUME')",
                (uid,),
            )
            db.execute(
                "INSERT INTO api_keys(api_key,user_id,expires,key_type,description) VALUES(?,?,'2032-01-01 00:00:00','default','fixture stock')",
                (secrets.token_hex(24), uid),
            )
            db.execute(
                "INSERT INTO user_settings(user_id,key,value) VALUES(?,?,?)", (uid, AUTO, "0")
            )
        else:
            ((uid,),) = found
        assert {
            r[0]
            for r in db.execute(
                "SELECT permission_name FROM user_permissions_resolved WHERE user_id=?", (uid,)
            )
        } == GRANTS
        assert db.execute(
            "SELECT value FROM user_settings WHERE user_id=? AND key=?", (uid, AUTO)
        ).fetchall() == [("0",)]
        ((key, desc),) = db.execute(
            "SELECT api_key,description FROM api_keys WHERE user_id=?", (uid,)
        ).fetchall()
        assert desc == "fixture stock" and db.execute(
            "SELECT count(*) FROM api_keys WHERE api_key=?", (key,)
        ).fetchone() == (1,)
        return dict(
            product=product[0],
            name=product[1],
            unit=product[2],
            location=product[3],
            uid=uid,
            key=key,
        )


BUY = "buche 2 packungen testrolle als einkauf"
USE = "buche eine packung testrolle als verbrauch"


@pytest.fixture(scope="module")
def catalog_stock():
    with instance() as api:
        router = Path(api.process.args[-1])
        reader = Api(api.process, api.port, api.session)
        reader.key = api.roles["reader"]
        location = api.request("GET", "objects/locations")[0]["id"]
        unit = next(
            u["id"] for u in api.request("GET", "objects/quantity_units") if u["name"] == "Pack"
        )
        pid = api.add(
            "products",
            name="Testrolle",
            qu_id_purchase=unit,
            qu_id_consume=unit,
            qu_id_stock=unit,
            location_id=location,
        )
        list_id = api.add("shopping_lists", name="Probe")
        api.add(
            "shopping_list", shopping_list_id=list_id, product_id=pid, amount=1, qu_id=unit, done=0
        )
        with closing(sqlite3.connect(router.parent / "app/data/grocy.db")) as db:
            db.execute("pragma trusted_schema=off")
            target = selected(db, list_id)
            cfg = register(db, target)
            assert register(db, target) == cfg
        policy = dict(port=api.port, list=list_id, source=hashlib.sha256(b"stick").hexdigest())
        assert reader.http("POST", f"/api/stock/products/{pid}/add", dict(amount=1))[0] == 403
        yield api, policy, cfg


@pytest.fixture
def stock(catalog_stock, monkeypatch, tmp_path):
    api, policy, cfg = catalog_stock
    client = service.SelectedStock(policy, cfg)
    directory = tmp_path / "ledger"
    provision(directory)
    monkeypatch.setattr(service, "listener", lambda p: 1)
    original = http.client.HTTPConnection.request
    writes = []

    def request(self, method, url, body=None, headers=None):
        assert self.host == "127.0.0.1" and self.port == api.port
        if method == "POST":
            writes.append(url)
        original(self, method, url, body, headers | {"X-Lab": api.session})

    monkeypatch.setattr(http.client.HTTPConnection, "request", request)

    def send(command, **extra):
        req = dict(
            source=policy["source"],
            token=secrets.token_hex(32),
            list=policy["list"],
            expires=time.monotonic() + 10,
            command=command,
        )
        return execute_stock(client, directory, policy, cfg, req | extra)

    return client, send, writes


def test_purchase_and_consumption(stock):
    client, send, writes = stock
    original = client.request("GET", LINES)
    token = secrets.token_hex(32)
    assert send(BUY, token=token) == "purchased"
    assert send(BUY, token=token) == "blocked"
    assert send(BUY) == "recent"
    assert send(USE) == "consumed"
    assert send(USE) == "recent"
    assert client.request("GET", LINES) == original
    assert [s.split("/")[-1] for s in writes] == ["add", "consume"]


def test_refuse_and_no_general_http(stock):
    client, send, writes = stock
    for command in [
        BUY.replace("testrolle", "unbekannt"),
        BUY.replace("2", "12"),
        BUY.replace("2", "-2"),
        BUY + "?",
        BUY.replace("packungen", "liter"),
        BUY.replace("testrolle", "testrolle und tee"),
    ]:
        assert send(command) == "refused"
    assert send(BUY, source="other") == "refused"
    assert send(BUY, expires=0) == "refused"
    assert send("buche 10 packungen testrolle als verbrauch") == "insufficient"
    with pytest.raises(Refuse):
        client.request("GET", "objects/users")
    with pytest.raises(Refuse):
        client.change("inventory", 1)
    with pytest.raises(Refuse):
        client.change("purchase", True)
    assert not writes


@pytest.mark.parametrize("bad", ["consume", "wrong_user", "timeout", "wrong_delta"])
def test_unclear_result_cannot_repeat(stock, monkeypatch, bad):
    client, send, writes = stock
    change = client.change

    def corrupt(*args):
        receipt = change(*args)
        if bad == "timeout":
            raise TimeoutError
        if bad == "consume":
            receipt[0]["transaction_type"] = "consume"
        if bad == "wrong_user":
            receipt[0]["user_id"] = 1
        if bad == "wrong_delta":
            receipt[0]["amount"] = 1
        return receipt

    monkeypatch.setattr(client, "change", corrupt)
    assert send(BUY) == "uncertain"
    assert send(BUY) == "blocked" and send(USE) == "blocked"
    assert len(writes) == 1


def test_sdk_stock_voice(stock, catalog_stock, monkeypatch):
    pytest.importorskip("hermes_sdk")
    from hermes_sdk import gateway, turn
    from hermes_sdk.services import SessionOrigin
    from hermes_sdk.testing import FakeServices, FakeSession, TestHost

    _, send, writes = stock
    _, policy, _ = catalog_stock
    adapter = importlib.import_module("plugin.hermes-fastpath")
    bridge = importlib.import_module("plugin.hermes-fastpath.fastpath.writer")
    monkeypatch.setattr(bridge, "SOCKET", type("Socket", (), {"is_socket": lambda self: True})())

    def deliver(raw):
        data = json.loads(raw)
        return send(**data).encode()

    monkeypatch.setattr(bridge, "exchange", deliver)
    origin = SessionOrigin("gadget", "stick", user_id="stick")
    session = FakeSession("session", key="route", origin=origin)
    services = FakeServices(
        settings={
            "options": {
                "senders": ["stick"],
                "chats": ["stick"],
                "writer_actions": ["add", "remove", "purchase", "consume"],
                "list_id": policy["list"],
            }
        },
        session=session,
    )
    with TestHost(adapter.plugin, services=services) as host:
        for mid, text, expected in [
            ("1", "Buche bitte eine Packung Testrolle als Einkauf.", "purchased"),
            ("2", "Buche eine Packung Testrolle als Einkauf.", "recent"),
            ("3", "Buche eine Packung Testrolle als Verbrauch?", "refused"),
            ("4", "Buche eine Packung Testrolle als Verbrauch.", "consumed"),
        ]:
            host.fire_hook(
                gateway.admitted,
                dict(
                    platform="gadget",
                    session_key="route",
                    message_id=mid,
                    text="",
                    source={"user_id": "stick", "chat_id": "stick"},
                ),
            )
            reply = host.fire_hook(
                turn.before_start,
                dict(
                    platform="gadget",
                    session_id="session",
                    user_message=f'"{text}"\n[User sent audio: test.wav]',
                    conversation_history=[],
                    turn_id=mid,
                    is_first_turn=True,
                ),
            )
            assert bridge.ANSWERS[expected.encode()] in str(reply)
    assert len(writes) == 2


def test_explicit_intents_only():
    assert canonical_command("bitte buche zwei packungen testrolle als einkauf") == BUY
    assert canonical_command("buche bitte eine packung testrolle als verbrauch") == USE
    for text in [
        "ich habe zwei packungen testrolle gekauft",
        "buche keine packung testrolle als verbrauch",
        "buche zwei liter testrolle als einkauf",
        "buche eine packung testrolle nicht als verbrauch",
        "buche eine packung testrolle als verbrauch und entferne sie",
    ]:
        assert canonical_command(text) is None
