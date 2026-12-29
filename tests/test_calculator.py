from fastpath.calculator import calculate, recognize


def test_english_spoken_arithmetic():
    intent = recognize("what is twenty plus two", "en")
    assert intent is not None
    assert intent.name == "calculator.calculate"
    assert intent.slots == ("20", "+", "2")
    assert calculate(intent) == "The result is 22."


def test_german_spoken_arithmetic():
    intent = recognize("was ist zwei plus zwei", "de")
    assert intent is not None
    assert intent.slots == ("2", "+", "2")
    assert calculate(intent) == "Das Ergebnis ist 4."


def test_numeric_multiplication_and_division():
    assert calculate(recognize("was ist 5 mal 7", "de")) == "Das Ergebnis ist 35."
    assert calculate(recognize("was ist 100 geteilt durch 4", "de")) == "Das Ergebnis ist 25."


def test_english_percentage_of():
    intent = recognize("what is twenty percent of eighty", "en")
    assert intent is not None
    assert intent.slots == ("20", "percent_of", "80")
    assert calculate(intent) == "The result is 16."


def test_decimal_result_is_localized():
    assert calculate(recognize("was ist 1 geteilt durch 2", "de")) == "Das Ergebnis ist 0,5."


def test_unrecognized_or_unsupported_language_returns_none():
    assert recognize("tell me a story", "en") is None
    assert recognize("was ist zwei plus zwei", "fr") is None
