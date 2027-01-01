import hashlib
import http.client
import importlib
import json
from pathlib import Path

import pytest

from mutation import service
from mutation.add_only import execute
from mutation.gate import LINES, Refuse
from mutation.remove_one import conditional_remove
from mutation.test_add_only import household  # noqa: F401
from mutation.test_real import ADD, catalog  # noqa: F401


def test_exact_transport_and_sdk(household, monkeypatch):  # noqa: F811
    pytest.importorskip("hermes_sdk")
    from hermes_sdk import gateway, turn
    from hermes_sdk.services import SessionOrigin
    from hermes_sdk.testing import FakeServices, FakeSession, TestHost

    adapter = importlib.import_module("plugin.hermes-fastpath")
    client = importlib.import_module("plugin.hermes-fastpath.fastpath.writer")
    api, cfg, directory, _ = household
    cfg.update(source=hashlib.sha256(b"stick").hexdigest(), port=api.port, key=api.key)
    local = service.LocalGrocy(cfg)
    for method, path, body in [
        ("PUT", LINES, {}),
        ("POST", LINES, {"note": "x"}),
        ("GET", "objects/users", None),
        ("DELETE", LINES + "/1", None),
    ]:
        with pytest.raises(Refuse):
            local.request(method, path, body)
    monkeypatch.setattr(service, "listener", lambda port: 1)
    send = http.client.HTTPConnection.request

    def lab(self, method, url, body=None, headers=None):
        assert self.host == "127.0.0.1" and self.port == api.port
        send(self, method, url, body, headers | {"X-Lab": api.session})

    monkeypatch.setattr(http.client.HTTPConnection, "request", lab)
    monkeypatch.setattr(client, "SOCKET", type("Socket", (), {"is_socket": lambda self: True})())
    calls = []

    def deliver(raw):
        assert b"audio" not in raw and b"stick" not in raw
        path = Path(api.process.args[-1]).parent / "app/data/grocy.db"
        result = execute(
            local,
            directory,
            cfg,
            json.loads(raw),
            remove=lambda *args: conditional_remove(path, cfg, *args),
        )
        calls.append(result)
        return result.encode()

    monkeypatch.setattr(client, "exchange", deliver)
    origin = SessionOrigin("gadget", "stick", user_id="stick")
    session = FakeSession("session", key="route", origin=origin)
    services = FakeServices(
        settings={
            "options": {
                "senders": ["stick"],
                "chats": ["stick"],
                "writer_actions": ["add", "remove", "purchase", "consume"],
                "list_id": cfg["list"],
            }
        },
        session=session,
    )
    with TestHost(adapter.plugin, services=services) as host:
        for mid, text in [
            ("a", ADD),
            ("a", ADD),
            ("b", ADD),
            ("c", ADD.replace(".", "?")),
            ("d", ADD.replace("eine Packung", "zwei Packungen")),
            ("e", ADD.replace("Einkaufsliste", "Einkaufslista")),
            ("f", ADD.replace("Einkaufsliste", "Einkaufs Liste")),
            ("g", ADD.replace("Einkaufsliste", "Einkaufs-Liste")),
            ("h", "Bitte setz eine Packung Testreis auf meine Einkaufsliste."),
            ("i", "Schreib bitte 1 Packung Testreis auf unsere Einkaufsliste!"),
            ("j", "Füge eine Packung Testreis zur Einkaufsliste hinzu."),
            ("k", "Setz bitte keine Packung Testreis auf die Einkaufsliste."),
            ("l", "Füge eine Packung Testreis zur Einkaufsliste hinzu?"),
            ("m", "Schreib eine Packung Testreis und Tee auf meine Einkaufsliste."),
            ("n", "Setz zwei Packungen Testreis auf die Einkaufsliste."),
            ("o", "Schreibe eine Packung Testreis auf die Einkaufsliste, bitte."),
            ("p", "Streich bitte zwei Packungen Testreis von der Einkaufsliste."),
            ("q", "Entferne eine Packung Testreis von der Einkaufsliste?"),
            ("r", "Streich bitte eine Packung Testreis von meiner Einkaufsliste."),
            ("s", "Entferne eine Packung Testreis von der Einkaufsliste."),
            ("t", "Schreib bitte zwei Packungen Testreis auf meine Einkaufsliste."),
            ("u", "Setze 3 Packungen Testreis auf die Einkaufsliste."),
            ("v", "Entferne eine Packung Testreis von der Einkaufsliste."),
            ("w", "Entferne 2 Packungen Testreis von der Einkaufsliste."),
            ("x", "Setze 11 Packungen Testreis auf die Einkaufsliste."),
            ("y", "Setze 1,5 Packungen Testreis auf die Einkaufsliste."),
            ("z", "Streiche zwei Packungen Testreis von der Einkaufsliste."),
        ]:
            host.fire_hook(
                gateway.admitted,
                dict(
                    platform="gadget",
                    session_key="route",
                    message_id=mid,
                    text="",
                    source={"user_id": "stick", "chat_id": "stick"},
                ),
            )
            reply = host.fire_hook(
                turn.before_start,
                dict(
                    platform="gadget",
                    session_id="session",
                    user_message=f'"{text}"\n[User sent audio: test.wav]',
                    conversation_history=[],
                    turn_id="turn",
                    is_first_turn=True,
                ),
            )
            assert reply[0] is not None
            if mid in ("e", "f", "g", "k", "l", "m", "p", "q", "v", "x", "y"):
                assert client.REFUSED in str(reply)
            if mid in ("d", "h", "i", "j", "n", "o", "u"):
                assert client.ANSWERS[b"present"] in str(reply)
            if mid == "r":
                assert client.ANSWERS[b"removed"] in str(reply)
            if mid in ("s", "z"):
                assert client.ANSWERS[b"absent"] in str(reply)
            if mid in ("t", "u", "v"):
                (line,) = api.request("GET", LINES)
                assert float(line["amount"]) == 2
            if mid in ("t", "w"):
                assert "2 Packungen" in str(reply)
    assert calls == ["verified", "blocked"] + ["present"] * 7 + [
        "refused",
        "removed",
        "absent",
        "verified",
        "present",
        "refused",
        "removed",
        "absent",
    ]
    assert not api.request("GET", LINES)
