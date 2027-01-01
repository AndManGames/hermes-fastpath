"""Public runtime invariants, including deliberately rehashed hostile state."""

import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from fastpath import __version__
from fastpath.application import build
from fastpath.cli import DESCRIPTIONS, main
from fastpath.config import Settings
from fastpath.core import Intent, Request
from fastpath.grammar import READS
from fastpath.grocy import Grocy
from fastpath.storage import Store, encode
from fastpath.transport import HTTP


def test_scope_and_no_registration(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_FASTPATH_WRITES", "true")
    monkeypatch.setenv("GROCY_WRITES", "1")
    assert (
        set(DESCRIPTIONS)
        == READS
        == {
            "clock.time",
            "clock.weekday",
            "clock.date",
            "calculator.calculate",
            "grocy.list",
            "grocy.stock",
            "grocy.contains",
        }
    )
    router = build(Settings(), tmp_path)
    assert not any(handler.mutations for handler in router.integrations)
    assert not hasattr(Grocy, "_change")
    assert not Path("plugin/hermes-fastpath/fastpath/journal.py").exists()
    assert "Read-only" in router.route("Add tea to my shopping list.")
    assert __version__ == "0.1.0-alpha.5.dev.0"
    for options in (
        {"writes": True, "list_id": 2, "senders": ["test"]},
        {"intents": ["tool.run"]},
        {"actions": {}},
        {"writes": "true"},
    ):
        with pytest.raises(ValueError):
            Settings.parse(options)
    with pytest.raises(ValueError):
        build(Settings(writes=True), tmp_path)
    with pytest.raises(TypeError):
        build(Settings(), tmp_path, registry={"grocy.add": print})
    raw = Grocy(Settings(writes=True), tmp_path, lambda _: pytest.fail("unexpected connection"))
    for name in ("grocy.add", "grocy.remove", "grocy.delete", "tool.run", "mcp.call"):
        response = raw.execute(Intent(name, "en", ("tea",)), Request("one"))
        assert response is None or "Read-only" in response


@pytest.mark.parametrize(
    "method,path,body",
    [
        ("POST", "objects/shopping_list", {}),
        ("DELETE", "objects/shopping_list/9", None),
        ("PUT", "objects/products", None),
        ("PATCH", "stock/products/1", None),
        ("GET", "objects/products", {}),
        ("GET", "stock/products/1?write=1", None),
        ("GET", "objects/products/../secret", None),
        ("GET", "objects/users", None),
    ],
)
def test_rejected_before_connection(method, path, body, monkeypatch):
    client = HTTP("http://127.0.0.1", "fixture", 1, False, bool)
    monkeypatch.setattr(client.conn, "connect", lambda: pytest.fail("network attempted"))
    with pytest.raises(ValueError, match="unsupported read"):
        client.request(method, path, body)


@pytest.mark.parametrize("intent", ["grocy.add", "grocy.remove", "tool.run", "mcp.call"])
def test_cli_import_masks_and_forged_rollback(tmp_path, intent, capsys):
    home = ["--profile", str(tmp_path)]
    with pytest.raises(SystemExit) as exc:
        main([*home, "--writes", "true", "activate"])
    assert exc.value.code == 2
    assert main([*home, "test", "Add tea to my shopping list."]) == 1
    assert "read-only refusal" in capsys.readouterr().out
    rule = dict(id="fake.one", sentence="what is our secret", intent=intent)
    pack = dict(id="fake", rules=[rule], language="en", schema=1, revision=1)
    source = tmp_path / "fake.json"
    source.write_bytes(encode(pack))
    assert main([*home, "pack", "import", str(source)]) == 2
    assert main([*home, "rule", "disable", "sealed.grocy.add"]) == 2
    store = Store(tmp_path / "plugin-data/hermes-fastpath")
    store.save(store.draft())
    good = store.activate(store.draft().token)
    with closing(sqlite3.connect(store.root / "state.sqlite")) as db, db:
        obj = json.loads(db.execute("SELECT body FROM revisions").fetchone()[0])
        obj.update(packs={"fake": pack}, disabled=["fake.one"], off=["fake"])
        raw = encode(obj)
        bad = store._digest(hashlib.sha256(raw).hexdigest())
        db.execute("INSERT INTO revisions VALUES (?, ?)", (bad, raw))
    assert main([*home, "rollback", bad]) == 2
    assert store.active().base == good
    with closing(sqlite3.connect(store.root / "state.sqlite")) as db, db:
        store._point(db, bad, good, 2)
    with pytest.raises(ValueError):
        build(Settings(), store.root.parent)
    assert store.rollback(good) == good
