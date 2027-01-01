"""Pure recognition decisions. No resolution, permission grants, logging or execution."""

import re
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from functools import cache

from . import calculator, shopping
from .core import Intent, transcript
from .grammar import CLOCK, WRITE_VERBS, Rule, Snapshot, compile_packs


class Status(StrEnum):
    MATCH = "MATCH"
    NO_MATCH = "NO_MATCH"
    CONFLICT = "CONFLICT"
    INVALID_INPUT = "INVALID_INPUT"
    INVALID_SLOT = "INVALID_SLOT"
    BLOCKED = "BLOCKED"
    BUDGET_EXCEEDED = "BUDGET_EXCEEDED"


@dataclass(frozen=True, slots=True)
class Product:
    surface: str
    span: tuple[int, int]


@dataclass(frozen=True, slots=True)
class Arithmetic:
    left: Decimal
    operator: str
    right: Decimal


@dataclass(frozen=True, slots=True)
class Candidate:
    intent: Intent
    slots: Product | Arithmetic | None
    audio: bool
    rule_ids: tuple[str, ...]
    repairs: tuple[str, ...]
    revision: str


@dataclass(frozen=True, slots=True)
class Decision:
    status: Status
    candidate: Candidate | None = None
    reason: str = "unsupported_intent"


_FILLERS = {
    **dict.fromkeys(("ähm", "äh", "bitte", "entschuldigung", "hallo"), "de"),
    **dict.fromkeys(("um", "uh", "please", "hey", "sorry"), "en"),
}
_QUALIFIERS = frozenset(
    (
        "one two three four five six seven eight nine ten all some any dozen half "
        "ein eine einen eins zwei drei vier fünf sechs sieben acht neun zehn alle alles etwas halb "
        "kg liter litre liters litres kilo kilogram grams bottles flaschen packungen "
        "dozen hundert thousand zwölf zwanzig few multiple several minus plus "
        "now today heute later danach zuerst before after until wieder gleich direkt "
        "tell show read order buy list löschen lösche zeige lies bestelle wie viel "
        "yesterday tomorrow gestern morgen explain erkläre why warum where wo then jetzt later "
        "that this them those these we left remaining expires expired expiry "
        "davon das dies es sie abgelaufen haltbar"
    ).split()
)


# A general list question or qualifier is not evidence of a particular product.
_LIST_QUALIFIERS = frozenset(
    "was irgendwas irgendetwas etwas schon bereits da drauf hier dies dieser diese "
    "there anything something everything what already still here on any which".split()
)


def _valid_product(surface: str, *, membership: bool = False) -> bool:
    if not re.fullmatch("[a-zäöü][a-zäöü -]{0,62}", surface):
        return False
    words = re.split("[ -]", surface)
    return (
        surface not in ("it", "of it")
        and len(words) <= 5
        and all(words)
        and not (shopping.UNSAFE.intersection(words) or _QUALIFIERS.intersection(words))
        and not (membership and _LIST_QUALIFIERS.intersection(words))
    )


def _span(original: str, audio: bool, start: int, end: int) -> tuple[int, int]:
    # Offsets in the original envelope, not in casefolded/NFC text (ß, combining marks).
    offset = int(audio)
    raw = original[1 : original.index('"', 1)] if audio else original
    raw = raw.rstrip().removesuffix("?")
    if raw.endswith((".", "!")):
        raw = raw[:-1]
    tokens = list(re.finditer(r"\S+", raw))
    return offset + tokens[start].start(), offset + tokens[end - 1].end()


@cache
def _standalone_snapshot() -> Snapshot:
    # Only for direct Python callers. SDK activations always own their snapshots.
    return compile_packs()


def standalone(text: str, language: str, namespace: str) -> Intent | None:
    lang = language.split("-", 1)[0].lower()
    result = recognize(text, _standalone_snapshot(), languages=(lang,), integrations=(namespace,))
    if not result.candidate:
        return None
    intent = result.candidate.intent
    return Intent(intent.name, language, intent.slots, intent.plural)


def _operands(intent: Intent) -> Arithmetic:
    left, op, right = intent.slots
    return Arithmetic(Decimal(left), op, Decimal(right))


def recognize(
    message: object,
    snapshot: Snapshot,
    *,
    languages: tuple[str, ...] = ("de", "en"),
    integrations: tuple[str, ...] = ("clock", "calculator", "grocy"),
    intents: tuple[str, ...] | None = None,
    opt_ins: tuple[str, ...] = (),
) -> Decision:
    parsed = transcript(message)
    if not parsed or not isinstance(message, str):
        return Decision(Status.INVALID_INPUT, reason="normalization_failed")
    return decide(
        *parsed,
        snapshot,
        original=message,
        languages=languages,
        integrations=integrations,
        intents=intents,
        opt_ins=opt_ins,
    )


