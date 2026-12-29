"""Read and refusal cases. Historical write suite: internal/d03-mutations."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastpath import shopping
from fastpath.config import Settings
from fastpath.core import Integration, Request, Router
from fastpath.grocy import Grocy

LIST = "What is on my shopping list?"
ADD = "Add oat milk to my shopping list."
REMOVE = "Remove oat milk from the shopping list."
STOCK = "How much oat milk do we have in stock?"


def entry(**fields):
    return dict(
        dict(id=9, shopping_list_id="3", product_id="4", amount="2.5", qu_id=8, done="0"), **fields
    )


class Store:
    def __init__(self):
        self.products = [dict(id="4", name="Oat Milk", qu_id_stock="7", active="1")]
        self.units = [dict(id=7, name="liter", name_plural="liters")]
        self.rows = [
            entry(id=1, shopping_list_id=1),
            entry(id=2, product_id=None, qu_id=None, amount=0, note="Fresh bread"),
            entry(id=8, product_id=5, done="true"),
        ]
        self.lists = [{"id": 1}, {"id": "3"}]
        self.stock = {
            "product": self.products[0],
            "quantity_unit_stock": self.units[0],
            "stock_amount": "0",
        }
        self.calls = []
        self.timeout = False

    def request(self, method, path, body=None):
        self.calls.append((method, path, body))
        if self.timeout:
            raise TimeoutError("secret")
        return {
            "objects/products": self.products,
            "objects/quantity_units": self.units,
            "objects/shopping_list": self.rows,
            "objects/shopping_lists": self.lists,
            "stock/products/4": self.stock,
        }[path]

    def close(self):
        pass

    def abort(self):
        pass


def route(store, directory, **options):
    config = Settings.parse(
        dict({"senders": ["device"], "list_id": 3, "verbose": True, "metrics": True}, **options)
    )
    handler = Grocy(config, directory, lambda _: store)
    return Router((Integration(shopping.recognize, handler.execute),)).route


@pytest.fixture
def store():
    mock = Store()
    yield mock
    assert all(method == "GET" and body is None for method, _, body in mock.calls)


def test_list_display_uses_stock_not_purchase_units(store, tmp_path):
    store.rows.append(entry())
    call = route(store, tmp_path)
    assert call(LIST) == "On your shopping list: “Fresh bread”, 2.5 liters “Oat Milk”."
    assert (
        call('"Was steht auf meiner Einkaufsliste?"\n[User sent audio: fixture.wav]')
        == "Auf deiner Einkaufsliste: “Fresh bread”, 2,5 liters “Oat Milk”."
    )


def test_english_reply_keeps_grocy_labels_and_uses_english_decimals(store, tmp_path):
    store.products[0]["name"] = "Äpfel"
    store.units[0].update(name="Stück", name_plural="Stück")
    store.rows = [entry()]
    call = route(store, tmp_path)
    for text in ("What's on my shopping list?", "Read my shopping list."):
        assert (
            call(f'"{text}"\n[User sent audio: fixture.wav]')
            == "On your shopping list: 2.5 Stück “Äpfel”."
        )
    assert call("Lies mir die Einkaufsliste vor.") == "Auf deiner Einkaufsliste: 2,5 Stück “Äpfel”."


def test_empty_and_completed(store, tmp_path):
    store.rows.pop(1)
    call = route(store, tmp_path)
    assert call("Lies mir die Einkaufsliste vor.") == "Deine Einkaufsliste ist leer."
    assert call("What do we need to buy?") == "Your shopping list is empty."
    assert ("GET", "objects/products", None) not in store.calls


def test_stock_and_alias(store, tmp_path):
    call = route(store, tmp_path, aliases={"Hafer Milch": 4})
    assert (
        call("Wie viel Hafer Milch haben wir noch auf Lager?") == "Vorrat für “Oat Milk”: 0 liters."
    )
    store.stock["stock_amount"] = "1.0"
    assert call(STOCK) == "In stock for “Oat Milk”: 1 liter."
    store.stock["product"] = {"id": 5}
    assert call(STOCK) is None
    assert call("How much milk is in stock?") is None


@pytest.mark.parametrize("bad", ["missing", "alias-conflict", "inactive", "duplicate", "malformed"])
def test_unsafe_identity(store, tmp_path, bad):
    aliases = {}
    if bad == "missing":
        store.products = []
    if bad == "alias-conflict":
        aliases = {"OAT MILK": 22}
    if bad == "inactive":
        store.products[0]["active"] = 0
    if bad == "duplicate":
        store.products.append(dict(store.products[0], name="OAT  MILK", id=7))
    if bad == "malformed":
        store.products[0]["id"] = None
    assert route(store, tmp_path, aliases=aliases)(STOCK) is None
    assert store.calls == [("GET", "objects/products", None)]


@pytest.mark.parametrize(
    "bad",
    [
        {"done": 2},
        {"done": None},
        {"amount": "NaN"},
        {"amount": "-1"},
        {"product_id": False},
        {"shopping_list_id": "3.0"},
        {"id": 1},
        {"product_id": 99},
        {"product_id": None, "note": "MEDIA:bad"},
        {"product_id": None, "note": "a\nb"},
        {"product_id": None, "note": "<tag>"},
    ],
)
def test_invalid_responses_are_misses(store, tmp_path, bad):
    store.rows.append(entry(**bad))
    assert route(store, tmp_path)(LIST) is None


def test_no_default_list_or_guessed_id(store, tmp_path):
    store.lists = [{"id": 1}]
    call = route(store, tmp_path)
    assert not call(LIST)
    assert call(ADD, Request("id"))
    assert route(store, tmp_path, writes=False, list_id=1)(LIST).count("Oat Milk") == 1


def test_read_only_and_no_receipt(store, tmp_path):
    call = route(store, tmp_path, writes=False)
    assert "Read-only" in call(ADD, Request("msg"))
    assert "Lesezugriff" in call("Entferne Hafermilch von meiner Einkaufsliste.", Request("msg2"))
    assert "No change" in route(store, tmp_path)(ADD)
    assert not store.calls


def test_read_timeout_before_action(store, tmp_path, caplog):
    store.timeout = True
    call = route(store, tmp_path)
    assert call(LIST) is None
    assert "secret" not in caplog.text
    store.timeout = False
    assert call(LIST)


def test_concurrent_replays(store, tmp_path):
    call = route(store, tmp_path)
    with ThreadPoolExecutor(max_workers=8) as pool:
        answers = list(pool.map(lambda msg: call(msg, Request("same")), [ADD, REMOVE] * 6))
    assert all("Read-only" in answer for answer in answers)
    assert not store.calls and not list(tmp_path.iterdir())
