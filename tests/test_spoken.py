"""Reviewed repairs apply only to a full public question, never a private fragment."""

import pytest
from fastpath.grammar import compile_packs
from fastpath.recognition import Status, recognize


@pytest.fixture(scope="module")
def snapshot():
    return compile_packs()


def voice(text):
    return f'"{text}"\n[User sent audio: fixture.wav]'


@pytest.mark.parametrize(
    "lead,phrase,intent",
    [
        ("Ähm,", "wie viel Uhr haben wir denn jetzt?", "clock.time"),
        ("Äh,", "sag mir bitte das heutige Datum", "clock.date"),
        ("Um,", "what's the time now?", "clock.time"),
        ("Hey,", "could you tell me the current time?", "clock.time"),
        ("Uh,", "remind me of today's date", "clock.date"),
        ("Sorry,", "what day is today?", "clock.weekday"),
        ("Äh,", "rechne bitte acht minus drei aus", "calculator.calculate"),
        ("Um,", "work out eight minus three for me", "calculator.calculate"),
    ],
)
def test_filler(snapshot, lead, phrase, intent):
    message = f"{lead} {phrase}"
    assert recognize(message, snapshot).candidate is None
    result = recognize(voice(message), snapshot).candidate
    assert result.intent.name == intent and result.repairs == ("leading." + lead[:-1].casefold(),)
    assert recognize(voice(message), snapshot, intents=()).status == Status.BLOCKED


@pytest.mark.parametrize(
    "phrase",
    [
        "shopping list",
        "my shopping list",
        "einkaufsliste",
        "unsere einkaufsliste",
        "Um, not what time is it",
        "Um, uh, what time is it",
        "Ähm, wie spät ist das?",
        "Hey, read my shopping list",
        "Sorry, how much rice do we have left?",
        "Um, add tea to our shopping list",
        "Äh, setze Tee auf die Einkaufsliste",
        "Äh, was müssen wir noch einkaufen?",
        "Hey, what time it is",
        "Um,, what time is it",
        "Um, 2 plus 2",
        "Hey, tell me the date, read my shopping list",
        "Sag mir, wie spät es gestern war",
        "Kannst du mir sagen, was auf der Einkaufsliste steht",
        "Sag mir, nicht wie spät es ist",
        "Wie, spät ist es",
        "Um, wie spät ist es",
        "how much of it do we have left",
        "how much it do we have left",
        "how many of those are left",
        "wie viel davon haben wir noch",
        "wie viel von der milch ist noch da",
    ],
)
def test_contrasts(snapshot, phrase):
    assert not recognize(voice(phrase), snapshot, opt_ins=("de.time-das",)).candidate


@pytest.mark.parametrize(
    "phrase",
    [
        "Rechne mir bitte fünf mal sieben aus",
        "Kannst du fünf mal sieben berechnen?",
        "Could you tell me what five times seven is?",
        "How much does five times seven come to?",
    ],
)
def test_framed_arithmetic(snapshot, phrase):
    assert recognize(phrase, snapshot).candidate.intent.slots == ("5", "*", "7")
    assert not recognize(phrase.rstrip("?") + " plus 2", snapshot).candidate
