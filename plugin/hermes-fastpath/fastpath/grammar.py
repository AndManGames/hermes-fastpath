"""Compile local read resources. No callbacks, permissions or entity dictionaries."""

import hashlib
import itertools
import json
import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Never

MAX_BYTES = 128 * 1024
MAX_FRAMES = 4096
CLOCK = frozenset({"clock.time", "clock.date", "clock.weekday"})
PRODUCT_READS = frozenset({"grocy.stock", "grocy.contains"})
READS = CLOCK | PRODUCT_READS | {"grocy.list", "calculator.calculate"}
_ID = re.compile(r"[a-z][a-z0-9_-]*(?:\.[a-z][a-z0-9_-]*)*")
_WORD = re.compile(r"[a-z0-9äöü]+(?:['-][a-z0-9äöü]+)*")
WRITE_VERBS = frozenset("setz setze schreib schreibe entferne streich streiche add remove".split())


@dataclass(frozen=True, slots=True)
class Rule:
    id: str
    language: str
    intent: str
    mode: str
    builtin: bool


@dataclass(frozen=True, slots=True)
class Frame:
    rule: Rule
    prefix: tuple[str, ...]
    suffix: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Snapshot:
    revision: str
    count: int
    literals: Mapping[str, tuple[Rule, ...]]
    frames: Mapping[str, tuple[Frame, ...]]
    disabled: frozenset[str]


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def _invalid_number(_: str) -> Never:
    raise ValueError("only integer versions allowed")


def parse_pack(data: bytes, *, empty: bool = False) -> dict[str, object]:
    if type(data) is not bytes or not 0 < len(data) <= MAX_BYTES:
        raise ValueError("expected 1..131072 UTF-8 bytes")
    depth = 0
    quoted = escaped = False
    source = data.decode("utf-8")
    for c in source:
        if escaped:
            escaped = False
        elif quoted and c == "\\":
            escaped = True
        elif c == '"':
            quoted = not quoted
        elif not quoted:
            depth += int(c in "[{") - int(c in "]}")
            if not 0 <= depth <= 8:
                raise ValueError("JSON depth")
    pack = json.loads(
        source,
        object_pairs_hook=_unique,
        parse_float=_invalid_number,
        parse_constant=_invalid_number,
    )
    if not isinstance(pack, dict) or pack.keys() - {"author", "license"} != {
        "schema",
        "revision",
        "id",
        "language",
        "rules",
    }:
        raise ValueError("expected schema, revision, id, language and rules")
    for field in ("author", "license"):
        value = pack.get(field, "unspecified")
        if not isinstance(value, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9 ._+-]{0,79}", value
        ):
            raise ValueError(f"invalid {field}")
    if type(pack["schema"]) is not int or pack["schema"] != 1:
        raise ValueError("unsupported schema")
    if type(pack["revision"]) is not int or not 1 <= pack["revision"] <= 2**31 - 1:
        raise ValueError("invalid revision")
    if pack["language"] not in ("de", "en"):
        raise ValueError("unsupported language")
    if not isinstance(pack["rules"], list) or not int(not empty) <= len(pack["rules"]) <= 256:
        raise ValueError("expected 1..256 rules")
    return pack


def _identifier(value: object) -> str:
    if not isinstance(value, str) or len(value) > 80 or not _ID.fullmatch(value):
        raise ValueError("invalid identifier")
    return value


def _literal(span: str) -> str:
    if not all(_WORD.fullmatch(word) for word in span.split(" ")):
        raise ValueError("expected literal words")
    return span


def _expand(sentence: object, intent: str, remaining: int) -> Iterator[str]:
    if not isinstance(sentence, str) or not 1 <= len(sentence) <= 256 or not sentence.isprintable():
        raise ValueError("invalid sentence length or characters")
    source = unicodedata.normalize("NFC", sentence).casefold().replace("’", "'")
    choices: list[list[str]] = []
    size = 1
    while source:
        if source[0] in "[(":
            optional = source[0] == "["
            end = source.find("]" if optional else ")")
            if end < 0:
                raise ValueError("unclosed group")
            body, source = source[1:end], source[end + 1 :]
            parts = ["", _literal(body)] if optional else [_literal(p) for p in body.split("|")]
            if not 2 <= len(parts) <= 8 or len(set(parts)) != len(parts):
                raise ValueError("expected 2..8 distinct choices")
        else:
            word = source.partition(" ")[0]
            source = source[len(word) :]
            parts = [word if word in ("{product}", "{expression}") else _literal(word)]
        if source:
            if not source.startswith(" ") or len(source) == 1:
                raise ValueError("expected word boundary")
            source = source[1:]
        size *= len(parts)
        if size > min(64, remaining):
            raise ValueError("expansion budget exceeded")
        choices.append(parts)
    seen = set()
    for variant in itertools.product(*choices):
        text = " ".join(filter(None, variant))
        words = text.split()
        if not words or len(words) > 32 or len(text) > 256 or text in seen:
            raise ValueError("empty, duplicate or oversized expansion")
        seen.add(text)
        if words.count("{product}") != int(intent in PRODUCT_READS) or words[0] == "{product}":
            raise ValueError("product reads require one framed {product}")
        if words.count("{expression}") != int(intent == "calculator.calculate") or (
            "{expression}" in words and (len(words) < 2 or words[-1] != "{expression}")
        ):
            raise ValueError("calculator alone requires a prefix then {expression}")
        if WRITE_VERBS.intersection(words):
            raise ValueError("reserved mutation vocabulary")
        yield text