def decide(
    text: str,
    audio: bool,
    snapshot: Snapshot,
    *,
    original: str | None = None,
    languages: tuple[str, ...] = ("de", "en"),
    integrations: tuple[str, ...] = ("clock", "calculator", "grocy"),
    intents: tuple[str, ...] | None = None,
    opt_ins: tuple[str, ...] = (),
) -> Decision:
    """Normalized whole input only. No fallback from ambiguous, invalid or denied evidence."""
    if not 0 < len(text) <= 768 or not isinstance(audio, bool):
        return Decision(Status.INVALID_INPUT, reason="normalization_failed")
    words = tuple(text.split())
    if not words:
        return Decision(Status.INVALID_INPUT, reason="normalization_failed")
    hits: list[tuple[Intent, Product | Arithmetic | None, str, str]] = []
    invalid = False

    def capture(start: int, end: int) -> tuple[int, int]:
        return _span(
            original if original is not None else text, audio and original is not None, start, end
        )

    # Disjoint, sealed imperative verbs. Never consult a read pack (even a
    # saturated bucket or disabled rule) before disposing of a recognized write.
    for lang in ("de", "en"):
        write = shopping.sealed(text, lang)
        if write:
            start = 2 if words[0] in ("bitte", "please") else 1
            name = write.slots[0]
            product = Product(name, capture(start, start + len(name.split())))
            hits.append((write, product, "sealed." + write.name, ""))
    if hits:
        return _finish(hits, snapshot, audio, languages, integrations, intents)

    if WRITE_VERBS.intersection(words):
        # Includes malformed, prefixed, coordinated and negated imperatives.
        return Decision(Status.BLOCKED, reason="reserved_write")
    for lang in ("de", "en"):
        calc = calculator.recognize(text, lang)
        if calc:
            hits.append((calc, _operands(calc), "calculator." + lang, ""))

    def offer(rule: Rule, repair: str = "", product: Product | None = None) -> None:
        slots = (product.surface,) if product else ()
        plural = (
            rule.intent == "grocy.contains"
            and rule.language == "de"
            and words[0] in ("stehen", "sind")
        )
        hits.append((Intent(rule.intent, rule.language, slots, plural), product, rule.id, repair))

    literal = snapshot.literals.get(text, ())
    for rule in literal:
        if rule.mode == "exact":
            offer(rule)
    frames = snapshot.frames.get(words[0], ())
    if len(frames) > 128:
        return Decision(Status.BUDGET_EXCEEDED, reason="work_limit")
    for frame in frames:
        start, end = len(frame.prefix), len(words) - len(frame.suffix)
        if words[:start] != frame.prefix or words[end:] != frame.suffix or end < start:
            continue
        surface = " ".join(words[start:end])
        if frame.rule.intent == "calculator.calculate":
            value = (
                calculator.expression(surface, frame.rule.language) if len(text) <= 100 else None
            )
            if value is None:
                invalid = True
            else:
                hits.append((value, _operands(value), frame.rule.id, ""))
                if len(hits) > 16:
                    return Decision(Status.BUDGET_EXCEEDED, reason="candidate_limit")
            continue
        if not _valid_product(surface, membership=frame.rule.intent == "grocy.contains"):
            invalid = True
            continue
        span = capture(start, end)
        offer(frame.rule, product=Product(surface, span))
        if len(hits) > 16:
            return Decision(Status.BUDGET_EXCEEDED, reason="candidate_limit")
    if invalid:
        return Decision(Status.INVALID_SLOT, reason="invalid_slot")
    if hits and (
        any(rule.mode != "exact" for rule in literal)
        or (calculator.reserved(text) and not any(isinstance(h[1], Arithmetic) for h in hits))
    ):
        return Decision(Status.CONFLICT, reason="ambiguous_intent")
    # Written German indirect questions can have one clause separator. It must
    # lead into a known question word and the WHOLE joined rule must be public.
    if not hits and text.count(",") == 1 and re.search(r", (?:wie|was|welche[nrs]?) ", text):
        for rule in snapshot.literals.get(text.replace(", ", " "), ()):
            if (
                rule.builtin
                and rule.intent in CLOCK
                and rule.language == "de"
                and rule.mode == "exact"
                and text.startswith(
                    (
                        "kannst ",
                        "könntest ",
                        "weisst ",
                        "sag ",
                        "sagen ",
                        "bitte sag ",
                        "ich möchte ",
                        "ich würde ",
                    )
                )
            ):
                offer(rule, "de.indirect-comma")
    if not hits and audio:
        for lang in ("de", "en"):
            alias = calculator.voice_alias(text, lang, preferred=next(iter(languages), ""))
            if alias:
                repair = "calculator.das" if text.startswith("das ist ") else "calculator.numeric"
                hits.append((alias, _operands(alias), repair, repair))
        for rule in literal:
            if rule.mode == "voice" or (rule.mode == "opt_in" and rule.id in opt_ins):
                offer(rule, rule.id)
        filler, _, rest = text.partition(" ")
        filler = filler.removesuffix(",")
        if filler in _FILLERS:
            lang = _FILLERS[filler]
            calc = calculator.recognize(rest, lang)
            if calc and len(text) <= 100:
                hits.append((calc, _operands(calc), "calculator." + lang, "leading." + filler))
            for rule in snapshot.literals.get(rest, ()):
                if (
                    rule.builtin
                    and rule.intent in CLOCK
                    and rule.mode == "exact"
                    and rule.language == _FILLERS[filler]
                ):
                    offer(rule, "leading." + filler)
    return _finish(hits, snapshot, audio, languages, integrations, intents)


