"""The local management CLI uses the runtime recognizer and never invokes handlers."""

import builtins
import json
import os
from pathlib import Path

from fastpath.cli import main
from fastpath.storage import Store


def invoke(profile: Path, *args: str) -> int:
    return main(["--profile", str(profile), *args])


def test_inspection_and_teaching_round_trip_with_punctuation(tmp_path, monkeypatch, capsys):
    profile = tmp_path / "profile"
    profile.mkdir()
    assert invoke(profile, "intent", "list") == 0
    assert "grocy.list" in capsys.readouterr().out
    answers = iter(["y"])
    monkeypatch.setattr(builtins, "input", lambda _: next(answers))
    assert (
        invoke(
            profile,
            "teach",
            "--language",
            "en",
            "--intent",
            "grocy.list",
            "--pack",
            "home",
            "--id",
            "home.shopping-need",
            "--sentence",
            "Please retrieve our household shopping basket list?",
            "--accept-private-read-risk",
            "--save",
        )
        == 0
    )
    output = capsys.readouterr().out
    assert "draft only" in output
    assert invoke(profile, "validate") == 0
    assert json.loads(capsys.readouterr().out)["valid"] is True
    assert invoke(profile, "test", "What do we still need to buy?") == 0
    result = json.loads(capsys.readouterr().out)
    assert result["intent"] == "grocy.list"
    assert result["authorization"].startswith("not evaluated")
    assert "no action" in result["execution"]


def test_typed_slot_preview_and_voice_use_same_engine(tmp_path, capsys):
    profile = tmp_path / "profile"
    profile.mkdir()
    assert invoke(profile, "pack", "init", "--id", "stock", "--language", "en") == 0
    capsys.readouterr()
    assert (
        invoke(
            profile,
            "rule",
            "add",
            "--pack",
            "stock",
            "--language",
            "en",
            "--intent",
            "grocy.stock",
            "--id",
            "stock.quantity",
            "--sentence",
            "Could you check quantity on hand for {product}?",
        )
        == 0
    )
    capsys.readouterr()
    assert invoke(profile, "test", "Could you check quantity on hand for milk?") == 0
    text = json.loads(capsys.readouterr().out)
    assert text["slots"]["product_surface"] == "milk"
    assert text["slots"]["resolution"] == "not attempted"
    assert invoke(profile, "test", "Could you check quantity on hand for milk?", "--voice") == 0
    voice = json.loads(capsys.readouterr().out)
    assert voice["intent"] == "grocy.stock" and voice["recognition"] == "exact"


def test_calculator_expression_template_is_previewed_not_evaluated(tmp_path, capsys):
    profile = tmp_path / "profile"
    profile.mkdir()
    assert invoke(profile, "pack", "init", "--id", "calc", "--language", "en") == 0
    capsys.readouterr()
    assert (
        invoke(
            profile,
            "rule",
            "add",
            "--pack",
            "calc",
            "--intent",
            "calculator.calculate",
            "--sentence",
            "I am wondering about {expression}",
        )
        == 0
    )
    capsys.readouterr()
    assert invoke(profile, "test", "I am wondering about 8 times 4") == 0
    result = json.loads(capsys.readouterr().out)
    assert result["intent"] == "calculator.calculate"
    assert result["slots"] == {"left": "8", "operator": "*", "right": "4"}
    assert "no action" in result["execution"]


def test_conflicts_disable_builtin_and_rule_and_pack_lifecycle(tmp_path, capsys):
    profile = tmp_path / "profile"
    profile.mkdir()
    assert invoke(profile, "pack", "init", "--id", "first", "--language", "en") == 0
    capsys.readouterr()
    assert (
        invoke(
            profile,
            "rule",
            "add",
            "--pack",
            "first",
            "--intent",
            "clock.time",
            "--sentence",
            "what time is it",
        )
        == 2
    )
    assert "collision" in capsys.readouterr().err
    assert (
        invoke(
            profile,
            "rule",
            "add",
            "--pack",
            "first",
            "--id",
            "first.rule-1",
            "--intent",
            "clock.time",
            "--sentence",
            "could you give me an accurate clock reading",
        )
        == 0
    )
    capsys.readouterr()
    assert invoke(profile, "rule", "disable", "first.rule-1") == 0
    capsys.readouterr()
    assert invoke(profile, "rule", "enable", "first.rule-1") == 0
    capsys.readouterr()
    assert invoke(profile, "pack", "remove", "first") == 0
    capsys.readouterr()
    assert invoke(profile, "pack", "disable", "en") == 0
    capsys.readouterr()
    assert invoke(profile, "rule", "disable", "en.time-now") == 0
    capsys.readouterr()
    assert invoke(profile, "rule", "enable", "en.time-now") == 0
    capsys.readouterr()
    assert invoke(profile, "pack", "enable", "en") == 0
    capsys.readouterr()
    assert invoke(profile, "validate") == 0


