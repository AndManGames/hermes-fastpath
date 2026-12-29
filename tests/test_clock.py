from datetime import UTC
from datetime import datetime as RealDateTime
from zoneinfo import ZoneInfo

import fastpath.clock as clock
from fastpath.application import build
from fastpath.config import Settings
from fastpath.core import Intent


def test_recognize_user_examples():
    examples = (
        ("wie spät ist es", "de", "clock.time"),
        ("welches datum haben wir", "de", "clock.date"),
        ("welcher wochentag ist heute", "de", "clock.weekday"),
        ("what time is it", "en", "clock.time"),
        ("what is today's date", "en", "clock.date"),
    )
    for text, language, name in examples:
        assert clock.recognize(text, language) == Intent(name, language)


def test_recognize_common_variants_and_reject_unrelated_text():
    examples = (
        ("wie viel uhr ist es", "de", "clock.time"),
        ("sag mir die uhrzeit", "de", "clock.time"),
        ("tell me the time", "en", "clock.time"),
        ("today's date", "en", "clock.date"),
        ("welcher tag ist heute", "de", "clock.weekday"),
        ("what day of the week is it", "en", "clock.weekday"),
    )
    for text, language, name in examples:
        assert clock.recognize(text, language) == Intent(name, language)

    assert clock.recognize("what is the weather", "en") is None
    assert clock.recognize("what time is it", "fr") is None
    assert clock.recognize("please what time is it now", "en") is None
    assert clock.recognize("wie spät ist es", "en") is None
    assert clock.recognize("what time is it", "de") is None
    assert clock.recognize("welches datum haben wir", "en-US") is None
    assert clock.recognize("what time is it", "en-US") == Intent("clock.time", "en-US")


def test_respond_formats_time_date_and_weekday_in_english_and_german(monkeypatch):
    fixed = RealDateTime(2024, 3, 5, 14, 7, tzinfo=UTC)

    class FixedDateTime:
        @classmethod
        def now(cls, zone=None):
            return fixed.astimezone(zone) if zone else fixed

    monkeypatch.setattr(clock, "datetime", FixedDateTime)
    zone = ZoneInfo("UTC")

    assert clock.respond(Intent("clock.time", "en"), zone) == "It is 2:07 PM."
    assert clock.respond(Intent("clock.time", "de"), zone) == "Es ist 14:07 Uhr."
    assert clock.respond(Intent("clock.date", "en"), zone) == "Today is March 5, 2024."
    assert clock.respond(Intent("clock.date", "de"), zone) == "Heute ist der 5. März 2024."
    assert clock.respond(Intent("clock.weekday", "en"), zone) == "Today is Tuesday."
    assert clock.respond(Intent("clock.weekday", "de"), zone) == "Heute ist Dienstag."


def test_english_calendar_responses_do_not_use_locale_strftime(monkeypatch):
    class LocaleIndependentDateTime(RealDateTime):
        def strftime(self, format):
            raise AssertionError("strftime should not be used for localized names")

    fixed = LocaleIndependentDateTime(2024, 3, 5, 14, 7, tzinfo=UTC)

    class FixedDateTime:
        @classmethod
        def now(cls, zone=None):
            return fixed.astimezone(zone) if zone else fixed

    monkeypatch.setattr(clock, "datetime", FixedDateTime)
    zone = ZoneInfo("UTC")
    assert clock.respond(Intent("clock.weekday", "en"), zone) == "Today is Tuesday."
    assert clock.respond(Intent("clock.date", "en"), zone) == "Today is March 5, 2024."


def test_voice_replay_switches_languages_without_changing_locale(tmp_path, monkeypatch):
    class FixedClock:
        @staticmethod
        def now(zone):
            return RealDateTime(2026, 12, 28, 13, 9, tzinfo=UTC).astimezone(zone)

    monkeypatch.setattr(clock, "datetime", FixedClock)
    router = build(Settings(timezone=ZoneInfo("UTC")), tmp_path)
    for text, reply in [
        ("Wie spät ist es?", "Es ist 13:09 Uhr."),
        ("What time it is.", "It is 1:09 PM."),
        ("What is today's date?", "Today is December 28, 2026."),
        ("What day of the week is it?", "Today is Monday."),
        ("Welcher Wochentag ist heute?", "Heute ist Montag."),
    ]:
        assert router.route(f'"{text}"\n[User sent audio: fixture.wav]') == reply


def test_respond_uses_injected_timezone(monkeypatch):
    fixed = RealDateTime(2024, 1, 1, 0, 30, tzinfo=UTC)

    class FixedDateTime:
        @classmethod
        def now(cls, zone=None):
            return fixed.astimezone(zone) if zone else fixed

    monkeypatch.setattr(clock, "datetime", FixedDateTime)
    assert clock.respond(Intent("clock.date", "en"), ZoneInfo("America/Los_Angeles")) == (
        "Today is December 31, 2023."
    )
