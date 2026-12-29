"""D03 review and recovery regressions."""

import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest
from fastpath import grammar
from fastpath.storage import Store, load

from tests.test_cli import invoke


def data(home):
    return home / "plugin-data" / "hermes-fastpath"


def test_interactive_teaching(tmp_path, monkeypatch, capsys):
    def enter(*answers):
        it = iter(answers)
        monkeypatch.setattr("builtins.input", lambda _: next(it))
        return invoke(tmp_path, "teach")

    assert enter("de", "Was fehlt uns noch?", "4", "n") == 2
    assert enter("de", "Was fehlt uns noch?", "5", "y", "n") == 1
    assert not Store(data(tmp_path)).draft().token
    assert enter("de", "Was fehlt uns noch?", "5", "j", "j") == 0
    assert "Private read" in capsys.readouterr().out
    assert invoke(tmp_path, "test", "Was fehlt uns noch?") == 0
    assert invoke(tmp_path, "test", "Was fehlt uns noch?", "--active") == 1
    assert invoke(tmp_path, "test", "Was fehlt uns nicht mehr?") == 1
    assert enter("en", "Pantry check for milk", "6", "pantry check for {product}", "y", "yes") == 0
    assert invoke(tmp_path, "test", "pantry check for green tea") == 0
    assert invoke(tmp_path, "test", "pantry check for tea and coffee") == 1
    assert invoke(tmp_path, "test", "pantry check for tea and coffee", "--voice") == 1
    assert invoke(tmp_path, "activate", "--expect", "old") == 2
    assert invoke(tmp_path, "activate") == 0
    assert invoke(tmp_path, "test", "Was fehlt uns noch?", "--active") == 0


def test_disable_diff_last_rule_and_recovery(tmp_path, capsys):
    def cli(*args):
        assert invoke(tmp_path, *args) == 0
        return capsys.readouterr().out

    def add():
        cli(
            "teach",
            "--language",
            "en",
            "--intent",
            "clock.time",
            "--sentence",
            "meridian check",
            "--save",
        )
        return json.loads(cli("pack", "show", "personal-en"))["rules"][0]["id"]

    rid = add()
    cli("rule", "edit", rid, "--sentence", "meridian reading")
    cli("activate")
    cli("pack", "disable", "personal-en")
    cli("rule", "disable", "en.time-now")
    diff = json.loads(cli("diff"))
    assert diff["packs_disabled"] == ["personal-en"] and diff["rules_disabled"] == ["en.time-now"]
    cli("rule", "remove", rid)
    assert add() != rid
    store = Store(data(tmp_path))
    with closing(sqlite3.connect(store.root / "state.sqlite")) as db, db:
        db.execute("UPDATE draft SET body=x'FF'")
    assert invoke(tmp_path, "draft", "discard") == 2
    cli("draft", "discard", "--damaged")
    cli("rollback")
    assert store.active().base == "defaults"


def test_upgrade_reapproval(tmp_path, monkeypatch):
    assert invoke(tmp_path, "rule", "disable", "en.time-now") == 0
    assert invoke(tmp_path, "activate") == 0
    changed = tuple(b" " + raw for raw in grammar.builtin_bytes())
    monkeypatch.setattr(grammar, "builtin_bytes", lambda: changed)
    with pytest.raises(ValueError, match="resources changed"):
        load(data(tmp_path))
    assert invoke(tmp_path, "draft", "refresh") == 0
    assert invoke(tmp_path, "validate") == 0
    assert invoke(tmp_path, "activate") == 0
    assert "en.time-now" in load(data(tmp_path)).disabled


@pytest.mark.skipif(sys.platform != "win32", reason="Windows ACLs")
def test_windows_acl_tamper(tmp_path):
    store = Store(tmp_path)
    store.save(store.draft())
    file = store.root / "state.sqlite"
    tool = Path(os.environ["SystemRoot"]) / "System32/icacls.exe"
    subprocess.run([tool, file, "/grant", "*S-1-1-0:R"], check=True, capture_output=True)  # noqa: S603 - private disposable test db only
    with pytest.raises(ValueError, match="Windows"):
        store.active()
