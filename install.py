"""Offline package switch and CLI launcher. Run from a verified archive with python -IB.

Never edits settings, credentials or profile data. Requires exclusive maintenance
for package changes. Only the two reviewed trees are eligible for replacement.
"""

import argparse
import hashlib
import os
import sys
import tempfile
from pathlib import Path

NAME = "hermes-fastpath"
VERSION = "0.1.0-alpha.5"
SOURCE = Path(__file__).absolute().parent / "plugin" / NAME
ALPHA4 = "79aff018ba4b5406ad2c102bf9335088892605104c93d5fea8ac7644a08ca580"
CURRENT = "f74bd4c8cd9d956555fe67188b874a194182ed4873c3ce068f20c90e1e04a884"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def package(root, expected, target=None):
    """Use POSIX component ordering even on Windows, and never restore bytecode."""
    from fastpath.storage import check_path

    require(check_path(root).is_dir(), "package directory missing")
    result = hashlib.sha256()
    for path in sorted(root.rglob("*"), key=lambda p: p.relative_to(root).parts):
        check_path(path)
        rel = path.relative_to(root)
        if path.is_dir():
            continue
        if "__pycache__" in rel.parts and path.suffix == ".pyc":
            continue
        require(path.stat().st_size <= 1024 * 1024, "unexpected package member")
        data = path.read_bytes()
        result.update(rel.as_posix().encode() + b"\0" + hashlib.sha256(data).digest())
        if target:
            out = target / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            with out.open("xb") as stream:
                stream.write(data)
    require(result.hexdigest() == expected, "unexpected package digest; no overlay allowed")


def options(config):
    # Use the Hermes environment's existing PyYAML. Never dump errors or raw settings.
    import yaml
    from fastpath.config import Settings

    class Unique(yaml.SafeLoader):
        def construct_mapping(self, node, deep=False):
            mapping = super().construct_mapping(node, deep)
            require(len(mapping) == len(node.value), "duplicate settings")
            return mapping

    try:
        doc = yaml.load(config.read_bytes(), Loader=Unique)  # noqa: S506 - SafeLoader subclass
        raw = (
            doc.get("plugins", {})
            .get("entries", {})
            .get(NAME, {})
            .get("settings", {})
            .get("options", {})
        )
        Settings.parse(raw)
    except Exception:
        raise ValueError(
            "review config syntax, permissions and options; writes must be false"
        ) from None
    return raw


def run(home, action, args):
    from fastpath.cli import main as cli
    from fastpath.storage import Store, check_path, load

    require(home.is_absolute(), "use an absolute profile path from hermes config path")
    home = check_path(home)
    config = check_path(home / "config.yaml")
    require(config.is_file(), "not a configured Hermes profile")
    plugins = check_path(home / "plugins")
    dest = check_path(plugins / NAME)
    for folder in (home, plugins):
        if os.name == "posix" and folder.exists():
            info = folder.stat()
            require(
                info.st_uid == os.getuid() and not info.st_mode & 0o022,
                "unsafe profile owner or permissions",
            )
    print(f"Hermes FastPath {VERSION} | profile: {home}", file=sys.stderr, flush=True)
    package(SOURCE, CURRENT)
    if action == "cli":
        package(dest, CURRENT)
        require(not any(a.split("=", 1)[0] == "--profile" for a in args), "duplicate profile")
        return cli(["--profile", str(home), *args])
    if action == "verify":
        package(dest, CURRENT)
        return cli(["--profile", str(home), "doctor"])
    if action != "install":
        package(dest, ALPHA4 if action == "upgrade" else CURRENT)
    else:
        require(not dest.exists(), "already installed")
    saved = check_path(home / "fastpath-alpha4-backup")
    source, digest = SOURCE, CURRENT
    if action != "remove":
        raw = options(config)
        data = home / "plugin-data" / NAME
        if action in ("upgrade", "restore"):
            require(
                raw.get("writes") is False
                and not {"writer_actions", "gadget_local_grocy"}.intersection(raw)
                and not {"grocy.contains", "grocy.purchase", "grocy.consume"}.intersection(
                    raw.get("intents", [])
                ),
                "require explicit writes: false and Alpha.4-compatible settings",
            )
            store = Store(data)
            require(
                store.active().base == "defaults" and not store.draft().token,
                "finish drafts and select defaults before switching language resources",
            )
        if action == "restore":
            source, digest = saved, ALPHA4
        else:
            load(data)
            Store(data).draft().compile()
    if action == "upgrade" and saved.exists():
        package(saved, ALPHA4)
    plugins.mkdir(mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="fastpath-stage-", dir=home) as stage:
        incoming = Path(stage) / NAME
        if action != "remove":
            incoming.mkdir(mode=0o700)
            package(source, digest, incoming)
            package(incoming, digest)
        previous = None
        if dest.exists():
            if action == "upgrade" and not saved.exists():
                previous = saved
            else:
                previous = Path(tempfile.mkdtemp(prefix="fastpath-retired-", dir=home)) / NAME
            print(f"Retaining previous package: {previous}", file=sys.stderr, flush=True)
            dest.rename(previous)
        if action != "remove":
            try:
                incoming.rename(dest)
            except BaseException:
                if previous is not None and not dest.exists():
                    previous.rename(dest)
                raise
    print(f"{action} complete. Configuration and data retained. No service changes.")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument(
        "--stopped", action="store_true", help="confirm all profile users are stopped and backed up"
    )
    parser.add_argument(
        "action", choices=("install", "upgrade", "verify", "cli", "restore", "remove")
    )
    parser.add_argument("args", nargs=argparse.REMAINDER)
    ns = parser.parse_args()
    if ns.action not in ("cli", "verify") and not ns.stopped:
        parser.error("drain and stop Hermes, verify your private backup, then supply --stopped")
    if ns.action != "cli" and ns.args:
        parser.error("unexpected arguments")
    if sys.argv.count("--profile") + sum(a.startswith("--profile=") for a in sys.argv) != 1:
        parser.error("supply exactly one --profile")
    if not (3, 11) <= sys.version_info[:2] < (3, 15):
        parser.error("Python 3.11–3.14 required")
    sys.path.insert(0, str(SOURCE))
    try:
        return run(ns.profile, ns.action, ns.args)
    except (OSError, ImportError, ValueError) as exc:
        print(
            f"Stopped: {exc if isinstance(exc, ValueError) else type(exc).__name__}",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
