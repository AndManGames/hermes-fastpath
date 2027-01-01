"""Exercise the unpacked release entry point, including an optional published upgrade fixture."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import install

ROOT = Path(__file__).absolute().parents[1]
CONFIG = b"""plugins:
  entries:
    hermes-fastpath:
      settings:
        options:
          senders: [fixture]
          list_id: 2
          writes: false
"""


def run(home, *args, status=0):
    p = subprocess.run(  # noqa: S603 - fixed release entry point and synthetic arguments
        [sys.executable, "-X", "utf8", "-IB", ROOT / "install.py", "--profile", home, *args],
        cwd=home,
        capture_output=True,
        encoding="utf-8",
        timeout=30,
    )
    assert p.returncode == status, (p.stdout, p.stderr)
    assert "synthetic-private" not in p.stderr + p.stdout
    return p


def profile(home):
    home.mkdir(mode=0o700)
    (home / "config.yaml").write_bytes(CONFIG)
    (home / ".env").write_bytes(b"synthetic-private")
    data = home / "plugin-data" / install.NAME
    data.mkdir(parents=True)
    (data / "writes.sqlite").write_bytes(b"pending fence")
    return data


def test_first_install_and_profile_lock(tmp_path):
    home = tmp_path / "private profile"
    data = profile(home)
    run(home, "install", status=2)
    run(home, "--stopped", "install")
    run(home, "--stopped", "install", status=2)
    assert json.loads(run(home, "verify").stdout)["read_only"]
    assert install.VERSION in run(home, "cli", "--version").stdout
    run(home, "cli", "--profile", tmp_path, "status", status=2)
    run(home, "cli", "--writes", "true", status=2)
    run(home, "cli", "pack", "import", ROOT / "examples/pantry.json")
    run(home, "cli", "activate")
    answer = run(home, "cli", "test", "--active", "Pantry count for rice")
    assert str(home) in answer.stderr and json.loads(answer.stdout)["intent"] == "grocy.stock"
    package = home / "plugins" / install.NAME
    assert not (package / "fastpath/journal.py").exists()
    extra = package / "stale.py"
    extra.touch()
    run(home, "verify", status=2)
    extra.unlink()
    run(home, "--stopped", "remove")
    assert not package.exists()
    run(home, "--stopped", "install")
    assert "pantry" in json.loads(run(home, "verify").stdout)["packs"]
    assert (data / "writes.sqlite").read_bytes() == b"pending fence"
    assert (home / "config.yaml").read_bytes() == CONFIG
    assert (home / ".env").read_bytes() == b"synthetic-private"


@pytest.mark.parametrize("value", [b"true", b"1", b"false\n          writes: true", b"${DANGER}"])
def test_refuse_unsafe_settings(tmp_path, value):
    profile(tmp_path / "profile")
    home = tmp_path / "profile"
    (home / "config.yaml").write_bytes(
        CONFIG.replace(b"false", value) + b"private: synthetic-private\n"
    )
    run(home, "--stopped", "install", status=2)
    assert not (home / "plugins").exists()


def test_interrupted_switch_recovers(tmp_path, monkeypatch):
    home = tmp_path / "profile"
    profile(home)
    dest = home / "plugins" / install.NAME
    shutil.copytree(install.SOURCE, dest)
    old = Path.rename
    monkeypatch.setattr(install, "ALPHA4", install.CURRENT)

    def fail_stage(path, target):
        if path.parent.name.startswith("fastpath-stage-"):
            raise OSError("synthetic move failure")
        return old(path, target)

    monkeypatch.setattr(Path, "rename", fail_stage)
    with pytest.raises(OSError, match="synthetic move"):
        install.run(home, "upgrade", [])
    install.package(dest, install.CURRENT)


@pytest.mark.parametrize(
    "option", ["writer_actions: []", "gadget_local_grocy: false", "intents: [grocy.contains]"]
)
def test_refuse_new_settings_on_restore(tmp_path, option):
    home = tmp_path / "profile"
    profile(home)
    run(home, "--stopped", "install")
    (home / "config.yaml").write_bytes(CONFIG + b"          " + option.encode() + b"\n")
    assert "Alpha.4-compatible" in run(home, "--stopped", "restore", status=2).stderr
    install.package(home / "plugins" / install.NAME, install.CURRENT)


def test_alpha4_rehearsal(tmp_path):
    legacy = os.environ.get("FASTPATH_ALPHA4")
    if not legacy:
        pytest.skip("published Alpha.4 fixture not provided")
    home = tmp_path / "profile"
    data = profile(home)
    dest = home / "plugins" / install.NAME
    shutil.copytree(legacy, dest)
    config = home / "config.yaml"
    config.write_bytes(CONFIG.replace(b"false", b"true"))
    run(home, "--stopped", "upgrade", status=2)
    install.package(dest, install.ALPHA4)
    config.write_bytes(CONFIG)
    run(home, "--stopped", "upgrade")
    run(home, "cli", "pack", "import", ROOT / "examples/pantry.json")
    run(home, "cli", "activate")
    selected = json.loads(run(home, "verify").stdout)["active_revision"]
    assert "select defaults" in run(home, "--stopped", "restore", status=2).stderr
    run(home, "cli", "rollback", "defaults")
    db = data / "commands-v1/state.sqlite"
    before = hashlib.sha256(db.read_bytes()).digest()
    config.write_bytes(CONFIG.replace(b"false", b"true"))
    run(home, "--stopped", "restore", status=2)
    install.package(dest, install.CURRENT)
    config.write_bytes(CONFIG)
    run(home, "--stopped", "restore")
    install.package(dest, install.ALPHA4)
    run(home, "--stopped", "upgrade")
    assert hashlib.sha256(db.read_bytes()).digest() == before
    run(home, "cli", "rollback", selected)
    assert json.loads(run(home, "verify").stdout)["active_revision"] == selected
    assert (
        config.read_bytes() == CONFIG and (data / "writes.sqlite").read_bytes() == b"pending fence"
    )
    assert (home / ".env").read_bytes() == b"synthetic-private"
