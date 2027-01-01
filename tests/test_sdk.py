"""Optional SDK contract suite. No live profile, gateway or HTTP required."""

import importlib
import re

import pytest

pytest.importorskip("hermes_sdk")
from hermes_sdk import gateway, turn
from hermes_sdk.services import SessionOrigin
from hermes_sdk.testing import FakeServices, FakeSession, TestHost

adapter = importlib.import_module("plugin.hermes-fastpath")


def host(options=None, platform="gadget", secrets=None, data_dir=None, **kwargs):
    session = FakeSession(
        "s", key="route", origin=SessionOrigin(platform, "room", user_id="sender"), **kwargs
    )
    services = FakeServices(settings={"options": options or {}}, session=session, secrets=secrets)
    if data_dir is not None:
        services._data_dir = data_dir  # SDK test double exposes a read-only property.
    return TestHost(adapter.plugin, services=services)


def fire(h, text, *, admit=True, platform="gadget", **fields):
    if admit:
        h.fire_hook(
            gateway.admitted,
            dict(
                platform=platform,
                session_key="route",
                message_id="m",
                text="" if "\n" in text else text,
                source={"chat_id": "room", "user_id": "sender"},
            ),
        )
    return h.fire_hook(
        turn.before_start,
        dict(
            platform=platform,
            user_message=text,
            conversation_history=[],
            session_id="s",
            turn_id="t",
            is_first_turn=True,
            **fields,
        ),
    )


@pytest.mark.parametrize(
    ("command", "reply"),
    [
        ("Liest mir die Einkaufsliste vor.", "Deine Einkaufsliste ist leer."),
        ("Das ist 2 plus 2.", "Das Ergebnis ist 4."),
        ("Was ist 5 x 7?", "Das Ergebnis ist 35."),
    ],
)
def test_voice_acceptance(command, reply):
    from tests.loopback import server

    with (
        server() as (base, _),
        host({"list_id": 2}, secrets={"GROCY_URL": base, "GROCY_API_KEY": "fixture"}) as h,
    ):
        msg = f'"{command}"\n[User sent audio: fixture.wav]'
        assert fire(h, msg) == [{"action": "block", "message": reply}]


@pytest.mark.parametrize("command", ["What time it is.", "What time is it?"])
def test_english_clock_voice_acceptance(command):
    with host() as h:
        msg = f'"{command}"\n[User sent audio: fixture.wav]'
        assert fire(h, msg, admit=False) == [None]
        (block,) = fire(h, msg)
        assert block and block["action"] == "block"
        assert re.fullmatch(r"It is (?:1[0-2]|[1-9]):[0-5][0-9] [AP]M\.", block["message"])
        assert fire(h, msg, admit=False) == [None]


@pytest.mark.parametrize(
    "command",
    [
        "What time it is in London?",
        "I know what time it is.",
        "What time it is and what day is it?",
        "Do not tell me what time it is.",
        "What time it is to add tea to my shopping list?",
    ],
)
def test_clock_alias_is_not_a_substring(command):
    with host() as h:
        assert fire(h, f'"{command}"\n[User sent audio: fixture.wav]') == [None]


def test_contains_requires_admission_and_returns_only_the_requested_item():
    from tests.loopback import server

    with (
        server() as (base, api),
        host({"list_id": 2}, secrets={"GROCY_URL": base, "GROCY_API_KEY": "fixture"}) as h,
    ):
        api.rows["objects/products"][0]["active"] = 1
        api.entries.append(dict(id=1, shopping_list_id=2, product_id=8, amount=1, done=0))
        msg = '"Steht Tea auf der Einkaufsliste?"\n[User sent audio: fixture.wav]'
        assert fire(h, msg, admit=False) == [None]
        assert not api.calls
        assert fire(h, msg) == [
            {"action": "block", "message": "Ja, Tea steht auf deiner Einkaufsliste."}
        ]
        assert len(api.calls) == 3


@pytest.mark.parametrize("verb", ["Stehen", "Sind"])
def test_plural_membership_stays_local_for_both_results(verb):
    from tests.loopback import server

    with (
        server() as (base, api),
        host({"list_id": 2}, secrets={"GROCY_URL": base, "GROCY_API_KEY": "fixture"}) as h,
    ):
        api.rows["objects/products"] = [dict(id=8, name="Nudeln", active=1)]
        msg = f'"{verb} Nudeln auf meiner Einkaufsliste?"\n[User sent audio: fixture.wav]'
        assert fire(h, msg, admit=False) == [None]
        assert not api.calls
        assert fire(h, msg) == [
            {"action": "block", "message": "Nein, Nudeln stehen nicht auf deiner Einkaufsliste."}
        ]
        api.entries.append(dict(id=1, shopping_list_id=2, product_id=8, amount=1, done=0))
        assert fire(h, msg) == [
            {"action": "block", "message": "Ja, Nudeln stehen auf deiner Einkaufsliste."}
        ]
        assert len(api.calls) == 6 and all(method == "GET" for method, _ in api.calls)


