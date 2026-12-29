"""Localized responses for clock and calendar requests."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from .core import Intent


def recognize(text: str, language: str) -> Intent | None:
    """Standalone compatibility adapter; no second clock grammar."""
    from .recognition import standalone

    return standalone(text, language, "clock")


_ENGLISH_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_ENGLISH_MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
_GERMAN_WEEKDAYS = ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag")
_GERMAN_MONTHS = (
    "Januar",
    "Februar",
    "März",
    "April",
    "Mai",
    "Juni",
    "Juli",
    "August",
    "September",
    "Oktober",
    "November",
    "Dezember",
)


def respond(intent: Intent, zone: ZoneInfo | None) -> str:
    """Return a localized clock response, using the system zone when ``zone`` is None."""
    language = intent.language.split("-", 1)[0].lower()
    now = datetime.now(zone)

    if intent.name == "clock.time":
        if language == "de":
            return f"Es ist {now.hour:02d}:{now.minute:02d} Uhr."
        hour = now.hour % 12 or 12
        suffix = "AM" if now.hour < 12 else "PM"
        return f"It is {hour}:{now.minute:02d} {suffix}."

    if intent.name == "clock.weekday":
        if language == "de":
            return f"Heute ist {_GERMAN_WEEKDAYS[now.weekday()]}."
        return f"Today is {_ENGLISH_WEEKDAYS[now.weekday()]}."

    if intent.name == "clock.date":
        if language == "de":
            return f"Heute ist der {now.day}. {_GERMAN_MONTHS[now.month - 1]} {now.year}."
        return f"Today is {_ENGLISH_MONTHS[now.month - 1]} {now.day}, {now.year}."

    raise ValueError(f"Unsupported clock intent: {intent.name}")