def builtin_bytes() -> tuple[bytes, ...]:
    root = Path(__file__).with_name("languages")

    def read(lang: str) -> bytes:
        with (root / f"{lang}.json").open("rb") as stream:
            return stream.read(MAX_BYTES + 1)

    return read("de"), read("en")


def compile_packs(*extra: bytes, disabled: frozenset[str] = frozenset()) -> Snapshot:
    """Compose built-ins and untrusted exact read packs, or reject the entire revision."""
    if len(extra) > 14 or not isinstance(disabled, frozenset) or len(disabled) > MAX_FRAMES:
        raise ValueError("pack or disable budget")
    literals: dict[str, list[Rule]] = defaultdict(list)
    frames: dict[str, list[Frame]] = defaultdict(list)
    definitions: dict[str, Rule] = {}
    ids: set[str] = set()
    digests: dict[str, str] = {}
    count = 0
    for index, data in enumerate((*builtin_bytes(), *extra)):
        pack = parse_pack(data)
        key = _identifier(pack["id"])
        if key in digests or "." in key or key in ("sealed", "calculator", "leading"):
            raise ValueError(f"duplicate or invalid pack {key}")
        digests[key] = hashlib.sha256(data).hexdigest()
        rules, lang = pack["rules"], pack["language"]
        assert isinstance(rules, list) and isinstance(lang, str)
        for number, item in enumerate(rules, 1):
            if not isinstance(item, dict) or not {"id", "intent", "sentence"} <= item.keys() <= {
                "id",
                "intent",
                "sentence",
                "mode",
            }:
                raise ValueError(f"{key} rule {number}: invalid fields")
            rid = _identifier(item["id"])
            if not rid.startswith(key + ".") or rid in ids:
                raise ValueError(f"{rid}: duplicate or outside pack")
            ids.add(rid)
            intent = _identifier(item["intent"])
            mode = item.get("mode", "exact")
            if intent not in READS or mode not in ("exact", "voice", "opt_in"):
                raise ValueError(f"{rid}: unsupported read or mode")
            if mode != "exact" and (
                index >= 2 or intent in PRODUCT_READS or intent == "calculator.calculate"
            ):
                raise ValueError(f"{rid}: voice requires reviewed built-in")
            rule = Rule(rid, lang, intent, mode, index < 2)
            try:
                variants = tuple(_expand(item["sentence"], intent, MAX_FRAMES - count))
            except ValueError as exc:
                raise ValueError(f"{rid}: {exc}") from exc
            count += len(variants)
            for text in variants:
                other = definitions.get(text)
                if other:
                    raise ValueError(f"collision: {other.id} and {rid}")
                definitions[text] = rule
                if intent in PRODUCT_READS or intent == "calculator.calculate":
                    words = tuple(text.split())
                    pos = words.index("{product}" if intent in PRODUCT_READS else "{expression}")
                    frames[words[0]].append(Frame(rule, words[:pos], words[pos + 1 :]))
                else:
                    literals[text].append(rule)
    if not disabled <= ids:
        raise ValueError("unknown disabled rule")
    revision = hashlib.sha256(
        json.dumps([sorted(digests.items()), sorted(disabled)]).encode()
    ).hexdigest()
    return Snapshot(
        revision,
        count,
        MappingProxyType({k: tuple(v) for k, v in literals.items()}),
        MappingProxyType(
            {
                k: tuple(sorted(v, key=lambda f: (f.rule.id, f.prefix, f.suffix)))
                for k, v in frames.items()
            }
        ),
        disabled,
    )
