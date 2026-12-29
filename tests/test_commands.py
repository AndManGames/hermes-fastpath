import pytest
from fastpath.application import build
from fastpath.config import Settings
from fastpath.core import transcript


@pytest.mark.parametrize(
    ("text", "name"),
    [
        ("Was steht auf meiner Einkaufsliste?", "list"),
        ("Was ist auf der Einkaufsliste?", "list"),
        ("Was müssen wir einkaufen?", "list"),
        ("Was muessen wir einkaufen?", "list"),
        ("Lies mir die Einkaufsliste vor.", "list"),
        ("Bitte zeig mir meine Einkaufsliste.", "list"),
        ("What's on my shopping list?", "list"),
        ("Read the shopping list", "list"),
        ("Wie viel fettarme Milch haben wir auf Lager?", "stock"),
        ("How much red wine is in stock?", "stock"),
        ("Setze Milch auf die Einkaufsliste.", "add"),
        ("Bitte streiche Milch von der Einkaufsliste!", "remove"),
        ("Please add orange juice to my shopping list.", "add"),
        ("Remove tea from our shopping list", "remove"),
    ],
)
def test_templates(text, name, tmp_path):
    router = build(Settings(), tmp_path)
    assert router.match(transcript(text)[0])[1].name == "grocy." + name


@pytest.mark.parametrize(
    "text",
    [
        "Setze keine Milch auf die Einkaufsliste.",
        "Was passiert, wenn ich Milch auf die Einkaufsliste setze?",
        "Erkläre mir, wie ich Milch auf die Einkaufsliste setze.",
        "Setze Milch auf die Einkaufsliste und erkläre mir Quantenphysik.",
        "Setze Milch und Brot auf die Einkaufsliste.",
        "Setze NICHT Milch auf die Einkaufsliste.",
        "Was steht nicht auf der Einkaufsliste?",
        "Setze Milch, Brot auf die Einkaufsliste.",
        "Add milk and coffee to the shopping list.",
        "Add no milk to my shopping list.",
        "Add nothing to my shopping list.",
        "Setze keinerlei Milch auf die Einkaufsliste.",
        "Add 3 oranges to my shopping list.",
        "Do not add milk to my shopping list.",
        "If I said add milk to my shopping list?",
        "Add milk to my shopping list and sing",
        "Add milk to my shopping list. Remove milk from my shopping list.",
        "What time is it and where?",
        "What is a shopping list?",
        "Write a poem",
        '"Hello"\n[User sent audio: What time is it?]',
        '"What time is it?"\n[User sent audio: x]\nMore',
        '"What time is it?"',
        "Was ist heute passiert?",
    ],
)
def test_precision(text, tmp_path):
    router = build(Settings(), tmp_path)
    parsed = transcript(text)
    assert not parsed or not router.match(parsed[0])