def preflight(snapshot: Snapshot) -> None:
    """Reject unsafe availability and possible shadows at the persistence boundary.

    Compare compatible fixed ends conservatively; typed values are not enumerable.
    Runtime evidence checks remain mandatory, including for direct Python callers.
    """
    for bucket in snapshot.frames.values():
        if len(bucket) > 128:
            raise ValueError("frame bucket exceeds 128")
        for frame in bucket:
            if frame.rule.builtin:
                continue
            for other in bucket:
                if frame is other:
                    continue
                n = min(len(frame.prefix), len(other.prefix))
                m = min(len(frame.suffix), len(other.suffix))
                if frame.prefix[:n] == other.prefix[:n] and (
                    not m or frame.suffix[-m:] == other.suffix[-m:]
                ):
                    raise ValueError(
                        f"possible frame conflict: {frame.rule.id} and {other.rule.id}"
                    )
            prefix = " ".join(frame.prefix)
            if frame.prefix[0] in _FILLERS:
                raise ValueError(
                    f"{frame.rule.id}: choose a fixed prefix without a leading voice filler"
                )
            if calculator.reserved(prefix + " 2 plus 2"):
                raise ValueError(f"{frame.rule.id}: reserved calculator prefix")

    for text, (rule,) in snapshot.literals.items():
        first, _, tail = text.partition(" ")
        if not rule.builtin:
            if calculator.reserved(text) or any(
                calculator.recognize(text, lang) for lang in ("de", "en")
            ):
                raise ValueError(f"{rule.id}: calculator conflict")
            if first in _FILLERS and (
                any(
                    r.builtin and r.intent in CLOCK and r.language == _FILLERS[first]
                    for r in snapshot.literals.get(tail, ())
                )
                or calculator.recognize(tail, _FILLERS[first])
            ):
                raise ValueError(f"{rule.id}: reviewed voice conflict")
        words = tuple(text.split())
        for f in snapshot.frames.get(first, ()):
            if f.rule.builtin and rule.builtin:
                continue
            end = len(words) - len(f.suffix)
            if (
                words[: len(f.prefix)] == f.prefix
                and words[end:] == f.suffix
                and end >= len(f.prefix)
            ):
                raise ValueError(f"possible conflict: {f.rule.id} and {rule.id}")


def _finish(
    hits: list[tuple[Intent, Product | Arithmetic | None, str, str]],
    snapshot: Snapshot,
    audio: bool,
    languages: tuple[str, ...],
    integrations: tuple[str, ...],
    intents: tuple[str, ...] | None,
) -> Decision:
    if not hits:
        return Decision(Status.NO_MATCH)
    meanings = {(intent, slots) for intent, slots, _, _ in hits}
    if len(meanings) != 1:
        return Decision(Status.CONFLICT, reason="ambiguous_intent")
    intent, slots = meanings.pop()
    ids = tuple(sorted({rid for _, _, rid, _ in hits}))
    repairs = tuple(sorted({repair for _, _, _, repair in hits if repair}))
    if intent.language not in languages:
        return Decision(Status.BLOCKED, reason="disabled_language")
    if intent.name.partition(".")[0] not in integrations:
        return Decision(Status.BLOCKED, reason="disabled_integration")
    if (intents is not None and intent.name not in intents) or snapshot.disabled.intersection(ids):
        return Decision(Status.BLOCKED, reason="disabled_intent")
    return Decision(
        Status.MATCH, Candidate(intent, slots, audio, ids, repairs, snapshot.revision), "match"
    )