def test_unsupported_membership_and_disabled_intents_keep_ordinary_fallback():
    from tests.loopback import server

    with (
        server() as (base, api),
        host({"list_id": 2}, secrets={"GROCY_URL": base, "GROCY_API_KEY": "fixture"}) as h,
    ):
        for question in (
            "Sind Nudeln und Reis auf meiner Einkaufsliste?",
            "Stehen Nudeln nicht auf der Einkaufsliste?",
            "Habe ich Nudeln auf meiner Einkaufsliste?",
        ):
            msg = f'"{question}"\n[User sent audio: fixture.wav]'
            assert fire(h, msg) == [None]
        assert not api.calls
        assert fire(h, "Sind Nudeln gesund?") == [None]
    with host({"list_id": 2, "intents": ["grocy.list"]}) as limited:
        assert fire(limited, "Steht Tee auf der Einkaufsliste?") == [None]


def test_opt_in_gadget_read_failure_is_terminal_without_retry():
    from tests.loopback import server

    with (
        server() as (base, api),
        host(
            {"list_id": 2, "gadget_local_grocy": True},
            secrets={"GROCY_URL": base, "GROCY_API_KEY": "fixture"},
        ) as h,
    ):
        api.failure = (503, b"unavailable")
        for query in (
            "Lies mir die Einkaufsliste vor.",
            "Wie viel Tee haben wir noch?",
            "How much tea do we have in stock?",
        ):
            api.calls.clear()
            assert fire(h, query, admit=False) == [None]
            assert not api.calls
            reply = (
                "I can't verify that right now."
                if query.startswith("How")
                else "Das kann ich gerade nicht zuverlässig feststellen."
            )
            assert fire(h, query) == [{"action": "block", "message": reply}]
            assert api.calls and len(api.calls) == len(set(api.calls))
        assert fire(h, "Wie wird Tee angebaut?") == [None]


def test_local_grocy_scope_is_admitted_gadget_only():
    question = '"Sind Nudeln und Reis auf meiner Einkaufsliste?"\n[User sent audio: fixture.wav]'
    options = {"list_id": 2, "gadget_local_grocy": True}
    with host(options) as h:
        assert fire(h, question, admit=False) == [None]
        assert fire(h, question) == [
            {"action": "block", "message": "Das kann ich nicht eindeutig feststellen."}
        ]
        assert fire(h, "Sind Nudeln gesund?") == [None]
    for limited in (
        {"integrations": ["clock"]},
        {"intents": ["grocy.list"]},
        {"languages": ["en"]},
    ):
        with host(options | limited) as h:
            assert fire(h, question) == [None]
    with host(options | {"platforms": ["telegram"]}, platform="telegram") as h:
        assert fire(h, question, platform="telegram") == [None]


def test_clock_alias_requires_audio_and_enabled_english_clock():
    with host() as h:
        assert fire(h, "What time it is.") == [None]
    for options in (
        {"languages": ["de"]},
        {"integrations": ["calculator"]},
        {"intents": ["clock.date"]},
    ):
        with host(options) as h:
            assert fire(h, '"What time it is."\n[User sent audio: fixture.wav]') == [None]


def test_sdk_legacy_grants_disable_activation(monkeypatch, tmp_path):
    monkeypatch.setenv("FASTPATH_WRITES", "true")
    from tests.loopback import server

    with (
        server() as (base, api),
        host(
            {"writes": True, "list_id": 2, "senders": ["sender"]},
            data_dir=tmp_path,
            secrets={"GROCY_URL": base, "GROCY_API_KEY": "fixture"},
        ) as h,
    ):
        msg = '"Add tea to my shopping list."\n[User sent audio: fixture.wav]'
        assert fire(h, msg) == [None]
        assert fire(h, "What time is it?") == [None]
        assert not api.calls and not list(tmp_path.iterdir())
    with host({"writes": False, "list_id": 2, "senders": ["sender"]}) as h:
        assert "Read-only" in fire(h, msg)[0]["message"]
        assert "Read-only" in fire(h, "Remove tea from my shopping list.")[0]["message"]


def test_sdk_private_diagnostics(caplog):
    with host({"diagnostics": True}) as h, caplog.at_level("INFO"):
        assert fire(h, "secret", admit=False) == [None]
        assert fire(h, "secret", parent_session_id="p") == [None]
        assert fire(h, "secret\n[User sent audio: private.wav]") == [None]
    assert caplog.messages == [
        "FastPath miss reason=missing_admission",
        "FastPath miss reason=ineligible_turn",
        "FastPath miss reason=normalization_failed",
    ]