def test_explicit_activation_persistence_and_rollback(tmp_path, capsys):
    profile = tmp_path / "profile"
    profile.mkdir()
    assert invoke(profile, "pack", "init", "--id", "home", "--language", "en") == 0
    capsys.readouterr()
    assert (
        invoke(
            profile,
            "rule",
            "add",
            "--pack",
            "home",
            "--id",
            "home.rule-1",
            "--intent",
            "grocy.list",
            "--sentence",
            "please list the items pending for our next grocery visit",
        )
        == 0
    )
    capsys.readouterr()
    assert invoke(profile, "validate") == 0
    capsys.readouterr()
    assert invoke(profile, "activate") == 0
    assert "do not change" in capsys.readouterr().out
    store = Store(profile / "plugin-data" / "hermes-fastpath")
    activated = store.active().base
    assert invoke(profile, "revision", "list") == 0
    assert activated in capsys.readouterr().out
    assert invoke(profile, "rule", "disable", "home.rule-1") == 0
    capsys.readouterr()
    assert invoke(profile, "rollback", "defaults") == 2
    assert "draft" in capsys.readouterr().err
    assert store.active().base == activated
    assert invoke(profile, "draft", "discard") == 0
    capsys.readouterr()
    assert invoke(profile, "rollback", "defaults") == 0
    capsys.readouterr()
    assert store.active().base == "defaults"


def test_explicit_target_rollback_does_not_read_corrupt_active(tmp_path, monkeypatch, capsys):
    profile = tmp_path / "profile"
    profile.mkdir()

    class RecoveryStore:
        def __init__(self, _):
            pass

        def rollback(self, revision):
            assert revision == "known-good"
            return revision

    monkeypatch.setattr("fastpath.cli.Store", RecoveryStore)
    assert invoke(profile, "rollback", "known-good") == 0
    assert "known-good" in capsys.readouterr().out


def test_export_exclusive_and_import_validated(tmp_path, capsys):
    profile = tmp_path / "profile"
    profile.mkdir()
    assert invoke(profile, "pack", "init", "--id", "home", "--language", "de") == 0
    capsys.readouterr()
    assert (
        invoke(
            profile,
            "rule",
            "add",
            "--pack",
            "home",
            "--intent",
            "clock.time",
            "--sentence",
            "Wie spät ist es\\x00 gerade?",
        )
        == 2
    )
    capsys.readouterr()
    assert (
        invoke(
            profile,
            "rule",
            "add",
            "--pack",
            "home",
            "--intent",
            "clock.time",
            "--sentence",
            "Bitte gib mir die gegenwärtige Uhrzeit an?",
        )
        == 0
    )
    capsys.readouterr()
    target = tmp_path / "pack.json"
    assert invoke(profile, "pack", "export", "home", str(target)) == 0
    if os.name != "nt":
        assert target.stat().st_mode & 0o777 == 0o600
    assert invoke(profile, "pack", "export", "home", str(target)) == 2
    capsys.readouterr()
    other = tmp_path / "other"
    other.mkdir()
    assert invoke(other, "pack", "import", str(target)) == 0
    assert "draft only" in capsys.readouterr().out
    assert invoke(other, "validate") == 0


def test_profile_and_private_input_failures(tmp_path, capsys):
    assert main(["--profile", str(tmp_path / "missing"), "status"]) == 2
    assert "existing directory" in capsys.readouterr().err
    profile = tmp_path / "profile"
    profile.mkdir()
    assert invoke(profile, "test") == 2
    assert "sentence or --stdin" in capsys.readouterr().err
