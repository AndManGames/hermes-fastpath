"""Manage local language revisions. No gateway, grants, product resolution or execution."""

import argparse
import getpass
import hashlib
import json
import os
import secrets
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .grammar import (
    MAX_BYTES,
    MAX_FRAMES,
    PRODUCT_READS,
    READS,
    Snapshot,
    builtin_bytes,
    parse_pack,
)
from .privacy import private
from .recognition import Arithmetic, Product, recognize
from .storage import State, Store, check_path, encode, read_local

DESCRIPTIONS = {
    "clock.time": "Current local time",
    "clock.date": "Current local date",
    "clock.weekday": "Current weekday",
    "calculator.calculate": "Two operands, one operation: quick maths {expression}",
    "grocy.list": "Shopping list (private)",
    "grocy.stock": "One current quantity (private): pantry count for {product}",
    "grocy.contains": "Open shopping item (private): is {product} on the shopping list?",
}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m fastpath", description=__doc__, allow_abbrev=False
    )
    parser.add_argument("--profile", required=True, type=Path, help="existing private Hermes home")
    parser.add_argument(
        "--version", action="version", version=f"Hermes FastPath {__version__} read-only"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    for key, help_text in {
        "status": "show selected resources and limits",
        "doctor": "check selected resources and draft",
        "validate": "preflight draft for activation",
        "diff": "review personal edits and masks",
    }.items():
        commands.add_parser(key, help=help_text)
    for key in ("test", "explain"):
        item = commands.add_parser(key, help="preview one whole sentence without execution")
        item.add_argument("sentence", nargs="?")
        item.add_argument("--stdin", action="store_true", help="prompt instead of shell history")
        item.add_argument("--voice", action="store_true", help="simulate the Hermes audio envelope")
        item.add_argument(
            "--active", action="store_true", help="preview selected disk revision instead of draft"
        )
    activate = commands.add_parser(
        "activate", help="select draft for next Hermes activation", allow_abbrev=False
    )
    activate.add_argument("--expect", help="require this reviewed draft token")
    commands.add_parser("rollback", help="select previous or named revision").add_argument(
        "revision", nargs="?"
    )
    for group, actions in {
        "intent": "list show",
        "revision": "list show",
        "draft": "show discard refresh",
        "pack": "list show init import export enable disable remove",
        "rule": "list add edit enable disable remove",
    }.items():
        sub = commands.add_parser(group, help=f"{group}: {actions}").add_subparsers(
            dest="op", required=True
        )
        for action in actions.split():
            child = sub.add_parser(action, allow_abbrev=False)
            if action in ("edit", "enable", "disable", "remove", "export") or (
                action == "show" and group != "draft"
            ):
                child.add_argument("id")
            if action == "discard":
                child.add_argument(
                    "--damaged", action="store_true", help="explicitly drop an unreadable draft"
                )
            if action == "import":
                child.add_argument("file", type=Path)
            if action == "export":
                child.add_argument(
                    "file", type=Path, nargs="?", help="new .json file; default UTF-8 stdout"
                )
            if action == "init":
                child.add_argument("--id", required=True)
                child.add_argument("--language", required=True, choices=("de", "en"))
            if action in ("add", "edit"):
                child.add_argument("--pack", required=action == "add")
                if action == "add":
                    child.add_argument("--id")
                child.add_argument("--language", choices=("de", "en"))
                child.add_argument("--intent", choices=sorted(READS), required=action == "add")
                child.add_argument(
                    "--sentence", required=True, help="literal or bounded sentence template"
                )
    teach = commands.add_parser(
        "teach", help="explicitly teach one read; never auto-activate", allow_abbrev=False
    )
    teach.add_argument("--language", choices=("de", "en"))
    teach.add_argument("--sentence")
    teach.add_argument("--intent", choices=sorted(READS))
    teach.add_argument("--pack", help="default: personal-de or personal-en")
    teach.add_argument("--id")
    teach.add_argument("--accept-private-read-risk", action="store_true")
    teach.add_argument(
        "--save", action="store_true", help="explicitly save as draft without confirmation"
    )
    return parser


def _print(**data: object) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True))


