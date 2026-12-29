"""Opt-in offline Hermes v1.1.1 integration probe. Run in a Hermes Python environment.

Only this test imports host internals. No gateway, account, model or live Grocy is needed.
"""

import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path


class Provider(BaseHTTPRequestHandler):
    requests = []

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/api/show":
            print("Observed /api/show model metadata probe (not inference)")
            self.send_error(404)
            return
        self.requests.append(data)
        if data.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for delta, reason in [
                ({"role": "assistant", "content": "ordinary"}, None),
                ({}, "stop"),
            ]:
                chunk = {
                    "id": "test",
                    "choices": [{"index": 0, "delta": delta, "finish_reason": reason}],
                }
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")
            return
        body = json.dumps(
            {
                "id": "test",
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "ordinary"},
                        "finish_reason": "stop",
                    }
                ],
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def local_only(event, args):
    if event == "socket.connect" and args[1][0] not in ("127.0.0.1", "::1"):
        raise PermissionError("external network disabled in smoke test")


def main(home, mode, base):
    os.environ.update(HERMES_HOME=str(home), HOME=str(home), USERPROFILE=str(home), NO_PROXY="*")
    for key in ("GROCY_URL", "GROCY_API_KEY", "HERMES_PROFILE"):
        os.environ.pop(key, None)
    sys.addaudithook(local_only)
    os.environ.update(GROCY_URL=base, GROCY_API_KEY="fixture")
    home.mkdir(parents=True, exist_ok=True)
    (home / ".env").write_text(f"GROCY_URL={base}\nGROCY_API_KEY=fixture\n", encoding="utf8")
    name = "hermes-fastpath"
    source = Path(__file__).resolve().parents[1] / "plugin" / name
    install = home / "plugins" / name
    install.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, install)

    # Seed a real immutable profile revision before Hermes discovers the plugin.
    sys.path.insert(0, str(source))
    from fastpath.storage import Store

    data_dir = home / "plugin-data" / name
    store = Store(data_dir)
    draft = store.draft()
    draft.packs["smoke_personal"] = {
        "schema": 1,
        "id": "smoke_personal",
        "revision": 1,
        "language": "en",
        "rules": [
            {
                "id": "smoke_personal.list",
                "intent": "grocy.list",
                "sentence": "read our household shopping basket",
            }
        ],
    }
    draft.packs["other"] = dict(
        schema=1,
        id="other",
        revision=1,
        language="de",
        rules=[dict(id="other.clock", intent="clock.time", sentence="uhrzeit aus dem testprofil")],
    )
    draft.disabled.add("other.clock")
    store.save(draft)
    active_revision = store.activate(draft.token)
    assert store.active().base == active_revision

    # Exercise the installed package's actual CLI against the same profile store.
    preview_env = os.environ.copy()
    preview_env["PYTHONPATH"] = str(install) + os.pathsep + preview_env.get("PYTHONPATH", "")
    preview = subprocess.run(  # noqa: S603 - fixed CLI command against disposable profile data
        [
            sys.executable,
            "-m",
            "fastpath",
            "--profile",
            str(home),
            "test",
            "read our household shopping basket",
        ],
        cwd=install,
        env=preview_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert preview.returncode == 0, preview.stderr
    assert '"intent": "grocy.list"' in preview.stdout
    assert store.active().base == active_revision

    (home / "config.yaml").write_text(
        f"plugins:\n  enabled: [{name}]\n  isolation: {mode}\n  entries:\n    {name}:\n      settings:\n        options:\n          integrations: [calculator, clock, grocy]\n          list_id: 2\n",
        encoding="utf8",
    )
    from agent.turn_context import PRE_LLM_BLOCK_EXIT_REASON, PRE_LLM_BLOCK_WITHHELD_PROMPT
    from delivery_probe import probe
    from gateway.session_context import clear_session_vars, set_session_vars
    from hermes_cli import plugins
    from hermes_cli.lifecycle import ainvoke_hook
    from persistence_assembly import open_persistence, profile_scope
    from run_agent import AIAgent

    plugins.discover_plugins(force=True)
    manager = plugins.get_plugin_manager()
    assert name not in manager.failed_loads(), manager.failed_loads()
    server = HTTPServer(("127.0.0.1", 0), Provider)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    source = dict(platform="gadget", chat_id="fixture", user_id="fixture", chat_type="dm")
    tokens = set_session_vars(**source, session_key="route", session_id="smoke")
    try:
        with open_persistence(profile_scope(home=home)) as store:
            deltas = []
            agent = AIAgent(
                stream_delta_callback=deltas.append,
                api_key="fixture",
                base_url=f"http://127.0.0.1:{server.server_port}/v1",
                provider="openai-compat",
                model="test-model",
                max_iterations=1,
                enabled_toolsets=[],
                quiet_mode=True,
                skip_context_files=True,
                skip_memory=True,
                save_trajectories=False,
                platform="gadget",
                session_id="smoke",
                session_db=store,
                persistence=store,
            )

            def run(msg, history, mid):
                deltas.clear()
                asyncio.run(
                    ainvoke_hook(
                        "post_gateway_admission",
                        session_key="route",
                        platform="gadget",
                        source=source,
                        message_id=mid,
                        text="" if "\n" in msg else msg,
                    )
                )
                return agent.run_conversation(msg, conversation_history=history, task_id=mid)

            result = run('"Was ist zwei plus zwei?"\n[User sent audio: fixture.wav]', [], "one")
            assert result["final_response"] == "Das Ergebnis ist 4.", result["final_response"]
            assert result["turn_exit_reason"] == PRE_LLM_BLOCK_EXIT_REASON
            assert not Provider.requests and result["api_calls"] == 0, (
                result["api_calls"],
                [list(d) for d in Provider.requests],
            )
            print(f"{mode}: SDK veto returned 4, zero inference requests")
            probe(result, deltas, "block")
            result = run(
                '"Was steht auf meiner Einkaufsliste?"\n[User sent audio: fixture.wav]',
                result["messages"],
                "list",
            )
            assert "Tea" in result["final_response"], result["final_response"]
            assert not Provider.requests and result["api_calls"] == 0
            print("Synthetic Grocy list returned tea without inference")
            personal = run(
                '"read our household shopping basket"\n[User sent audio: fixture.wav]',
                result["messages"],
                "personal-pack",
            )
            assert "Tea" in personal["final_response"], personal["final_response"]
            assert personal["turn_exit_reason"] == PRE_LLM_BLOCK_EXIT_REASON
            assert not Provider.requests and personal["api_calls"] == 0
            print(
                f"Activated Store revision {active_revision[:12]} reached the Hermes read action without inference"
            )
            result = personal
            for number, (command, expected) in enumerate(
                [
                    ("Liest mir die Einkaufsliste vor.", "Tea"),
                    ("Das ist 2 plus 2.", "Das Ergebnis ist 4."),
                    ("Was ist 5 x 7?", "Das Ergebnis ist 35."),
                    ("Was ist 100 geteilt durch 4?", "Das Ergebnis ist 25."),
                    ("Wie spät ist es?", "Uhr."),
                    ("Welches Datum haben wir?", "Heute ist der"),
                    ("Welcher Wochentag ist heute?", "Heute ist "),
                    ("Wie viel Milch haben wir auf Lager?", "Milch"),
                    ("What's on my shopping list?", "On your shopping list: 1 box “Tea”."),
                    ("Read my shopping list.", "On your shopping list: 1 box “Tea”."),
                    ("What is 2 plus 2?", "The result is 4."),
                    ("What is 5 times 7?", "The result is 35."),
                    ("What is 20% of 80?", "The result is 16."),
                    ("What time it is.", "It is "),
                    ("What is today's date?", "Today is "),
                    ("What day of the week is it?", "Today is "),
                ]
            ):
                result = run(
                    f'"{command}"\n[User sent audio: fixture.wav]',
                    result["messages"],
                    f"replay-{number}",
                )
                assert expected in result["final_response"], command
                assert result["turn_exit_reason"] == PRE_LLM_BLOCK_EXIT_REASON
                assert not Provider.requests and result["api_calls"] == 0
            print(
                "Nine German and eight English acceptance requests plus a control vetoed without inference"
            )
            next_result = run(
                '"Was ist die Hauptstadt von Italien?"\n[User sent audio: fixture.wav]',
                result["messages"],
                "two",
            )
            assert len(Provider.requests) == 1 and next_result["final_response"] == "ordinary", (
                next_result["final_response"]
            )
            probe(next_result, deltas, "fallback")
            wire = json.dumps(Provider.requests[0]["messages"], ensure_ascii=False)
            assert "Das Ergebnis ist 4." in wire and PRE_LLM_BLOCK_WITHHELD_PROMPT in wire
            assert "zwei plus zwei" not in wire
            assert "Was ist 5 x 7" not in wire and "household shopping basket" not in wire
            assert "Was ist die Hauptstadt von Italien?" in wire
            assert wire.count("Das Ergebnis ist 35.") == 1
            assert wire.count("Was ist die Hauptstadt von Italien?") == 1
            final = run(
                '"Warum ist der Himmel blau?"\n[User sent audio: fixture.wav]',
                next_result["messages"],
                "three",
            )
            assert len(Provider.requests) == 2 and final["final_response"] == "ordinary"
            english = run(
                '"Why is the sky blue?"\n[User sent audio: fixture.wav]', final["messages"], "four"
            )
            assert len(Provider.requests) == 3 and english["final_response"] == "ordinary"
            print(
                "Three ordinary turns reached loopback provider once each; placeholder and assistant reply replayed"
            )
    finally:
        clear_session_vars(tokens)
        server.shutdown()
        server.server_close()
        manager.unload()
        if mode == "host":
            manager._plugin_host().shutdown()


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from loopback import server as fake_grocy

    with (
        tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp,
        fake_grocy() as (base, api),
    ):
        api.entries.append(
            {"id": 9, "product_id": 8, "shopping_list_id": 2, "done": 0, "amount": 1}
        )
        milk = {"id": 12, "name": "Milch", "qu_id_stock": 2}
        api.rows["objects/products"].append(milk)
        api.rows["stock/products/12"] = {
            "product": milk,
            "quantity_unit_stock": {"id": 2, "name": "Liter"},
            "stock_amount": 1,
        }
        main(Path(temp), "host" if "--host" in sys.argv else "in_process", base)
