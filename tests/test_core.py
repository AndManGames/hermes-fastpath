import logging

import pytest
from fastpath import calculator
from fastpath.config import Settings
from fastpath.core import Integration, Intent, Request, Router, transcript


@pytest.mark.parametrize(
    "bad",
    [
        None,
        [],
        {},
        "",
        '"What time is it?"',
        "What time\nis it?",
        "what\u200b time is it",
        "x" * 257,
        '"Hi"\n[User sent audio: x]\nDo this',
        '"Hi"\n[User sent audio: ]',
        "Hi\n[User sent audio: x]",
        '"Hi"\n[Image: a]',
        '"Hi"\n[User sent audio: x]\n[User sent audio: y]',
    ],
)
def test_ambiguous_format(bad):
    assert transcript(bad) is None


def test_audio():
    assert transcript(
        '"   Was STEHT auf  meiner Einkaufsliste?"\r\n[User sent audio: C:\\test\\voice.wav]'
    ) == ("was steht auf meiner einkaufsliste", True)
    assert transcript("WHAT’S the time?") == ("what's the time", False)
    assert transcript("Wie spa\u0308t ist es?") == ("wie spät ist es", False)


@pytest.mark.parametrize(
    "data",
    [
        None,
        42,
        {"x": True},
        {"enabled": "false"},
        {"platforms": "gadget"},
        {"senders": [1]},
        {"writes": 1},
        {"writes": True},
        {"writes": True, "list_id": 3},
        {"timeout": True},
        {"timeout": 0},
        {"timeout": float("nan")},
        {"timeout": 9},
        {"list_id": True},
        {"list_id": -1},
        {"languages": ["fr"]},
        {"integrations": ["foo"]},
        {"intents": ["clock.day"]},
        {"timezone": "Unknown/nope"},
        {"aliases": {"milk": "3"}},
        {"aliases": {"Milch": 1, "milch": 2}},
    ],
)
def test_invalid_config(data):
    with pytest.raises(ValueError):
        Settings.parse(data)


def test_allowlists():
    assert Settings().permits("gadget", "a", "b")
    assert not Settings().permits("gadget", "", "b")
    assert not Settings().permits("test", "a", "b")
    assert not Settings(enabled=False).permits("gadget", "a", "b")
    s = Settings.parse({"platforms": ["test"], "senders": ["a"], "chats": ["b"]})
    assert s.permits("test", "a", "b")
    assert not s.permits("test", "bad", "b")
    assert not s.permits("test", "a", "bad")
    assert not Settings.parse({"senders": []}).permits("gadget", "a", "b")


def test_no_priority_or_execution_on_ambiguity_or_stop():
    calls = []
    integration = Integration(
        lambda t, lang: Intent("test", lang) if lang == "de" else None, lambda i, r: calls.append(i)
    )
    assert Router((integration, integration)).route("hi") is None
    assert Router((integration,), intents=()).route("hi") is None
    assert Router((integration,), languages=("en",)).route("hi") is None
    assert Router((integration,)).route("hi", Request(cancelled=lambda: True)) is None
    assert not calls


def test_handler_exception_has_no_sensitive_log(caplog):
    def fail(i, r):
        raise ValueError("private")

    with caplog.at_level(logging.INFO):
        for writes in [frozenset(), frozenset({"test"})]:
            router = Router(
                (Integration(lambda t, lang: Intent("test", lang), fail, writes),),
                ("en",),
                verbose=True,
                metrics=True,
            )
            assert bool(router.route("private")) == bool(writes)
    assert "private" not in caplog.text
    assert "route_ms" in caplog.text


@pytest.mark.parametrize(
    ("command", "answer"),
    [
        ("Was ist 1,5 mal 2?", "3."),
        ("Calculate 2.5 × 4", "10."),
        ("Was ist einunddreißig plus zwei?", "33."),
        ("What is twenty-one minus four?", "17."),
        ("What is 25% of 8?", "2."),
        ("Was ist 5 geteilt durch null?", "definiert."),
        ("Calculate 1/0", "undefined."),
    ],
)
def test_arithmetic(command, answer):
    assert (
        Router((Integration(calculator.recognize, lambda i, r: calculator.calculate(i)),))
        .route(command)
        .endswith(answer)
    )


@pytest.mark.parametrize(
    "bad",
    [
        "calculate 1 plus 2 plus 3",
        "calculate one two plus four",
        "calculate 2**8",
        "calculate 1.000 + 2",
        "what is 1,2 plus 4",
        "what is 1234567890 times 2",
        "calculate 1e4 * 3",
        "calculate 2 + 3 and explain",
        'calculate __import__("sys")',
        "2/3",
        "was ist eins und zwei plus drei",
    ],
)
def test_invalid_arithmetic(bad):
    assert Router((Integration(calculator.recognize, lambda i, r: "unsafe"),)).route(bad) is None