def _preview(snapshot: Snapshot, text: str, voice: bool) -> int:
    message = f'"{text}"\n[User sent audio: preview.wav]' if voice else text
    decision = recognize(message, snapshot)
    data: dict[str, object] = dict(
        status=decision.status,
        reason=decision.reason,
        resource_revision=snapshot.revision,
        authorization="not evaluated: no live policy or admission context",
        execution="preview only: no action or network access",
    )
    if c := decision.candidate:
        if c.intent.name not in READS:
            _print(status="BLOCKED", reason="read-only refusal", execution="no action")
            return 1
        slots: dict[str, str] = {}
        if isinstance(c.slots, Product):
            slots = dict(product_surface=c.slots.surface, resolution="not attempted")
        if isinstance(c.slots, Arithmetic):
            slots = dict(
                left=str(c.slots.left), operator=c.slots.operator, right=str(c.slots.right)
            )
        data.update(
            intent=c.intent.name,
            language=c.intent.language,
            rule_ids=c.rule_ids,
            source_packs=sorted({rid.partition(".")[0] for rid in c.rule_ids}),
            recognition=("voice-only/repaired" if c.audio else "reviewed punctuation")
            if c.repairs
            else "exact",
            repairs=c.repairs,
            slots=slots,
        )
    _print(**data)
    return 0 if decision.candidate else 1


def _packs(state: State) -> dict[str, dict[str, Any]]:
    result = state.packs.copy()
    for raw in builtin_bytes():
        pack = parse_pack(raw)
        result[str(pack["id"])] = pack
    return result


def _rules(state: State) -> dict[str, tuple[str, str, str, str]]:
    return {
        r["id"]: (p["language"], r["intent"], r.get("mode", "exact"), r["sentence"])
        for p in _packs(state).values()
        for r in p["rules"]
    }


def _pack(key: str, language: str) -> dict[str, Any]:
    return dict(schema=1, id=key, language=language, revision=1, rules=[])


def _sentence(value: str) -> str:
    return " ".join(value.split()).removesuffix("?").removesuffix(".").removesuffix("!").strip()


def _append(pack: dict[str, Any], rid: str | None, intent: str, sentence: str) -> str:
    rid = rid or f"{pack['id']}.r{secrets.token_hex(8)}"
    if pack["rules"]:
        pack["revision"] += 1
    pack["rules"].append(dict(id=rid, intent=intent, sentence=sentence))
    return rid


def _yes(prompt: str) -> bool:
    return input(prompt + " [y/N] ").strip().casefold() in ("y", "yes", "j", "ja")


def _teach(args: argparse.Namespace, store: Store, state: State) -> int:
    lang = args.language or input("Language [de/en]: ").strip().lower()
    if lang not in ("de", "en"):
        raise ValueError("choose de or en")
    sentence = _sentence(args.sentence or input("Enter a sentence or template: "))
    intent = args.intent
    if not intent:
        for n, (name, desc) in enumerate(DESCRIPTIONS.items(), 1):
            print(f"{n}. {name}: {desc}")
        choice = input("Select a read intent: ").strip()
        intent = dict(enumerate(DESCRIPTIONS, 1)).get(int(choice)) if choice.isdecimal() else choice
    if intent not in READS:
        raise ValueError("select one existing read intent")
    slot = "{product}" if intent in PRODUCT_READS else None
    if intent == "calculator.calculate":
        slot = "{expression}"
    if slot and slot not in sentence:
        if args.sentence:
            raise ValueError(f"provide a template with {slot}")
        sentence = _sentence(input(f"Enter the template with {slot} explicitly: "))
    if intent.startswith("grocy."):
        print("Private read: this wording could disclose household data to an admitted sender.")
        if not args.accept_private_read_risk and not _yes("Continue?"):
            return 1
    key = args.pack or "personal-" + lang
    pack = state.packs.setdefault(key, _pack(key, lang))
    if pack["language"] != lang:
        raise ValueError("pack language mismatch")
    rid = _append(pack, args.id, intent, sentence)
    snap = state.compile()
    print(f"Proposed {rid}: {intent} ({lang}) — {sentence}")
    # Use a concrete compiled example even for a finite alternative/optional.
    sample = next((text for text, rules in snap.literals.items() if rules[0].id == rid), "")
    if not sample:
        frame = next(f for bucket in snap.frames.values() for f in bucket if f.rule.id == rid)
        value = (
            "2 plus 2"
            if intent == "calculator.calculate"
            else ("milk" if lang == "en" else "milch")
        )
        sample = " ".join((*frame.prefix, value, *frame.suffix))
    print("Preview:", sample)
    _preview(snap, sample, False)
    if not args.save and not _yes("Save as personal draft?"):
        return 1
    store.save(state)
    print("Saved to draft only. Check contrasts with test, then validate, diff and activate.")
    return 0


