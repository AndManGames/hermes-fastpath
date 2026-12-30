"""Offline Hermes v1.1.1 gateway replay. No OpenRouter client in the gateway."""

import asyncio
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from contextlib import ExitStack
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from queue import Queue
from time import monotonic, sleep
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from benchmarks.d05.openrouter import MAIN_PROMPT, Meter, require  # noqa: E402
from benchmarks.d05.pilot import MODEL, PROMPT, read_tool, schemas  # noqa: E402
from benchmarks.d05.plan import schedule, seed  # noqa: E402
from tests.loopback import server  # noqa: E402


def collect(proc, queue):
    for line in proc.stdout:
        queue.put(json.loads(line))
    queue.put(None)


def close(proc):
    proc.kill()
    proc.wait(timeout=10)


def isolated(live=None, stage="pilot"):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder, ExitStack() as stack:
        workers = {}
        for arm in "AB":
            home = Path(folder) / arm
            home.mkdir()
            env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "PATH") if k in os.environ}
            env.update(
                dict.fromkeys(
                    (
                        "HOME",
                        "USERPROFILE",
                        "HERMES_HOME",
                        "TMP",
                        "TEMP",
                        "APPDATA",
                        "LOCALAPPDATA",
                    ),
                    str(home),
                )
            )
            env["TIKTOKEN_CACHE_DIR"] = str(Path(os.environ["TIKTOKEN_CACHE_DIR"]).resolve())
            proc = stack.enter_context(
                subprocess.Popen(  # noqa: S603
                    [sys.executable, "-IB", str(Path(__file__).resolve()), arm, stage],
                    env=env,
                    cwd=home,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    text=True,
                    encoding="utf8",
                )
            )
            stack.callback(close, proc)
            queue = Queue()
            threading.Thread(target=collect, args=(proc, queue), daemon=True).start()
            workers[arm] = (proc, queue)
        for _, queue in workers.values():
            require(queue.get(timeout=90) == "ready")
        import tiktoken

        encode = tiktoken.get_encoding("o200k_base").encode_ordinary
        total = 0
        total_time = [0]
        if live is None:
            meter = Meter(
                stack.enter_context((Path(folder) / "rehearsal.jsonl").open("x", encoding="utf8")),
                clock=lambda: total_time[0],
                stage=stage,
            )
        else:
            meter = live.meter
        block = None
        for i, row in enumerate(schedule(stage)):
            if live is not None:
                current = row["pair"].split("-")[0]
                if current != block and stage == "main":
                    live.check_clock(current)
                    block = current
                if meter.last is not None:
                    earliest = meter.last + 30.1
                    # Reserve capacity for a possible tool follow-up despite latency jitter.
                    if len(meter.starts) >= 3:
                        earliest = max(earliest, meter.starts[-3] + 60.1)
                    sleep(max(0, earliest - monotonic()))
            meter.begin(row)
            deadline = monotonic() + 60
            proc, queue = workers[row["arm"]]
            print(i, file=proc.stdin, flush=True)
            while True:
                result = queue.get(timeout=max(0, deadline - monotonic()))
                require(result and result["index"] == i)
                if "body" not in result:
                    break
                # Hermes embeds the disposable absolute profile path in its developer prompt.
                # Normalize it identically in both arms; never rewrite user or tool text.
                developer = result["body"]["messages"][0]
                require(developer["role"] == "developer")
                content = developer["content"]
                for path in (Path(folder) / row["arm"], Path.home()):
                    for form in (str(path), path.as_posix()):
                        content = content.replace(form, "<D05_HOME>")
                developer["content"] = content
                transport = simulate if live is None else live.dispatch
                reply = meter.request(result["body"], result["tools"], encode, transport)
                print(json.dumps(reply), file=proc.stdin, flush=True)
            require(result["calls"] == len(meter.previous))
            if live is None:
                local = row["arm"] == "A" and row["family"] != "control"
                expected = TOOL.get(row["family"]) if not local else None
                require(
                    result["recognition"]
                    == ("hit" if local else "miss" if row["arm"] == "A" else "disabled")
                )
                require(result["calls"] == (0 if local else 2 if expected else 1))
                require(result["tools"] == ([expected] if expected else []))
                require(local or result["answer"] == "fixture response")
                require(bool(result["gets"]) == (row["family"] in ("list", "stock")))
            else:
                live.capture(result)
            meter.finish()
            total_time[0] += 30
            total += result["calls"]
            print(
                row["arm"],
                row["family"],
                result["calls"],
                "simulated calls" if live is None else "calls",
                flush=True,
            )
        if live is None:
            require(total == (11 if stage == "pilot" else 98))
        elif stage == "main":
            live.check_clock("end")
        for proc, _ in workers.values():
            require(proc.wait(timeout=25) == 0)


