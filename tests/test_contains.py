"""Read-only shopping membership, including real loopback transport and personal rules."""

import json

import pytest
from fastpath.application import build
from fastpath.cli import main
from fastpath.config import Settings
from fastpath.core import Request
from fastpath.grammar import compile_packs
from fastpath.recognition import recognize

from tests.loopback import server

QUESTION = "Steht Tee auf der Einkaufsliste?"
UNKNOWN = "Das kann ich nicht eindeutig feststellen."


@pytest.fixture
def api():
    with server() as (url, handler):
        handler.rows["objects/products"] = [dict(id="8", name="Tee", active="1")]
        handler.entries.append(dict(id=9, shopping_list_id="2", product_id=8, amount=1, done="0"))
        yield url, handler


@pytest.mark.parametrize(
    ("text", "reply"),
    [
        (QUESTION, "Ja, Tee steht auf deiner Einkaufsliste."),
        ("Ist Tee auf unserer Einkaufsliste?", "Ja, Tee steht auf deiner Einkaufsliste."),
        ("Is Tee on my shopping list?", "Yes, Tee is on your shopping list."),
        ("Is Tea on the shopping list?", "I can't tell for sure."),
    ],
)
def test_only_three_gets_and_no_unrelated_notes(api, tmp_path, text, reply):
    url, handler = api
    handler.entries.append(
        dict(id=10, shopping_list_id=2, product_id=None, amount=0, done=0, note="unrelated")
    )
    router = build(Settings(list_id=2), tmp_path, url, "fixture")
    assert router.route(f'"{text}"\n[User sent audio: fixture.wav]') == reply
    assert sorted(handler.calls) == [
        ("GET", "/api/objects/products"),
        ("GET", "/api/objects/shopping_list"),
        ("GET", "/api/objects/shopping_lists"),
    ]


def test_english_plural(api, tmp_path):
    url, handler = api
    handler.rows["objects/products"][0]["name"] = "Peas"
    router = build(Settings(list_id=2), tmp_path, url, "fixture")
    question = "Are peas on our shopping list?"
    assert router.route(question) == "Yes, Peas are on your shopping list."
    handler.entries.clear()
    assert router.route(question) == "No, Peas are not on your shopping list."


def test_refresh_and_exact_alias(api, tmp_path):
    url, handler = api
    options = Settings.parse({"list_id": 2, "aliases": {"Tea": 8}, "intents": ["grocy.contains"]})
    router = build(options, tmp_path, url, "fixture")
    text = "Is Tea on our shopping list?"
    assert router.route(text) == "Yes, Tee is on your shopping list."
    handler.entries[0]["done"] = 1
    assert router.route(text) == "No, Tee is not on your shopping list."
    handler.rows["objects/products"].append(dict(id=3, name="Tea", active=1))
    assert router.route(text) == "I can't tell for sure."


def test_unlinked_rows_cannot_prove_absence_or_membership(api, tmp_path):
    url, handler = api
    router = build(Settings(list_id=2), tmp_path, url, "fixture")
    handler.entries[0].update(product_id=None, note="Tee")
    assert router.route(QUESTION) == UNKNOWN
    handler.entries[0].update(product_id=99)
    assert router.route(QUESTION) == UNKNOWN
    handler.entries[0].update(product_id=8, shopping_list_id=3)
    assert router.route(QUESTION) == "Nein, Tee steht nicht auf deiner Einkaufsliste."


def test_never_infer_absence_from_failure(api, tmp_path):
    url, handler = api
    router = build(Settings(list_id=2), tmp_path, url, "fixture")
    del handler.rows["objects/products"][0]["active"]
    assert router.route(QUESTION) == UNKNOWN
    handler.failure = (503, b"private failure")
    assert router.route(QUESTION) == UNKNOWN


def test_no_io_on_missing_binding_denial_or_cancellation(api, tmp_path):
    url, handler = api
    assert build(Settings(), tmp_path, url, "fixture").route(QUESTION) == UNKNOWN
    for opts in ({"intents": ["grocy.list"]}, {"languages": ["en"]}, {"integrations": ["clock"]}):
        settings = Settings.parse({"list_id": 2, **opts})
        assert build(settings, tmp_path, url, "fixture").route(QUESTION) is None
    router = build(Settings(list_id=2), tmp_path, url, "fixture")
    assert router.route(QUESTION, Request("one", lambda: True)) is None
    assert handler.calls == []


@pytest.mark.parametrize(
    "text",
    [
        "Steht was auf der Einkaufsliste?",
        "Ist irgendwas auf meiner Einkaufsliste?",
        "Is there something on my shopping list?",
        "Is anything on the shopping list?",
        "Steht Tee nicht auf der Einkaufsliste?",
        "Steht Tee und Reis auf der Einkaufsliste?",
        "Ist Tee auf der Einkaufsliste für morgen?",
        "Steht auf der Einkaufsliste?",
        "Steht Tee auf der Einkaufsliste und lösche ihn",
        "Is milk or tea on my shopping list?",
        "Is tea on my shopping list for today?",
        "Is tea not on my shopping list?",
        "Please add tea to my shopping list",
    ],
)
def test_not_membership(text):
    hit = recognize(text, compile_packs()).candidate
    assert not hit or hit.intent.name != "grocy.contains"


def test_teaching_requires_product_and_previews_without_execution(tmp_path, capsys):
    profile = ["--profile", str(tmp_path)]
    teach = [
        *profile,
        "teach",
        "--language",
        "de",
        "--intent",
        "grocy.contains",
        "--pack",
        "probe",
        "--id",
        "probe.check",
        "--accept-private-read-risk",
        "--save",
        "--sentence",
    ]
    assert main([*teach, "Listencheck bitte"]) == 2
    assert main([*teach, "Listencheck für {product} bitte"]) == 0
    capsys.readouterr()
    assert main([*profile, "test", "--voice", "Listencheck für grünen Tee bitte"]) == 0
    preview = json.loads(capsys.readouterr().out)
    assert preview["intent"] == "grocy.contains"
    assert "no action" in preview["execution"]