def _manage_pack(args: argparse.Namespace, state: State) -> bool:
    packs = _packs(state)
    if args.op == "list":
        rows = [
            dict(
                id=k,
                language=p["language"],
                revision=p["revision"],
                rules=len(p["rules"]),
                source="local" if k in state.packs else "built-in",
                enabled=k not in state.off,
                author=p.get("author"),
                license=p.get("license"),
                sha256=hashlib.sha256(encode(p)).hexdigest(),
            )
            for k, p in sorted(packs.items())
        ]
        print(json.dumps(rows, indent=2))
        return False
    if args.op in ("init", "import"):
        pack = (
            parse_pack(read_local(args.file))
            if args.op == "import"
            else _pack(args.id, args.language)
        )
        key = pack["id"]
        if not isinstance(key, str) or key in packs:
            raise ValueError("invalid or duplicate pack id")
        state.packs[key] = pack
        return True
    if args.id not in packs:
        raise ValueError("unknown pack")
    item = packs[args.id]
    if args.op == "show":
        _print(**item)
        return False
    if args.op in ("enable", "disable"):
        (state.off.add if args.op == "disable" else state.off.discard)(args.id)
        return True
    if args.id not in state.packs:
        raise ValueError("built-ins are not portable personal packs")
    if args.op == "remove":
        state.packs.pop(args.id)
        state.disabled.difference_update(rule["id"] for rule in item["rules"])
        state.off.discard(args.id)
        return True
    data = encode(item)
    parse_pack(data)
    if args.file is None:
        sys.stdout.buffer.write(data)
    else:
        target = check_path(args.file)
        if target.suffix.lower() != ".json":
            raise ValueError("export to a new .json file")
        with os.fdopen(
            os.open(
                target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600
            ),
            "wb",
        ) as stream:
            private(target, fresh=True)
            stream.write(data)
    return False


def _manage_rule(args: argparse.Namespace, state: State) -> bool:
    rules = _rules(state)
    if args.op == "list":
        for rid, row in sorted(rules.items()):
            disabled = rid in state.disabled or rid.partition(".")[0] in state.off
            print(rid, "disabled" if disabled else "present", *row, sep="\t")
        return False
    if args.op != "add" and args.id not in rules:
        raise ValueError("unknown rule")
    if args.op in ("disable", "enable"):
        (state.disabled.add if args.op == "disable" else state.disabled.discard)(args.id)
        return True
    key = args.pack if args.op == "add" else args.id.partition(".")[0]
    if key not in state.packs:
        raise ValueError("select a personal pack; built-ins cannot be edited")
    pack = state.packs[key]
    if args.op != "remove" and (
        (args.pack and args.pack != key) or (args.language and args.language != pack["language"])
    ):
        raise ValueError("pack and language are fixed")
    if args.op == "add":
        _append(pack, args.id, args.intent, _sentence(args.sentence))
    else:
        rule = next(r for r in pack["rules"] if r["id"] == args.id)
        pack["revision"] += 1
        if args.op == "remove":
            pack["rules"].remove(rule)
            state.disabled.discard(args.id)
            if not pack["rules"]:
                state.packs.pop(key)
                state.off.discard(key)
        else:
            if args.intent and args.intent != rule["intent"]:
                raise ValueError("edit cannot change intent")
            rule["sentence"] = _sentence(args.sentence)
    return True