class Decisions(logging.Handler):
    """Observe existing SDK diagnostics, never retain log messages or payloads."""

    decision = None

    def emit(self, record):
        if record.msg == "FastPath miss":
            self.decision = "miss"
        if record.msg == "FastPath %s %s route_ms=%.3f action_ms=%.3f":
            self.decision = "local" if record.args[0] == "hit" else "fallback"


def worker(arm, stage):
    control = sys.stdout
    sys.stdout = sys.stderr
    home = Path.cwd()
    require(
        home == Path(os.environ["HERMES_HOME"]) and home.name == arm and not list(home.iterdir())
    )
    ports = set()

    def guard(event, args):
        if (
            event == "socket.connect"
            and sys._getframe(1).f_code.co_name == "_fallback_socketpair"
            and args[1][0] == "127.0.0.1"
        ):
            return
        if (
            event == "socket.connect" and (args[1][0] != "127.0.0.1" or args[1][1] not in ports)
        ) or event in ("subprocess.Popen", "os.system"):
            raise PermissionError("isolated worker")

    sys.addaudithook(guard)
    with server() as (base, api), HTTPServer(("127.0.0.1", 0), Stub) as http:
        ports.update((urlsplit(base).port, http.server_port))
        seed(api)
        http.control = control
        http.failed = False
        http.row = None
        os.environ.update(
            GROCY_URL=base,
            GROCY_API_KEY="fixture",
            GATEWAY_ALLOW_ALL_USERS="true",
            NO_PROXY="*",
            TZ="UTC",
        )
        name = "hermes-fastpath"
        if arm == "A":
            shutil.copytree(ROOT / "plugin" / name, home / "plugins" / name)
        plugin = dict(
            enabled=[name] if arm == "A" else [],
            isolation="in_process",
            entries={
                name: dict(
                    settings=dict(
                        options=dict(
                            timezone="UTC",
                            platforms=["telegram"],
                            list_id=2,
                            metrics=True,
                            verbose=True,
                        )
                    )
                )
            },
        )
        model = dict(
            provider="custom",
            base_url=f"http://127.0.0.1:{http.server_port}/v1",
            default=MODEL,
            api_key="fixture",
            context_length=400000,
        )
        config = dict(
            model=model,
            plugins=plugin,
            auxiliary={"title_generation": {"model_upgrade_enabled": False}},
            tools={"tool_search": {"enabled": "off"}},
            platform_toolsets={"telegram": ["d05"]},
            agent=dict(max_turns=2),
            streaming=dict(enabled=False),
            memory=dict(memory_enabled=False, user_profile_enabled=False),
        )
        if stage == "main":
            config["onboarding"] = {"profile_build": "off"}
        (home / "config.yaml").write_text(json.dumps(config), encoding="utf8")
        (home / "SOUL.md").write_text(MAIN_PROMPT if stage == "main" else PROMPT, encoding="utf8")
        from gateway.config import Platform
        from gateway.platforms.base import MessageEvent
        from gateway.run import GatewayRunner
        from gateway.session import SessionSource
        from hermes_cli import plugins
        from tools.registry import registry
        from tools.toolsets import TOOLSETS

        plugins.discover_plugins(force=True)
        manager = plugins.get_plugin_manager()
        require((name in manager._plugins) == (arm == "A") and name not in manager.failed_loads())
        tools = []

        def handler(tool):
            def read_fixture(args, **kw):
                tools.append(tool)
                return json.dumps(read_tool(urlsplit(base).port, tool, args))

            return read_fixture

        TOOLSETS["d05"] = dict(
            description="D05", tools=[s["function"]["name"] for s in schemas()], includes=[]
        )
        for s in schemas():
            fn = s["function"]
            registry.register(fn["name"], "d05", fn, handler(fn["name"]))
        threading.Thread(target=http.serve_forever, daemon=True).start()

        async def replay():
            runner = GatewayRunner()
            observer = Decisions()
            logger = logging.getLogger("hermes.fastpath")
            logger.setLevel(logging.INFO)
            logger.addHandler(observer)
            logger.propagate = False
            print(json.dumps("ready"), file=control, flush=True)
            for i, row in enumerate(schedule(stage)):
                if row["arm"] != arm:
                    continue
                require(int(sys.stdin.readline()) == i)
                source = SessionSource(
                    platform=Platform.TELEGRAM, chat_id=str(100 + i // 2), user_id="123"
                )
                event = MessageEvent(text=row["text"], source=source, message_id=str(i + 1))
                http.requests = []
                tools.clear()
                api.calls.clear()
                http.tools = tools
                http.index = i
                http.row = row
                observer.decision = None
                received = datetime.now(UTC).isoformat()
                start = monotonic()
                answer = await asyncio.wait_for(runner._handle_message(event), 60)
                elapsed = monotonic() - start
                http.row = None
                decision = observer.decision
                recognition = (
                    "disabled"
                    if arm == "B"
                    else ("hit" if decision in ("local", "fallback") else decision)
                )
                execution = (
                    decision
                    if decision in ("local", "fallback")
                    else "standard"
                    if http.requests
                    else None
                )
                require(not http.failed and elapsed < 60 and isinstance(answer, str) and answer)
                print(
                    json.dumps(
                        dict(
                            index=i,
                            calls=len(http.requests),
                            received_utc=received,
                            recognition=recognition,
                            execution=execution,
                            tools=tools,
                            gets=len(api.calls),
                            answer=answer,
                            response_ms=elapsed * 1000,
                        )
                    ),
                    file=control,
                    flush=True,
                )

        asyncio.run(replay())
        http.shutdown()
        require(not http.failed)


TOOL = {"time": "utc_now", "date": "utc_now", "stock": "product_stock", "list": "shopping_list"}


def simulate(wire):
    messages = json.loads(wire)["messages"]
    row = next(r for r in schedule("pilot") if r["text"] in messages[1]["content"])
    tool = TOOL.get(row["family"])
    msg = dict(role="assistant", content="fixture response")
    reason = "stop"
    if tool and len(messages) == 2:
        args = {"name": "Tea"} if tool == "product_stock" else {}
        msg = dict(
            role="assistant",
            content=None,
            tool_calls=[
                dict(
                    id="call_d05",
                    type="function",
                    function=dict(name=tool, arguments=json.dumps(args)),
                )
            ],
        )
        reason = "tool_calls"
    return dict(
        id="fixture",
        model=MODEL,
        provider="Azure",
        object="chat.completion",
        choices=[dict(index=0, message=msg, finish_reason=reason)],
        usage=dict(
            prompt_tokens=500,
            completion_tokens=20,
            total_tokens=520,
            cost="0.000165",
            completion_tokens_details=dict(reasoning_tokens=4),
        ),
    )


class Stub(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/api/show":
            self.send_error(404)
            return
        try:
            require(
                not self.server.failed and self.server.row and self.path == "/v1/chat/completions"
            )
            print(
                json.dumps(dict(index=self.server.index, body=body, tools=self.server.tools)),
                file=self.server.control,
                flush=True,
            )
            result = json.loads(sys.stdin.readline())
        except Exception:
            self.server.failed = True
            self.send_error(403)
            return
        self.server.requests.append(body)
        msg = result["choices"][0]["message"]
        reason = result["choices"][0]["finish_reason"]
        data = json.dumps(result).encode()
        if body.get("stream"):
            if msg.get("tool_calls"):
                msg["tool_calls"][0]["index"] = 0
            result["object"] = "chat.completion.chunk"
            result["choices"] = [dict(index=0, delta=msg, finish_reason=reason)]
            data = ("data: " + json.dumps(result) + "\n\ndata: [DONE]\n\n").encode()
        self.send_response(200)
        self.send_header(
            "Content-Type", "text/event-stream" if body.get("stream") else "application/json"
        )
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def offline_only(event, args):
    if event == "socket.connect" and args[1][0] not in ("127.0.0.1", "::1"):
        raise PermissionError("offline replay requires a populated tokenizer cache")


if __name__ == "__main__":
    if len(sys.argv) == 1 or sys.argv[1:] == ["--main"]:
        sys.addaudithook(offline_only)
        isolated(stage="main" if len(sys.argv) > 1 else "pilot")
    else:
        require(
            len(sys.argv) == 3 and sys.argv[1] in ("A", "B") and sys.argv[2] in ("main", "pilot")
        )
        worker(sys.argv[1], sys.argv[2])
