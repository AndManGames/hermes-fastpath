"""Sanitized STT regressions and diagnostic contracts."""

import logging

import pytest
from fastpath.application import build
from fastpath.config import Settings
from fastpath.core import Integration, Intent, Request, Router, transcript


def voice(text):
    return f'"{text}"\n[User sent audio: private-path.wav]'


@pytest.mark.parametrize(
    "command,answer",
    [
        ("Was ist 5 x 7?", "35."),
        ("Was ergibt 5X7?", "35."),
        ("What is 5 * 7?", "35."),
        ("What is 5×7?", "35."),
        ("How much is five times seven?", "35."),
        ("What does four plus five equal?", "9."),
        ("Please calculate two plus two", "4."),
        ("Wie viel ergibt fünf multipliziert mit sieben?", "35."),
        ("Bitte berechne 100 dividiert durch 4.", "25."),
        ("Wieviel ist 1,5 mal 2?", "3."),
        ("Was ist 2 plus 2?", "4."),
        ("Was ist fünf mal sieben?", "35."),
    ],
)
def test_arithmetic(tmp_path, command, answer):
    router = build(Settings(), tmp_path)
    assert router.route(command).endswith(answer)
    assert router.route(voice(command)).endswith(answer)


@pytest.mark.parametrize(
    "command",
    [
        "Lies mir bitte die Einkaufsliste vor.",
        "Kannst du mir die Einkaufsliste vorlesen?",
        "Könntest du bitte unsere Einkaufsliste vorlesen?",
        "Read out my shopping list.",
        "Could you please read the shopping list to me?",
        "Read my shopping list aloud.",
    ],
)
def test_readouts(command, tmp_path):
    assert build(Settings(), tmp_path).match(*transcript(command))[1].name == "grocy.list"


@pytest.mark.parametrize(
    ("command", "intent"),
    [
        ("Liest mir die Einkaufsliste vor.", "grocy.list"),
        ("Das ist 2 plus 2.", "calculator.calculate"),
        ("2 plus 2", "calculator.calculate"),
        ("5 x 7", "calculator.calculate"),
        ("5 * 7", "calculator.calculate"),
    ],
)
def test_voice_only(command, intent, tmp_path):
    router = build(Settings(), tmp_path)
    assert router.match(*transcript(command)) is None
    assert router.match(*transcript(voice(command)))[1].name == intent


def test_language_and_intent_constraints(tmp_path):
    router = build(Settings(languages=("en",)), tmp_path)
    assert router.route(voice("2 plus 2")) == "The result is 4."
    assert not router.route(voice("Das ist 2 plus 2."))
    assert not build(Settings(intents=()), tmp_path).route(voice("2 plus 2"))
    assert not build(Settings(languages=()), tmp_path).route(voice("2 plus 2"))


@pytest.mark.parametrize(
    "command",
    [
        "Das ist 2 plus 2 und 3",
        "Das ist richtig.",
        "Das ist Milch auf der Einkaufsliste.",
        "5 x 7 cm",
        "5 x 7 x 9",
        "2/3",
        "2026-12",
        "What is 0x10?",
        "Was ist 3 x 7 oder 5?",
        "What does 3 times 5 mean?",
        "Could you please not read my shopping list?",
        "Sie liest mir die Einkaufsliste vor.",
        "Liest mir die Einkaufsliste vor und singt.",
        "Lies mir die Einkaufsliste nicht vor.",
        "Read my shopping list aloud and add milk.",
        "Explain how to calculate 2 plus 2.",
        "What is 5x7.exe?",
    ],
)
def test_no_partial_matches(command, tmp_path):
    router = build(Settings(), tmp_path)
    assert router.match(*transcript(voice(command))) is None


def test_voice_alias_cannot_enable_mutations():
    integration = Integration(
        lambda t, lang: None,
        lambda i, r: pytest.fail("write!"),
        frozenset({"change"}),
        lambda t, lang: Intent("change", lang),
    )
    assert not Router((integration,), languages=("en",)).route(voice("x"))


@pytest.mark.parametrize(
    ("options", "message", "reason"),
    [
        ({}, "secret\nsecond line", "normalization_failed"),
        ({}, voice("secret"), "unsupported_intent"),
        ({"languages": ["de"]}, "What time is it?", "disabled_language"),
        ({"intents": []}, "What time is it?", "disabled_intent"),
        ({"integrations": ["clock"]}, voice("Was ist 5 x 7?"), "disabled_integration"),
        ({}, voice("Read my shopping list."), "handler_failure"),
    ],
)
def test_diagnostics(options, message, reason, tmp_path, caplog):
    with caplog.at_level(logging.INFO):
        router = build(Settings.parse(options), tmp_path)
        assert router.route(message) is None
        assert not caplog.records
        router = build(Settings.parse(dict(options, diagnostics=True)), tmp_path)
        assert router.route(message) is None
    assert caplog.messages == [f"FastPath miss reason={reason}"]


def test_cancelled_handler_miss_no_payload(caplog):
    from threading import Event

    cancelled = Event()
    i = Integration(lambda t, lang: Intent("read", lang), lambda intent, req: cancelled.set())
    with caplog.at_level(logging.INFO):
        assert not Router((i,), languages=("en",), diagnostics=True).route(
            voice("private"), Request("id", cancelled.is_set)
        )
    assert caplog.messages == ["FastPath miss reason=cancelled"]


def test_diagnostic_ambiguity_and_cancel(caplog):
    i = Integration(lambda t, lang: Intent("test", lang), lambda i, r: pytest.fail("execution"))
    with caplog.at_level(logging.INFO):
        assert not Router((i,), diagnostics=True).route("private")
        assert not Router((i,), languages=("en",), diagnostics=True).route(
            "private", Request(cancelled=lambda: True)
        )
    assert caplog.messages == [
        "FastPath miss reason=ambiguous_intent",
        "FastPath miss reason=cancelled",
    ]
    with pytest.raises(ValueError):
        Settings.parse({"diagnostics": "false"})
