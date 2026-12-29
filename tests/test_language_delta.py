"""Synthetic full-sentence controls for the bilingual resource update."""

import pytest
from fastpath.grammar import compile_packs
from fastpath.recognition import Status, recognize


@pytest.fixture(scope="module")
def snapshot():
    return compile_packs()


def voice(text):
    return f'"{text}"\n[User sent audio: fixture.wav]'


@pytest.mark.parametrize(
    "text,language,intent",
    [
        ("Was müssen wir denn noch einkaufen?", "de", "grocy.list"),
        ("Könntest du mir bitte unsere Einkaufsliste vortragen?", "de", "grocy.list"),
        ("Sag mal wie viel Uhr ist es gerade?", "de", "clock.time"),
        ("Welcher Wochentag haben wir heute?", "de", "clock.weekday"),
        ("Sag mal welchen Wochentag haben wir?", "de", "clock.weekday"),
        ("Which items are still on my shopping list?", "en", "grocy.list"),
        ("Could you please tell me what's on our shopping list?", "en", "grocy.list"),
        ("Could you check the time for me?", "en", "clock.time"),
        ("Can you please remind me what day of the week it is?", "en", "clock.weekday"),
    ],
)
def test_bounded_questions(snapshot, text, language, intent):
    for message in (text, voice(text)):
        hit = recognize(message, snapshot).candidate
        assert hit.intent.name == intent and hit.intent.language == language
        assert not hit.repairs and not hit.slots
        assert not recognize(message, snapshot, intents=()).candidate
        if intent == "grocy.list":
            assert not recognize(message, snapshot, integrations=("clock",)).candidate


@pytest.mark.parametrize("words", ["wie viel", "wieviel"])
def test_hours_alias_is_independent_and_audio_only(snapshot, words):
    text = f"{words} Uhr ist das?"
    enabled = ("de.hours-das",)
    for opts in ((), ("de.time-das",)):
        assert not recognize(voice(text), snapshot, opt_ins=opts).candidate
    assert not recognize(text, snapshot, opt_ins=enabled).candidate
    hit = recognize(voice(text), snapshot, opt_ins=enabled).candidate
    assert hit.intent.name == "clock.time" and hit.repairs == enabled
    assert not recognize(voice(text), snapshot, opt_ins=enabled, languages=("en",)).candidate
    assert not recognize(voice("Wie spät ist das?"), snapshot, opt_ins=enabled).candidate
    assert not recognize(voice("Ähm, " + text), snapshot, opt_ins=enabled).candidate
    masked = compile_packs(disabled=frozenset(enabled))
    assert recognize(voice(text), masked, opt_ins=enabled).status == Status.BLOCKED


@pytest.mark.parametrize(
    "question,product,language",
    [
        ("Kannst du mir bitte sagen wie viel {} wir noch auf Lager haben?", "Grüner Tee", "de"),
        ("Could you please tell me how much {} we have in stock?", "Grüner Tee", "en"),
    ],
)
def test_stock_intro_preserves_the_product(snapshot, question, product, language):
    for text in (question, voice(question)):
        msg = text.format(product)
        hit = recognize(msg, snapshot).candidate
        assert hit.intent.name == "grocy.stock" and hit.intent.language == language
        assert hit.intent.slots == (product.casefold(),)
        assert msg[slice(*hit.slots.span)] == product
        for bad in ("it", "davon", "not tea", "tea and rice", "Reis oder Tee", "2 kg Reis"):
            assert not recognize(text.format(bad), snapshot).candidate


@pytest.mark.parametrize(
    "text",
    [
        "Wie viel Uhr ist das in London?",
        "Sag mal wie viel Uhr ist es morgen?",
        "Welcher Wochentag haben wir morgen?",
        "Was muss ich heute noch einkaufen?",
        "Was muss ich denn heute noch einkaufen?",
        "Was müssen wir heute noch einkaufen?",
        "Was müssen wir denn heute noch einkaufen?",
        "Was muss ich heute noch für die Reise einkaufen?",
        "Was muss ich denn noch für die Reise einkaufen?",
        "Was müssen wir denn noch einkaufen und warum?",
        "What do we still need to buy today?",
        "What do I still need to buy today?",
        "Which items are still on my shopping list for today?",
        "Which items are still on their shopping list?",
        "Hey, which items are still on my shopping list?",
        "Was müssen wir denn heute noch einkaufen und warum?",
        "Kannst du mir bitte ihre Einkaufsliste vortragen?",
        "Könntest du mir bitte die Einkaufsliste nicht vortragen?",
        "Ähm, kannst du mir bitte die Einkaufsliste vortragen?",
        "Could you please tell me what's on their shopping list?",
        "Hey, what do we still need to buy today?",
        "Do not tell me what's on my shopping list.",
        "Can you check the time in Rome?",
        "Could you please tell me how much rice we have in stock and why?",
        "Can you please remind me what day of the week it is tomorrow?",
    ],
)
def test_full_question_contrasts(snapshot, text):
    for msg in (text, voice(text)):
        opts = ("de.time-das", "de.hours-das")
        assert not recognize(msg, snapshot, opt_ins=opts).candidate
