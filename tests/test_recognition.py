"""D02 contract, contrasts and resource abuse. No host, credentials or catalog required."""

import json
from dataclasses import FrozenInstanceError
from decimal import Decimal
from itertools import product
from pathlib import Path

import pytest
from fastpath.admission import Admissions
from fastpath.application import build
from fastpath.config import Settings
from fastpath.grammar import MAX_BYTES, compile_packs, parse_pack
from fastpath.recognition import Arithmetic, Product, Status, recognize
from fastpath.records import resolve


@pytest.fixture(scope="module")
def snapshot():
    return compile_packs()


def voice(text):
    return f'"{text}"\n[User sent audio: fixture.wav]'


def pack(*sentences, key="demo", lang="en", intent="grocy.stock", **fields):
    rules = [
        dict(id=f"{key}.r{i}", sentence=s, intent=intent, **fields) for i, s in enumerate(sentences)
    ]
    return json.dumps(dict(id=key, language=lang, schema=1, revision=1, rules=rules)).encode()


def test_every_builtin_expansion_is_reachable(snapshot):
    for sentence, rules in snapshot.literals.items():
        for rule in rules:
            request = sentence if rule.mode == "exact" else voice(sentence)
            enabled = (rule.id,) if rule.mode == "opt_in" else ()
            result = recognize(request, snapshot, opt_ins=enabled)
            assert result.candidate and result.candidate.rule_ids == (rule.id,), sentence
            if rule.mode != "exact":
                assert not recognize(sentence, snapshot, opt_ins=enabled).candidate
    for frames in snapshot.frames.values():
        for frame in frames:
            sentence = " ".join((*frame.prefix, "pale green kelp", *frame.suffix))
            result = recognize(sentence, snapshot)
            assert result.candidate.intent.slots == ("pale green kelp",), sentence
            assert result.candidate.rule_ids == (frame.rule.id,)


@pytest.mark.parametrize("message", ["Wie viel Uhr haben wir?", voice("Wie viel Uhr haben wir?")])
def test_clock_not_consumed_as_product(tmp_path, message):
    assert build(Settings(integrations=("clock",)), tmp_path).route(message).startswith("Es ist")


@pytest.mark.parametrize("surface", ["Weißer\t Tee", "Su\u0308ße Äpfel", "Milch-Ersatz", "A" * 63])
@pytest.mark.parametrize("audio", [False, True])
def test_transient_original_span(snapshot, surface, audio):
    message = f"  Prüfe  bitte den Bestand von  {surface}?  "
    if audio:
        message = voice(message)
    candidate = recognize(message, snapshot).candidate
    assert isinstance(candidate.slots, Product)
    assert message[slice(*candidate.slots.span)] == surface
    assert candidate.slots.surface == candidate.intent.slots[0]
    assert candidate.audio is audio and not candidate.repairs
    assert candidate.revision == snapshot.revision


def test_decimal_and_neutral_voice(snapshot):
    result = recognize("Was ist -1,5 mal 2?", snapshot)
    assert result.candidate.slots == Arithmetic(Decimal("-1.5"), "*", Decimal(2))
    neutral = recognize(voice("3 plus 4"), snapshot, languages=("en", "de")).candidate
    assert neutral.intent.language == "en" and neutral.repairs == ("calculator.numeric",)
    assert not recognize("3 plus 4", snapshot).candidate


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "milk or tea",
        "not milk",
        "two apples",
        "1 kg flour",
        "coffee and tea",
        "a--b",
        "milk,",
        "salt 2",
        "milk today",
        "rice please",
        "a b c d e f",
        "B12",
        "a" * 64,
        "milk then remove",
        "Milch ohne Zucker",
        "keine Milch",
        "milk + tea",
        "3.5% milk",
    ],
)
def test_bad_product_is_terminal(snapshot, bad):
    msg = voice(f"check stock for {bad}")
    assert recognize(msg, snapshot).status in {Status.INVALID_SLOT, Status.BLOCKED}


@pytest.mark.parametrize(
    "bad", ["\ud800", "\uffff", "\u200b", "\u2066", "\u202e", "\x00", "\n", "\ufeff"]
)
def test_unicode_controls(snapshot, bad):
    assert recognize("what time" + bad + " is it", snapshot).status == Status.INVALID_INPUT
    assert (
        recognize(voice("what time is it").replace("fixture", bad), snapshot).status
        == Status.INVALID_INPUT
    )
    gate = Admissions(Settings())
    gate.admit("s", "gadget", "sender", "room", "m", bad)
    assert gate.take("s", "gadget", "sender", "room", bad) is None


