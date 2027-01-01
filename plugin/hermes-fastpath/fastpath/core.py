"""Pure whole-message routing. No I/O during recognition."""

import logging
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from time import perf_counter
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .recognition import Decision

log = logging.getLogger("hermes.fastpath")
_AUDIO = re.compile(r'"([^"\r\n]+)"\r?\n\[User sent audio: ([^\[\]\r\n]+)\]')


def transcript(message: object) -> tuple[str, bool] | None:
    if not isinstance(message, str) or len(message) > 2048:
        return None
    audio = _AUDIO.fullmatch(message)
    if audio and (not audio[2].strip() or not audio[2].isprintable()):
        return None
    text = audio[1] if audio else message
    if len(text) > 256 or any(not c.isprintable() and c != "\t" for c in text):
        return None
    text = " ".join(unicodedata.normalize("NFC", text).casefold().split()).replace("’", "'")
    text = text.removesuffix("?") if text.endswith("?") else text
    if text.endswith((".", "!")):
        text = text[:-1]
    if not text or any(c in text for c in '[]";:?!'):
        return None
    return text.rstrip(), bool(audio)


@dataclass(frozen=True)
class Intent:
    name: str
    language: str
    slots: tuple[str, ...] = ()
    plural: bool = False


@dataclass(frozen=True)
class Request:
    message_id: str = ""
    cancelled: Callable[[], bool] = bool


@dataclass(frozen=True)
class Integration:
    recognize: Callable[[str, str], Intent | None] | None
    execute: Callable[[Intent, Request], str | None]
    mutations: frozenset[str] = frozenset()
    voice_alias: Callable[[str, str], Intent | None] | None = None

    def candidate(self, text: str, language: str, audio: bool) -> Intent | None:
        intent = self.recognize(text, language) if self.recognize else None
        if intent is None and audio and self.voice_alias:
            alias = self.voice_alias(text, language)
            if alias and alias.name not in self.mutations:
                return alias
        return intent


def uncertain(language: str) -> str:
    return (
        "Ergebnis unklar. Prüfe die Einkaufsliste vor einem neuen Versuch."
        if language == "de"
        else "Outcome uncertain. Check the shopping list before trying again."
    )


@dataclass(frozen=True)
class Router:
    integrations: tuple[Integration, ...]
    languages: tuple[str, ...] = ("de", "en")
    intents: tuple[str, ...] | None = None
    metrics: bool = False
    verbose: bool = False
    diagnostics: bool = False
    engine: Callable[[str, bool, str | None], "Decision"] | None = None
    namespaces: tuple[str, ...] = ()

    def miss(self, reason: str) -> None:
        # Only internal reason codes. Never interpolate payloads or exception text.
        if self.diagnostics:
            log.info("FastPath miss reason=%s", reason)
        elif self.verbose:
            log.info("FastPath miss")

    def match(
        self, text: str, audio: bool = False, *, original: str | None = None
    ) -> tuple[Integration, Intent] | None:
        if self.engine is not None:
            decision = self.engine(text, audio, original)
            if not decision.candidate:
                self.miss(decision.reason)
                return None
            selected = decision.candidate.intent
            namespace = selected.name.partition(".")[0]
            return self.integrations[self.namespaces.index(namespace)], selected

        # Standalone trusted Python examples only; never combined with a pack engine.
        found = None
        for integration in self.integrations:
            for language in self.languages:
                intent = integration.candidate(text, language, audio)
                if intent is None:
                    continue
                if found is not None:
                    self.miss("ambiguous_intent")
                    return None
                if self.intents is not None and intent.name not in self.intents:
                    self.miss("disabled_intent")
                    return None
                found = integration, intent
        if found is None:
            self.miss("unsupported_intent")
        return found

    def route(self, message: object, request: Request = Request()) -> str | None:
        started = perf_counter()
        parsed = transcript(message)
        if not parsed:
            self.miss("normalization_failed")
            return None
        match = self.match(*parsed, original=message if isinstance(message, str) else None)
        if not match:
            return None
        integration, intent = match
        if request.cancelled():
            self.miss("cancelled")
            return None
        matched = perf_counter()
        try:
            answer = integration.execute(intent, request)
        except Exception:
            # Never log exception strings: they may contain HTTP headers or user input.
            if self.verbose:
                log.warning("FastPath handler error: %s", intent.name)
            answer = None
        if not answer and intent.name in integration.mutations:
            answer = uncertain(intent.language)
        if not answer:
            self.miss(
                "cancelled" if self.diagnostics and request.cancelled() else "handler_failure"
            )
        if self.metrics:
            log.info(
                "FastPath %s %s route_ms=%.3f action_ms=%.3f",
                "hit" if answer else "miss",
                intent.name,
                (matched - started) * 1000,
                (perf_counter() - matched) * 1000,
            )
        return answer
