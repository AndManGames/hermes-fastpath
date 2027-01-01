"""Offline checks at both authorization boundaries. No service or account required."""

import json
import sys
from contextlib import closing
from dataclasses import replace
from time import monotonic

import pytest
from fastpath import writer
from fastpath.admission import Admissions, Receipt
from fastpath.config import Settings
from fastpath.core import Request

from mutation.gate import Refuse, ledger, mark, provision, reserve
from mutation.service import authorize, listener, unique
from mutation.usage import summarize

OPTIONS = dict(list_id=2, senders=["fixture"], chats=["fixture"], writer_actions=["add"])
TEXT = "Setze zwei Packungen Reis auf die Einkaufsliste."
SOURCE = ("gadget", "fixture", "fixture")


@pytest.mark.parametrize(
    "address,uid,inode,allowed",
    [
        ("0100007F", 0, 10, True),
        ("00000000", 0, 10, False),
        ("010200C0", 0, 10, False),
        ("0100007F", 1000, 10, False),
        ("0100007F", 0, 0, False),
    ],
)
def test_listener_requires_root_owned_ipv4_loopback(monkeypatch, address, uid, inode, allowed):
    from pathlib import Path

    def table(path):
        assert path.as_posix().startswith("/proc/net/tcp")
        word = int.from_bytes(bytes.fromhex(address), "little")
        local = word.to_bytes(4, sys.byteorder).hex().upper()
        return f"header\n0: {local}:1F90 remote 0A queues timer retry {uid} timeout {inode}\n"

    monkeypatch.setattr(Path, "read_text", table)
    if allowed:
        assert listener(8080) == str(inode)
    else:
        with pytest.raises(Refuse):
            listener(8080)


@pytest.mark.parametrize("count", [0, 2])
def test_listener_refuses_missing_or_ambiguous_endpoint(monkeypatch, count):
    from pathlib import Path

    row = "0: 0100007F:1F90 remote 0A queues timer retry 0 timeout 10\n"
    monkeypatch.setattr(Path, "read_text", lambda path: "header\n" + count * row)
    with pytest.raises(Refuse):
        listener(8080)


def test_local_statistics_never_echo_unknown_messages():
    def line(outcome, unit="fastpath-writer@fixture.service"):
        return json.dumps(
            {"_SYSTEMD_UNIT": unit, "MESSAGE": "FastPath writer: " + outcome, "extra": "private"}
        )

    assert summarize(
        [
            line("verified"),
            line("verified"),
            line("unknown text"),
            line("present", "other.service"),
            b"broken",
            b"null",
        ]
    ) == {"verified": 2, "uncertain": 0}


def test_writer_requires_explicit_scope():
    assert Settings.parse({}).writer_actions == ()
    for change in (
        dict(writes=True),
        dict(writer_actions=True),
        dict(writer_actions=["all"]),
        dict(chats=["other"]),
        dict(senders=[]),
        dict(list_id=True),
        dict(platforms=["web"]),
        dict(integrations=["clock"]),
        dict(languages=["en"]),
    ):
        with pytest.raises(ValueError):
            Settings.parse(OPTIONS | change)


@pytest.mark.parametrize(
    "action,command",
    [
        ("add", "setze 2 packungen reis auf die einkaufsliste"),
        ("remove", "entferne eine packung reis von der einkaufsliste"),
        ("purchase", "buche eine packung reis als einkauf"),
        ("consume", "buche 3 packungen reis als verbrauch"),
    ],
)
def test_broker_actions_are_independent(action, command):
    cfg = {"list": 2, "source": "a" * 64}
    for actions in (None, [], ["unknown"], "add", ["remove" if action == "add" else "add"]):
        with pytest.raises(Refuse):
            authorize(dict(cfg, actions=actions), command)
    assert authorize(dict(cfg, actions=[action]), command) == action
    with pytest.raises(Refuse):
        json.loads('{"list":1,"list":2}', object_pairs_hook=unique)


@pytest.mark.parametrize(
    "bad", [{"product": 8}, {"product_id": 0}, {"product_id": True}, {"aliases": {"reis": False}}]
)
def test_invalid_pins_never_expand_list_scope(bad):
    cfg = {"list": 2, "source": "a" * 64, "actions": ["add"]}
    with pytest.raises(Refuse):
        authorize(cfg | bad, "setze 2 packungen reis auf die einkaufsliste")


@pytest.mark.parametrize("response", [b"removed", b"consumed", b"absent", b"unexpected"])
def test_wrong_operation_response_is_uncertain(monkeypatch, response):
    gate = Admissions(Settings.parse(OPTIONS))
    receipt = Receipt(SOURCE, "token", None, monotonic() + 30)
    monkeypatch.setattr(writer, "SOCKET", type("Fixture", (), {"is_socket": lambda self: True})())
    monkeypatch.setattr(writer, "exchange", lambda payload: response)
    assert (
        writer.shopping_change(gate, receipt, TEXT, Request("token", lambda: False))
        == writer.UNKNOWN
    )


def test_admission_denials_and_lost_reply_never_resend(monkeypatch):
    gate = Admissions(Settings.parse(OPTIONS))
    receipt = Receipt(SOURCE, "token", None, monotonic() + 30)
    calls = []

    def lose(payload):
        calls.append(json.loads(payload))
        raise TimeoutError

    monkeypatch.setattr(writer, "exchange", lose)
    monkeypatch.setattr(writer, "SOCKET", type("Fixture", (), {"is_socket": lambda self: True})())

    def send(r=receipt, text=TEXT, cancel=False):
        return writer.shopping_change(gate, r, text, Request("token", lambda: cancel))

    for change in (
        dict(message_id=""),
        dict(remaining=2),
        dict(expires=0),
        dict(source=("gadget", "other", "other")),
    ):
        assert send(replace(receipt, **change)) == writer.REFUSED
    assert send(cancel=True) == writer.REFUSED
    assert send(text=TEXT + "?") == writer.REFUSED
    assert send(text="Buche eine Packung Reis als Einkauf.") == writer.REFUSED
    assert not calls
    assert send() == writer.UNKNOWN
    (payload,) = calls
    assert payload["command"] == "setze 2 packungen reis auf die einkaufsliste"
    assert len(payload["source"]) == len(payload["token"]) == 64


@pytest.mark.parametrize("state", ["reserved", "pending"])
def test_restart_does_not_clear_unresolved_attempt(tmp_path, state):
    path = tmp_path / "journal"
    with pytest.raises(Refuse):
        ledger(path)
    provision(path)
    with closing(ledger(path)) as db:
        assert reserve(db, "first")
        if state == "pending":
            mark(db, "first", "reserved", state)
    with closing(ledger(path)) as db:
        assert not reserve(db, "first") and not reserve(db, "second")
    with pytest.raises(FileExistsError):
        provision(path)