@pytest.mark.parametrize(
    "bad",
    [
        b'{"schema":1,"schema":1}',
        b'[{"k":NaN}]',
        b'{"n":Infinity}',
        b'{"n":-Infinity}',
        b'{"n":1e1000}',
        b"\xff",
        b"[" * 9 + b"]" * 9,
        b"{" * 10000,
        b" " * (MAX_BYTES + 1),
    ],
)
def test_invalid_bytes(bad):
    with pytest.raises(ValueError):
        parse_pack(bad)


@pytest.mark.parametrize(
    "field,value",
    [
        ("schema", True),
        ("revision", False),
        ("schema", 2),
        ("revision", -1),
        ("revision", 1.0),
        ("revision", 2**31),
        ("language", "fr"),
        ("id", "../read"),
        ("id", "sealed"),
        ("id", "calculator"),
        ("permissions", []),
        ("rules", None),
        ("rules", []),
    ],
)
def test_invalid_schema(field, value):
    raw = json.loads(pack("test {product}"))
    raw[field] = value
    with pytest.raises(ValueError):
        compile_packs(json.dumps(raw).encode())


@pytest.mark.parametrize(
    "field,value",
    [
        ("mode", "voice"),
        ("mode", "opt_in"),
        ("mode", None),
        ("id", "other.x"),
        ("intent", "grocy.add"),
        ("intent", "grocy.remove"),
        ("intent", "calculator.calculate"),
        ("intent", "unknown"),
        ("intent", "clock.date"),
        ("sentence", 42),
        ("endpoint", "x"),
        ("version", 1),
        ("action", "execute"),
        ("sentence", "\ud800"),
    ],
)
def test_invalid_rule(field, value):
    raw = json.loads(pack("test {product}"))
    raw["rules"][0][field] = value
    with pytest.raises(ValueError):
        compile_packs(json.dumps(raw).encode())


@pytest.mark.parametrize(
    "sentence",
    [
        "",
        "x",
        "{product}",
        "[x] {product}",
        "x {other}",
        "x {product} {product}",
        "[x [y]] {product}",
        "x ({product}|b)",
        "x {product}*",
        "x (a|A) {product}",
        "x (a|) {product}",
        "x (a) {product}",
        "x .* {product}",
        "x [a|b] {product}",
        "x [a]b {product}",
        "x [a] [a] {product}",
        "x  {product}",
        "(a|b|c|d|e|f|g|h|i) {product}",
        "x " + "[a] " * 7 + "{product}",
        "x " * 32 + "{product}",
        "add {product} to my shopping list",
        "x\u200b {product}",
        "https://x {product}",
    ],
)
def test_grammar_is_flat_and_bounded(sentence):
    with pytest.raises(ValueError):
        compile_packs(pack(sentence))


def test_collision_and_profile_limits():
    with pytest.raises(ValueError, match=r"en.time-now.*demo.r0"):
        compile_packs(pack("WHAT time is it", intent="grocy.list"))
    with pytest.raises(ValueError, match="collision"):
        compile_packs(pack("show straße {product}", "show STRASSE {product}"))
    with pytest.raises(ValueError, match="collision"):
        compile_packs(pack("wie spät ist das", intent="clock.time"))
    with pytest.raises(ValueError, match="duplicate"):
        compile_packs(pack("x {product}"), pack("y {product}"))
    with pytest.raises(ValueError, match="pack"):
        compile_packs(*([b"{}"] * 15))
    with pytest.raises(ValueError, match="256"):
        compile_packs(pack(*["x"] * 257))
    with pytest.raises(ValueError, match="expansion"):
        compile_packs(pack(*(f"x{i} [a] [b] [c] [d] [e] [f] {{product}}" for i in range(65))))
    raw = json.loads(pack("x {product}", "y {product}"))
    raw["rules"][1]["id"] = "demo.r0"
    with pytest.raises(ValueError, match="duplicate"):
        compile_packs(json.dumps(raw).encode())


def test_order_and_immutable_snapshot():
    a, b = pack("probe {product}"), pack("probe blue {product}", key="other", lang="de")
    first, second = compile_packs(a, b), compile_packs(b, a)
    assert first == second
    with pytest.raises(TypeError):
        first.frames["new"] = ()
    with pytest.raises(FrozenInstanceError):
        first.frames["probe"][0].rule.intent = "grocy.add"
    for languages in (("de", "en"), ("en", "de"), ("de",)):
        for snap in first, second:
            assert (
                recognize(voice("probe blue tea"), snap, languages=languages).status
                == Status.CONFLICT
            )
    for rules in [
        ("probe {product}", "probe blue {product}"),
        ("probe blue {product}", "probe {product}"),
    ]:
        assert recognize("probe blue tea", compile_packs(pack(*rules))).status == Status.CONFLICT


