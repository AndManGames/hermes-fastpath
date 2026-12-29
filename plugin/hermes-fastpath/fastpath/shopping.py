"""Sealed Alpha.3 membership grammar. Never expanded, repaired or supplied by packs."""

import re

from .core import Intent

MUTATIONS = frozenset({"grocy.add", "grocy.remove"})
_GRAMMAR = {
    "de": {
        "add": r"(?:setze?|schreib(?:e)?) {product} auf (?:die|meine) einkaufsliste",
        "remove": r"(?:entferne|streiche?) {product} von (?:der|meiner) einkaufsliste",
    },
    "en": {
        "add": r"add {product} to (?:the|my|our) shopping list",
        "remove": r"remove {product} from (?:the|my|our) shopping list",
    },
}
_PATTERNS = {
    lang: {
        name: re.compile(template.replace("{product}", r"([a-zäöü][a-zäöü -]{0,62})"))
        for name, template in entries.items()
    }
    for lang, entries in _GRAMMAR.items()
}
UNSAFE = frozenset(
    (
        "nicht nichts nie niemals kein keine keinen keiner keinem keines statt ohne nur oder und wenn falls doch bitte "
        "dann aber sowie außer ausser setze entferne auf von hinzu auch mehr weniger weder noch "
        "keinerlei keinesfalls gar anstatt nichts niemals vielleicht eventuell möglicherweise wuerde würde "
        "no not never neither nor or and if except without instead but then please add remove to from also more less "
        "nothing anything unless maybe possibly perhaps should would dont"
    ).split()
)


def sealed(text: str, language: str) -> Intent | None:
    text = text.removeprefix("bitte " if language == "de" else "please ")
    for name, pattern in _PATTERNS[language].items():
        match = pattern.fullmatch(text)
        if not match:
            continue
        tokens = re.split("[ -]", match[1])
        if len(tokens) > 5 or not all(tokens) or UNSAFE.intersection(tokens):
            return None
        return Intent("grocy." + name, language, match.groups())
    return None


def recognize(text: str, language: str) -> Intent | None:
    """Standalone adapter for trusted Python examples and synthetic handler tests."""
    from .recognition import standalone

    return standalone(text, language, "grocy")
