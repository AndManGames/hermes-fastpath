"""Composition root for one FastPath activation."""

from pathlib import Path

from . import calculator, clock
from .config import Settings
from .core import Integration, Router
from .grocy import Grocy
from .recognition import Decision, decide
from .storage import load
from .transport import HTTP


def build(settings: Settings, directory: Path, base: str = "", key: str = "") -> Router:
    if settings.writes is not False:
        raise ValueError("FastPath is read-only")
    snapshot = load(directory)
    grocy = Grocy(
        settings, directory, lambda stop: HTTP(base, key, settings.timeout, settings.metrics, stop)
    )
    registry = {
        "clock": Integration(None, lambda intent, req: clock.respond(intent, settings.timezone)),
        "calculator": Integration(None, lambda intent, req: calculator.calculate(intent)),
        "grocy": Integration(None, grocy.execute),
    }
    enabled = settings.integrations if settings.enabled else ()

    def engine(text: str, audio: bool, original: str | None) -> Decision:
        return decide(
            text,
            audio,
            snapshot,
            original=original,
            languages=settings.languages,
            integrations=enabled,
            intents=settings.intents,
            opt_ins=settings.voice_opt_ins,
        )

    return Router(
        tuple(registry[name] for name in enabled),
        settings.languages,
        settings.intents,
        settings.metrics,
        settings.verbose,
        settings.diagnostics,
        engine,
        enabled,
    )
