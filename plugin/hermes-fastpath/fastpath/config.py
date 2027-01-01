"""Strict parsing of operator settings. Secrets never enter the settings object."""

from dataclasses import dataclass, field, fields
from unicodedata import normalize
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

NAMES = (
    "calculator.calculate",
    "clock.time",
    "clock.date",
    "clock.weekday",
    "grocy.list",
    "grocy.stock",
    "grocy.contains",
    "grocy.add",
    "grocy.remove",
    "grocy.purchase",
    "grocy.consume",
)
DEFAULTS = ("clock", "calculator", "grocy")


def strings(value: object, allowed: tuple[str, ...] | None = None) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(
        isinstance(s, str) and s.strip() == s and 0 < len(s) <= 128 for s in value
    ):
        raise ValueError("expected a list of non-empty strings")
    if len(set(value)) != len(value) or (allowed and not set(value) <= set(allowed)):
        raise ValueError("duplicate or unsupported setting")
    return tuple(value)


@dataclass(frozen=True)
class Settings:
    enabled: bool = True
    platforms: tuple[str, ...] = ("gadget",)
    senders: tuple[str, ...] | None = None
    chats: tuple[str, ...] | None = None
    integrations: tuple[str, ...] = DEFAULTS
    intents: tuple[str, ...] | None = None
    languages: tuple[str, ...] = ("de", "en")
    timezone: ZoneInfo | None = None
    writes: bool = False
    writer_actions: tuple[str, ...] = ()
    gadget_local_grocy: bool = False
    list_id: int | None = None
    timeout: float = 2.0
    aliases: dict[str, int] = field(default_factory=dict)
    verbose: bool = False
    metrics: bool = False
    diagnostics: bool = False
    voice_opt_ins: tuple[str, ...] = ()

    @classmethod
    def parse(cls, raw: object) -> "Settings":
        if not isinstance(raw, dict) or raw.keys() - {f.name for f in fields(cls)}:
            raise ValueError("invalid options or unknown key")
        data = raw.copy()
        for key in ("enabled", "writes", "verbose", "metrics", "diagnostics", "gadget_local_grocy"):
            if key in data and type(data[key]) is not bool:
                raise ValueError(key)
        for key, allowed in {
            "platforms": None,
            "senders": None,
            "chats": None,
            "languages": ("de", "en"),
            "voice_opt_ins": ("de.time-das", "de.hours-das"),
            "integrations": DEFAULTS,
            "intents": NAMES,
            "writer_actions": ("add", "remove", "purchase", "consume"),
        }.items():
            if key in data:
                data[key] = strings(data[key], allowed)
        if "timezone" in data:
            if not isinstance(data["timezone"], str):
                raise ValueError("timezone")
            try:
                data["timezone"] = ZoneInfo(data["timezone"])
            except ZoneInfoNotFoundError as e:
                raise ValueError("timezone") from e
        if "list_id" in data and not positive_id(data["list_id"]):
            raise ValueError("list_id")
        timeout = data.get("timeout", 2)
        if type(timeout) not in (int, float) or not 0.1 <= timeout <= 3:
            raise ValueError("timeout")
        aliases = data.get("aliases", {})
        if not isinstance(aliases, dict) or not all(positive_id(i) for i in aliases.values()):
            raise ValueError("aliases")
        data["aliases"] = {
            " ".join(normalize("NFC", k).casefold().split()): aliases[k]
            for k in strings(list(aliases))
        }
        if len(data["aliases"]) != len(aliases):
            raise ValueError("duplicate alias")
        settings = cls(**data)
        if settings.writer_actions and not (
            settings.senders
            and len(settings.senders) == 1
            and settings.chats == settings.senders
            and settings.list_id
            and "gadget" in settings.platforms
            and "grocy" in settings.integrations
            and "de" in settings.languages
        ):
            raise ValueError("writer requires one explicit Gadget sender/chat and list")
        if settings.writes:
            raise ValueError("FastPath is read-only; explicitly set writes: false")
        return settings

    def permits(self, platform: str, sender: str, chat: str) -> bool:
        return bool(
            self.enabled
            and platform in self.platforms
            and sender
            and chat
            and (self.senders is None or sender in self.senders)
            and (self.chats is None or chat in self.chats)
        )


def positive_id(value: object) -> bool:
    return type(value) is int and 0 < value <= 2**63 - 1