def test_sdk_uses_persistent_personal_store(tmp_path):
    from fastpath.storage import Store

    from tests.loopback import server

    data_dir = tmp_path / "sdk-profile-data"
    store = Store(data_dir)
    state = store.draft()
    state.packs["sdk_fixture"] = {
        "schema": 1,
        "id": "sdk_fixture",
        "revision": 1,
        "language": "en",
        "rules": [
            {
                "id": "sdk_fixture.list",
                "intent": "grocy.list",
                "sentence": "read our household shopping basket",
            }
        ],
    }
    store.save(state)
    revision = store.activate(state.token)
    assert store.active().base == revision

    with (
        server() as (base, api),
        host(
            {"list_id": 2},
            secrets={"GROCY_URL": base, "GROCY_API_KEY": "fixture"},
            data_dir=data_dir,
        ) as h,
    ):
        api.entries.append(
            {"id": 9, "product_id": 8, "shopping_list_id": 2, "done": 0, "amount": 1}
        )
        (block,) = fire(h, "read our household shopping basket")
        assert block and block["action"] == "block" and "Tea" in block["message"]
        assert store.active().base == revision
        assert (data_dir / "commands-v1" / "state.sqlite").is_file()
        state = store.draft()
        state.disabled.update({"sdk_fixture.list", "en.time-now"})
        store.save(state)
        store.activate(state.token)
        assert fire(h, "what time is it")[0]["action"] == "block"
        with host(data_dir=data_dir) as new, host(data_dir=tmp_path / "other") as other:
            assert fire(new, "what time is it") == [None]
            assert fire(other, "what time is it")[0]["action"] == "block"
        store.rollback()
        assert fire(h, "read our household shopping basket")[0]["action"] == "block"
        for options in (
            {"intents": ["clock.time"]},
            {"senders": ["another"]},
            {"integrations": ["clock"]},
        ):
            with host(
                options, secrets={"GROCY_URL": base, "GROCY_API_KEY": "fixture"}, data_dir=data_dir
            ) as denied:
                assert fire(denied, "read our household shopping basket") == [None]
        (store.root / "state.sqlite").write_bytes(b"corrupted")
        with host(data_dir=data_dir) as invalid:
            assert fire(invalid, "what time is it") == [None]


def test_contract_and_profile_isolation():
    with host() as a, host({"enabled": False}) as b:
        text = '"Was ist zwei plus zwei?"\n[User sent audio: fixture.wav]'
        assert fire(a, text) == [{"action": "block", "message": "Das Ergebnis ist 4."}]
        assert fire(a, text, admit=False) == [None]
        assert fire(b, text) == [None]
        assert fire(a, "What is twenty percent of eighty?") == [
            {"action": "block", "message": "The result is 16."}
        ]
        assert fire(a, "Write a song") == [None]
        assert fire(a, "What time is it?", sender_id="other") == [None]
        assert fire(a, "What time is it?", parent_session_id="p") == [None]
        assert fire(a, "Add milk to my shopping list")[0]["action"] == "block"
    assert not adapter._active


@pytest.mark.parametrize(
    "options",
    [
        {"platforms": ["test"]},
        {"senders": ["another"]},
        {"chats": []},
        {"languages": ["de"]},
        {"enabled": "false"},
        {"intents": ["clock.date"]},
        {"integrations": ["calculator"]},
    ],
)
def test_restrictions(options):
    with host(options) as h:
        assert fire(h, "What time is it?") == [None]


def test_recognition_snapshot_lifetime(monkeypatch, caplog):
    grammar = importlib.import_module("plugin.hermes-fastpath.fastpath.grammar")
    msg = '"Wie spät ist das?"\n[User sent audio: fixture.wav]'
    with host({"voice_opt_ins": ["de.time-das"]}) as enabled, host() as default:
        assert fire(enabled, msg)[0]["action"] == "block"
        assert fire(default, msg) == [None]
        monkeypatch.setattr(grammar, "builtin_bytes", lambda: (b"{bad private resource",))
        with host() as invalid:
            assert fire(invalid, "What time is it?") == [None]
        assert fire(default, "What time is it?")[0]["action"] == "block"
        assert "private resource" not in caplog.text
    assert not adapter._active


def test_purchase_date_is_not_a_whole_list_request():
    from tests.loopback import server

    with (
        server() as (base, api),
        host({"list_id": 2}, secrets={"GROCY_URL": base, "GROCY_API_KEY": "fixture"}) as h,
    ):
        for query in ("Was muss ich heute noch einkaufen?", "What do we still need to buy today?"):
            assert fire(h, query) == [None]
            assert fire(h, f'"{query}"\n[User sent audio: fixture.wav]') == [None]
        assert not api.calls
        assert fire(h, "Which items are still on my shopping list?")[0]["action"] == "block"
        assert api.calls


def test_independent_hours_voice_opt_in():
    text = "Wie viel Uhr ist das?"
    msg = f'"{text}"\n[User sent audio: fixture.wav]'
    with host({"voice_opt_ins": ["de.hours-das"]}) as enabled, host() as default:
        assert fire(enabled, msg)[0]["action"] == "block"
        assert fire(enabled, text) == fire(default, msg) == [None]
        assert fire(enabled, '"Wie spät ist das?"\n[User sent audio: fixture.wav]') == [None]


def test_experimental_opt_in():
    with host(platform="test") as h:
        assert fire(h, "What time is it?", platform="test") == [None]
    with host({"platforms": ["test"]}, platform="test") as h:
        assert fire(h, "What time is it?", platform="test")[0]["action"] == "block"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"delegated_child": True},
        {"turn_origin": "process_notification"},
        {"fork_origin": "side_question"},
    ],
)
def test_not_human_turn(kwargs):
    with host(**kwargs) as h:
        assert fire(h, "What time is it?") == [None]
