"""Everyday English formulations for the fixed read-only contracts."""

import pytest
from fastpath.grammar import compile_packs
from fastpath.recognition import Status, recognize


@pytest.fixture(scope="module")
def snapshot():
    return compile_packs()


@pytest.mark.parametrize(
    ("sentence", "intent", "slots"),
    [
        ("May I ask what time it is?", "clock.time", ()),
        ("What does the clock say right now?", "clock.time", ()),
        ("What date does the calendar show today?", "clock.date", ()),
        ("Could you remind me what today's date is?", "clock.date", ()),
        ("What weekday are we on today?", "clock.weekday", ()),
        ("Do you know what day of the week it is?", "clock.weekday", ()),
        ("What groceries do we need to buy?", "grocy.list", ()),
        ("What items are on our shopping list?", "grocy.list", ()),
        ("What is the current stock level of milk?", "grocy.stock", ("milk",)),
        ("How many eggs do we have in stock?", "grocy.stock", ("eggs",)),
        ("How much rice remains in our inventory?", "grocy.stock", ("rice",)),
    ],
)
def test_everyday_english_requests(snapshot, sentence, intent, slots):
    result = recognize(sentence, snapshot)
    assert result.status == Status.MATCH
    assert result.candidate is not None
    assert result.candidate.intent.name == intent
    assert result.candidate.intent.language == "en"
    assert result.candidate.intent.slots == slots


@pytest.mark.parametrize(
    "sentence",
    [
        "What is on my list?",
        "How much do we have left?",
        "Is there any rice left in stock?",
        "What time was it yesterday?",
        "What date will it be next year?",
        "What weekday is March 2?",
        "Read my coworker's private shopping list.",
        "Show the stock for milk and eggs.",
    ],
)
def test_ambiguous_or_unsupported_english_requests_abstain(snapshot, sentence):
    assert recognize(sentence, snapshot).candidate is None


def test_english_resources_stay_within_existing_budgets(snapshot):
    assert snapshot.count <= 4096
    assert all(len(bucket) <= 128 for bucket in snapshot.frames.values())
    english = [
        rule for rules in snapshot.literals.values() for rule in rules if rule.language == "en"
    ]
    english += [
        frame.rule
        for bucket in snapshot.frames.values()
        for frame in bucket
        if frame.rule.language == "en"
    ]
    assert len({rule.id for rule in english}) <= 256
