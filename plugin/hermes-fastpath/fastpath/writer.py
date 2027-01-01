"""Optional Gadget bridge. No Grocy credential or general HTTP capability."""

import hashlib
import json
import re
import socket
import time
from pathlib import Path

from .admission import Admissions, Receipt
from .core import Request, log, transcript
from .shopping import UNSAFE

SOCKET = Path("/run/fastpath-writer.sock")
REFUSED = "Ich habe nichts geändert. Bitte prüfe Produkt, Menge und Einheit."
UNKNOWN = "Das Ergebnis ist unklar. Bitte prüfe die Einkaufsliste."
OUTCOMES = {
    "grocy.add": (b"verified", b"present"),
    "grocy.remove": (b"removed", b"absent"),
    "grocy.purchase": (b"purchased", b"recent"),
    "grocy.consume": (b"consumed", b"recent", b"insufficient"),
}
ANSWERS = {
    b"purchased": "Einkauf gebucht und Bestand geprüft.",
    b"consumed": "Verbrauch gebucht und Bestand geprüft.",
    b"insufficient": "Der erfasste Bestand reicht nicht. Ich habe nichts gebucht.",
    b"recent": "Diese Buchung wurde gerade schon ausgeführt. Bitte prüfe den Bestand.",
    b"verified": "Hinzugefügt und auf der Einkaufsliste geprüft.",
    b"removed": "Entfernt und auf der Einkaufsliste geprüft.",
    b"absent": "Das steht nicht auf der Einkaufsliste. Ich habe nichts geändert.",
    b"present": "Das steht schon auf der Einkaufsliste. Die Menge bleibt gleich.",
    b"blocked": "Keine erneute Ausführung. Bitte prüfe die Einkaufsliste.",
    b"refused": REFUSED,
    b"uncertain": UNKNOWN,
}


def exchange(payload: bytes) -> bytes:
    if not hasattr(socket, "AF_UNIX"):
        return b"refused"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        conn.settimeout(12)
        conn.connect(str(SOCKET))
        conn.sendall(payload)
        conn.shutdown(socket.SHUT_WR)
        return conn.makefile("rb").read(32)


_NUMBERS = {
    word: str(i)
    for i, word in enumerate("zwei drei vier fünf sechs sieben acht neun zehn".split(), 2)
}
_ITEM = r"(ein|eine|einen|[1-9]|10|zwei|drei|vier|fünf|sechs|sieben|acht|neun|zehn) ([a-zäöü]+) ([a-zäöü]+(?:[- ][a-zäöü]+){0,4})"
_ADD = (
    re.compile(
        rf"(?:setz|setze|schreib|schreibe) (?:bitte )?{_ITEM} auf (?:die|meine|unsere) einkaufsliste"
    ),
    re.compile(rf"füge (?:bitte )?{_ITEM} (?:zur|zu meiner|zu unserer) einkaufsliste hinzu"),
)


_REMOVE = re.compile(
    rf"(?:entferne|streich|streiche) (?:bitte )?{_ITEM} von (?:der|meiner|unserer) einkaufsliste"
)


_STOCK = re.compile(rf"buche (?:bitte )?{_ITEM} als (?:einkauf|verbrauch)")


def canonical_command(text: str) -> str | None:
    """Only complete imperative frames. The service rechecks wording, unit and identity."""
    text = text.removeprefix("bitte ").removesuffix(", bitte").removesuffix(" bitte")
    for frame in (*_ADD, _REMOVE, _STOCK):
        match = frame.fullmatch(text)
        if match:
            raw, unit, product = match.groups()
            count = "eine" if raw in ("1", "ein", "eine", "einen") else _NUMBERS.get(raw, raw)
            if count != "eine" and unit not in ("packungen", "packs", "liter"):
                return None
            if count == "eine" and unit in ("packungen", "packs"):
                return None
            if UNSAFE.intersection(re.split("[- ]", unit + " " + product)):
                return None
            if frame is _STOCK:
                if unit != ("packung" if count == "eine" else "packungen"):
                    return None
                action = "einkauf" if text.endswith(" als einkauf") else "verbrauch"
                return f"buche {count} {unit} {product} als {action}"
            if frame is _REMOVE:
                return f"entferne {count} {unit} {product} von der einkaufsliste"
            return f"setze {count} {unit} {product} auf die einkaufsliste"
    return None


def shopping_change(
    gate: Admissions, receipt: Receipt, message: object, request: Request
) -> str | None:
    platform, sender, chat = receipt.source
    parsed = transcript(message)
    if platform != "gadget" or not parsed:
        return None
    text = parsed[0]
    command = canonical_command(text)
    if not command:
        # A damaged list noun is evidence for a local refusal, never for a write.
        imperative = text.removeprefix("bitte ").startswith(
            (
                "setze ",
                "setz ",
                "schreib ",
                "schreibe ",
                "füge ",
                "entferne ",
                "streich ",
                "streiche ",
            )
        )
        if text.removeprefix("bitte ").startswith("buche ") and (
            "einkauf" in text or "verbrauch" in text
        ):
            return REFUSED
        if " auf die einkaufsliste" in text or (imperative and " einkaufs" in text):
            return REFUSED
        return None
    try:
        if not SOCKET.is_socket():
            return REFUSED
    except OSError:
        return REFUSED
    intent = "grocy.remove" if command.startswith("entferne ") else "grocy.add"
    stock = command.startswith("buche ")
    if stock:
        intent = "grocy.purchase" if command.endswith(" als einkauf") else "grocy.consume"
    settings = gate.settings
    if (
        not isinstance(message, str)
        or "?" in message.partition("\n")[0]
        or intent.removeprefix("grocy.") not in settings.writer_actions
        or sender != chat
        or not receipt.message_id
        or receipt.remaining != 1
        or gate.overflow
        or not settings.permits(platform, sender, chat)
        or not settings.list_id
        or "grocy" not in settings.integrations
        or "de" not in settings.languages
        or (settings.intents is not None and intent not in settings.intents)
        or request.cancelled()
        or time.monotonic() >= receipt.expires
    ):
        return REFUSED
    payload = json.dumps(
        {
            "source": hashlib.sha256(sender.encode()).hexdigest(),
            "token": hashlib.sha256(receipt.message_id.encode()).hexdigest(),
            "list": settings.list_id,
            "command": command,
            "expires": min(receipt.expires, time.monotonic() + 10),
        }
    ).encode()
    try:
        result = exchange(payload)
    except (OSError, ValueError):
        result = b"uncertain"
    if result not in (b"blocked", b"refused", b"uncertain") and result not in OUTCOMES[intent]:
        result = b"uncertain"
    log.info("FastPath gadget %s result=%s", intent, result.decode())
    count = command.split()[1]
    if stock:
        if result in (b"purchased", b"consumed"):
            measure = "Eine Packung" if count == "eine" else f"{count} Packungen"
            return f"{measure}. {ANSWERS[result]}"
        if result in (b"blocked", b"uncertain") or result not in ANSWERS:
            return (
                "Keine erneute Buchung. Bitte prüfe den Bestand."
                if result == b"blocked"
                else "Buchung unklar. Bitte prüfe den Bestand."
            )
    if count.isdecimal() and result in (b"verified", b"removed"):
        return f"{count} {command.split()[2].capitalize()}. {ANSWERS[result]}"
    return ANSWERS.get(result, UNKNOWN)