def run(args: argparse.Namespace) -> int:
    profile = check_path(args.profile.expanduser())
    if not profile.is_dir():
        raise ValueError("profile must be an existing directory")
    store = Store(profile / "plugin-data" / "hermes-fastpath")
    cmd = args.command
    if cmd == "intent":
        for name in DESCRIPTIONS if args.op == "list" else [args.id]:
            if name not in DESCRIPTIONS:
                raise ValueError("unknown read intent")
            print(name, DESCRIPTIONS[name], sep="\t")
        return 0
    if cmd == "rollback":
        print(
            "Selected", store.rollback(args.revision), "on disk; approved Hermes reload required."
        )
        return 0
    if cmd == "revision":
        if args.op == "list":
            print(*store.history(), sep="\n")
        else:
            state = store.get(args.id)
            _print(
                revision=state.base,
                packs=state.packs,
                disabled_rules=sorted(state.disabled),
                disabled_packs=sorted(state.off),
                reviewed=state.reviewed,
            )
        return 0
    if cmd == "draft" and args.op == "discard":
        if args.damaged:
            store.discard_damaged()
        else:
            store.discard(store.draft().token)
        print("Draft discarded; active revision unchanged.")
        return 0
    if cmd in ("test", "explain"):
        if args.stdin and args.sentence is not None:
            raise ValueError("choose sentence or --stdin")
        text = getpass.getpass("Sentence: ") if args.stdin else args.sentence
        if not text:
            raise ValueError("provide a sentence or --stdin")
        state = store.active() if args.active else store.draft()
        return _preview(state.compile(activating=args.active), text, args.voice)
    state = store.draft()
    if cmd == "teach":
        return _teach(args, store, state)
    if cmd == "activate":
        revision = store.activate(args.expect if args.expect is not None else state.token)
        print(
            f"Activated revision {revision} on disk. Running snapshots do not change; approved Hermes reload required."
        )
    elif cmd in ("status", "doctor"):
        active = store.active()
        selected = active.compile(activating=True)
        state.compile()
        _print(
            profile=str(profile),
            version=__version__,
            read_only=True,
            active_revision=active.base,
            resource_revision=selected.revision,
            draft=state.token or "unchanged",
            schema=1,
            healthy=True,
            supported_languages=["de", "en"],
            operator_policy="not evaluated; SDK settings and admission required",
            intents=sorted(READS),
            packs=sorted(_packs(active)),
            disabled_rules=sorted(active.disabled),
            disabled_packs=sorted(active.off),
            limits=dict(
                packs=16,
                bytes=MAX_BYTES,
                rules_per_pack=256,
                variants_per_rule=64,
                expansions=MAX_FRAMES,
                frames_per_bucket=128,
                candidates=16,
            ),
            remaining=MAX_FRAMES - selected.count,
            reload="next Hermes activation",
        )
    elif cmd == "validate":
        snap = state.compile(activating=True)
        _print(
            valid=True,
            revision=snap.revision,
            draft=state.token,
            expansions=snap.count,
            rules=len(_rules(state)),
            activation="not changed",
        )
    elif cmd == "diff":
        active = store.active()
        old, new = set(_rules(active).items()), set(_rules(state).items())
        _print(
            active=active.base,
            draft=state.token,
            added=sorted(new - old),
            removed=sorted(old - new),
            rules_disabled=sorted(state.disabled - active.disabled),
            rules_unmasked=sorted(active.disabled - state.disabled),
            packs_disabled=sorted(state.off - active.off),
            packs_unmasked=sorted(active.off - state.off),
            previous_resources=active.reviewed,
            proposed_resources=state.reviewed,
        )
    elif cmd == "draft" and args.op == "show":
        _print(base=state.base, draft=state.token or "unchanged", packs=sorted(state.packs))
    else:
        if cmd == "pack" and not _manage_pack(args, state):
            return 0
        if cmd == "rule" and not _manage_rule(args, state):
            return 0
        store.save(state)
        if any(r["intent"].startswith("grocy.") for p in state.packs.values() for r in p["rules"]):
            print("Review private read routes with diff and pack show before activation.")
        print("Saved to draft only:", state.token)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return run(args)
    except (OSError, EOFError, UnicodeError, KeyboardInterrupt) as exc:
        print(
            f"fastpath: {type(exc).__name__}; check input, file access and local profile",
            file=sys.stderr,
        )
    except ValueError as exc:
        print(f"fastpath: {str(exc)[:240]}", file=sys.stderr)
    return 2