def test_no_repair_after_bad_exact_evidence():
    question = voice("um what time is it")
    for rules, status in [
        (("um {product}", "um what {product}"), Status.CONFLICT),
        (("um what time is it {product}",), Status.INVALID_SLOT),
    ]:
        assert recognize(question, compile_packs(pack(*rules))).status == status
    assert (
        recognize(question, compile_packs(pack("um {product}")), intents=("clock.time",)).status
        == Status.BLOCKED
    )
    crowded = compile_packs(pack(*(f"um s{i} {{product}}" for i in range(129))))
    assert recognize(question, crowded).status == Status.BUDGET_EXCEEDED
    assert (
        recognize("what time is it", compile_packs(pack("what {product}"))).status
        == Status.CONFLICT
    )
    assert (
        recognize(
            "calculate one plus two",
            compile_packs(pack("calculate one plus two", intent="grocy.list")),
        ).status
        == Status.CONFLICT
    )
    assert not recognize(
        "das ist 2 plus 2", compile_packs(pack("das ist 2 plus 2", intent="grocy.list"))
    ).candidate


def test_candidate_overflow_is_not_first_match():
    words = "probe pale blue green grey yellow red black white tea".split()
    patterns = [
        " ".join(words[:i] + ["{product}"] + words[j:])
        for i in range(1, len(words))
        for j in range(i + 1, min(i + 6, len(words) + 1))
    ]
    result = recognize(" ".join(words), compile_packs(pack(*patterns)))
    assert result.status == Status.BUDGET_EXCEEDED and result.reason == "candidate_limit"


def test_personal_data_only():
    data = Path("benchmarks/d02/personal.json").read_bytes()
    msg = "Read my pantry checklist"
    assert not recognize(msg, compile_packs()).candidate
    snap = compile_packs(data)
    assert recognize(msg, snap).candidate.intent.name == "grocy.list"
    assert recognize(msg, snap, intents=("clock.time",)).status == Status.BLOCKED
    assert recognize(msg, snap, integrations=()).status == Status.BLOCKED
    disabled = compile_packs(data, disabled=frozenset({"personal.checklist"}))
    assert disabled.revision != snap.revision and recognize(msg, disabled).status == Status.BLOCKED
    with pytest.raises(ValueError):
        compile_packs(disabled=frozenset({"unknown"}))


def test_mutation_precedes_any_pack_or_filter(tmp_path):
    crowded = compile_packs(pack(*(f"please s{i} {{product}}" for i in range(129))))
    msg = voice("Please add tea to my shopping list")
    result = recognize(msg, crowded)
    assert result.candidate.rule_ids == ("sealed.grocy.add",)
    assert msg[slice(*result.candidate.slots.span)] == "tea"
    assert recognize(msg, crowded, intents=("grocy.list",)).status == Status.BLOCKED
    assert build(Settings(), tmp_path).route(msg) == "Read-only mode. No change made."
    for prefix, command in product(
        ("um ", "ähm "), ("add tea to my shopping list", "setz Milch auf die Einkaufsliste")
    ):
        assert not recognize(voice(prefix + command), crowded).candidate


def test_disputed_and_private_contrasts(snapshot, tmp_path):
    opts = Settings.parse({"voice_opt_ins": ["de.time-das"]})
    router = build(opts, tmp_path)
    assert router.route(voice("Wie spät ist das?")).startswith("Es ist")
    assert not router.route("Wie spät ist das?")
    assert not build(Settings(), tmp_path).route(voice("Wie spät ist das?"))
    with pytest.raises(ValueError):
        Settings.parse({"voice_opt_ins": ["de.read-voice"]})
    for utterance in (
        "um read my shopping list",
        "ähm lies die Einkaufsliste vor",
        "um check stock for milk",
        "ähm what time is it",
        "um um what time is it",
        "um what time it is",
        "ähm wie spät ist das",
        "read my shipping list",
        "read my shopping list and sing",
        "what time was it",
        "what day is it tomorrow",
        "if I said show my shopping list",
        "do not show my shopping list",
    ):
        assert not recognize(voice(utterance), snapshot, opt_ins=opts.voice_opt_ins).candidate


def test_resolution_stays_separate(snapshot):
    catalog = {
        1: {"name": "Weißbrot"},
        2: {"name": "WEISSBROT"},
        3: {"name": "milk", "active": False},
        4: {"name": "green tea"},
    }
    for surface in ("Weißbrot", "milk", "salt", "green tea", "unknown"):
        product = recognize(f"Check stock for {surface}", snapshot).candidate.slots
        assert resolve(catalog, product.surface, {"green tea": 1, "salt": 99}) is None
    assert resolve(catalog, "matcha", {"matcha": 4}) == 4
