"""Natural arithmetic framing stays a thin wrapper around the bounded parser."""

import pytest
from fastpath.calculator import calculate, expression, recognize, reserved


@pytest.mark.parametrize(
    ("language", "utterance", "slots"),
    [
        ("en", "what's twenty plus two", ("20", "+", "2")),
        ("en", "could you calculate 5 times 7 please", ("5", "*", "7")),
        ("en", "can you work out 100 divided by 4", ("100", "/", "4")),
        ("en", "please compute twenty percent of eighty", ("20", "percent_of", "80")),
        ("en", "what do you get when 5 x 7", ("5", "*", "7")),
        ("en", "could you tell me what's 2 plus 2", ("2", "+", "2")),
        ("en", "what is the result of 2 plus 2", ("2", "+", "2")),
        ("de", "wie viel sind fünf plus sieben", ("5", "+", "7")),
        ("de", "kannst du bitte berechnen 5 mal 7", ("5", "*", "7")),
        ("de", "kannst du mir ausrechnen 100 geteilt durch 4", ("100", "/", "4")),
        ("de", "was ist das ergebnis von 20 prozent von 80", ("20", "percent_of", "80")),
        ("de", "rechne bitte 1,5 mal 2 für mich", ("1.5", "*", "2")),
    ],
)
def test_natural_framing(language, utterance, slots):
    result = recognize(utterance, language)
    assert result is not None
    assert result.slots == slots
    assert calculate(result)


@pytest.mark.parametrize(
    ("utterance", "language"),
    [
        ("What is the current time", "en"),
        ("How much milk do we have", "en"),
        ("Was steht auf der Einkaufsliste", "de"),
        ("Wie viel Milch haben wir noch", "de"),
        ("How much is left in the shopping list", "en"),
        ("What is 2 plus 2 and 3", "en"),
        ("What is 0x10", "en"),
        ("What does 3 times 5 mean", "en"),
    ],
)
def test_non_arithmetic_routes_are_not_claimed(utterance, language):
    assert recognize(utterance, language) is None
    assert not reserved(utterance)


@pytest.mark.parametrize("language", ["de", "en"])
def test_unsupported_or_malformed_calculator_is_reserved(language):
    prompts = {
        "de": ["berechne zwei plus unbekannt", "rechne 5 mal 7 oder 8", "was ist 0x10"],
        "en": ["calculate two plus unknown", "work out 5 times 7 or 8", "what is 0x10"],
    }
    for prompt in prompts[language]:
        assert recognize(prompt, language) is None
        assert reserved(prompt)


def test_expression_slot_is_existing_parser_only():
    assert expression("2 plus 2", "de").slots == ("2", "+", "2")
    assert expression("20% of 80", "en").slots == ("20", "percent_of", "80")
    assert expression("5 plus 7", "fr") is None
    assert expression("x + 1", "en") is None
    assert expression("1 + 2 " + "x" * 100, "en") is None
