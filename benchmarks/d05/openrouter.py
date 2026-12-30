"""Read-only OpenRouter preflight and pinned D05 wire contract."""

import json
import os
from decimal import Decimal
from time import monotonic

from .pilot import CAP, INPUT_LIMIT, MODEL, OUTPUT_LIMIT, PROMPT, RESERVATION, Stop, schemas

ALIAS = "openai/gpt-5-mini"
KEY = "D05_OPENROUTER_API_KEY"
# Reserve an entire Azure context for the single outstanding request. Only
# release it after validation and durable accounting of that response.
CONTEXT = 400_000
FULL_MICRO = CONTEXT // 4 + 2 * OUTPUT_LIMIT
PILOT_MICRO = 23 * RESERVATION + FULL_MICRO
PILOT_USD = Decimal("0.00298149")
MAIN_PROMPT = (
    "Answer the question briefly in English. Only for a current time or calendar question, "
    "call utc_now and answer in UTC. For the shopping list call shopping_list. "
    "For product stock call product_stock. Use one tool at most. "
    "For arithmetic and general knowledge answer directly without tools. "
    "Give only the requested facts, with no unsolicited timestamps."
)
ROUTE = dict(
    only=["azure"],
    order=["azure"],
    allow_fallbacks=False,
    require_parameters=True,
    max_price=dict(prompt=0.25, completion=2, request=0),
)


def require(ok):
    if not ok:
        raise Stop("preflight or wire contract failed")


def verify_route(data):
    require(data["id"] == ALIAS)
    endpoints = [e for e in data["endpoints"] if e["tag"] == "azure"]
    require(len(endpoints) == 1)
    e = endpoints[0]
    require(e["name"] == "Azure | " + MODEL and e["status"] == 0)
    require(0 < e["context_length"] <= CONTEXT)
    require(
        {"tools", "tool_choice", "reasoning", "max_completion_tokens"}
        <= set(e["supported_parameters"])
    )
    require(e["supports_tool_choice"]["auto"])
    prices = e["pricing"]
    require(
        Decimal(prices["prompt"]) <= Decimal("0.00000025")
        and Decimal(prices["completion"]) <= Decimal("0.000002")
    )
    require(Decimal(prices.get("input_cache_read", 0)) <= Decimal("0.00000025"))
    require(
        all(
            not Decimal(v)
            for k, v in prices.items()
            if k not in ("prompt", "completion", "input_cache_read", "discount")
        )
    )


def check_funds(key, balance, stage="pilot"):
    require(stage in ("pilot", "main"))
    if stage == "main":
        # One account-wide D05 budget. Never reset spend between stages.
        require(key["usage"] == PILOT_USD and not key["limit_reset"])
        require(key["limit"] is None and key["limit_remaining"] is None)
        require(balance * 1_000_000 >= CAP and PILOT_USD * 1_000_000 + FULL_MICRO < CAP)
        return
    remaining = key["limit_remaining"]
    require(not key["limit_reset"] and key["usage"] == 0 and remaining == key["limit"])
    require(PILOT_MICRO <= CAP and balance * 1_000_000 >= PILOT_MICRO)
    if remaining is not None:
        require(PILOT_MICRO <= remaining * 1_000_000 <= CAP)


def preflight(metadata, stage):
    require(bool(os.getenv(KEY)))
    verify_route(metadata("models/" + MODEL + "/endpoints"))
    key = metadata("key")
    credit = metadata("credits")
    balance = credit["total_credits"] - credit["total_usage"]
    check_funds(key, balance, stage)


def validate_request(body, row, previous, tools):
    require(body["model"] == MODEL and len(previous) < 2)
    expected = sorted(t["function"]["name"] for t in schemas())
    require(sorted(t["function"]["name"] for t in body["tools"]) == expected)
    messages = body["messages"]
    roles = ["developer", "user"] + (["assistant", "tool"] if previous else [])
    require([m["role"] for m in messages] == roles)
    prompt = MAIN_PROMPT if row["stage"] == "main" else PROMPT
    require(prompt in messages[0]["content"] and row["text"] in messages[1]["content"])
    if previous:
        require(len(tools) == 1 and messages[:2] == previous[0]["messages"])
        calls = messages[2]["tool_calls"]
        require(len(calls) == 1 and calls[0]["function"]["name"] == tools[0])
        require(calls[0]["id"] == messages[3]["tool_call_id"])
    else:
        require(not tools)


def payload(messages, encode=None):
    # Never forward caller-selected routing, model, plugins, extra requests or token limits.
    data = dict(
        model=MODEL,
        provider=ROUTE,
        messages=messages,
        tools=schemas(),
        tool_choice="auto",
        stream=False,
        reasoning={"effort": "minimal"},
        max_completion_tokens=OUTPUT_LIMIT,
    )
    wire = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    size = len(wire) if encode is None else len(encode(wire.decode()))
    require(size + 1024 <= INPUT_LIMIT and len(wire) <= 24576)
    return wire


def accounting(reply):
    require(reply["provider"] == "Azure" and reply["model"] in (ALIAS, MODEL))
    usage = reply["usage"]
    inp, out = usage["prompt_tokens"], usage["completion_tokens"]
    reasoning = usage["completion_tokens_details"]["reasoning_tokens"]
    cache = (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
    require(all(type(v) is int for v in (inp, out, reasoning)))
    require(0 < inp <= INPUT_LIMIT and 0 <= reasoning <= out <= OUTPUT_LIMIT)
    require(cache is None or type(cache) is int and 0 <= cache <= inp)
    require(usage["total_tokens"] == inp + out)
    cost = Decimal(str(usage["cost"]))
    require(0 <= cost * 1_000_000 <= RESERVATION)
    return dict(
        input_tokens=inp,
        output_tokens=out,
        reasoning_tokens=reasoning,
        cached_tokens=cache,
        cost_usd=str(cost),
    )


class Meter:
    """Serial guard. Journal before dispatch. A failed call is never refunded."""

    def __init__(self, journal, clock=monotonic, stage="pilot"):
        from .plan import schedule

        self.rows = list(schedule(stage))
        self.clock = clock
        self.journal = journal
        self.starts = []
        self.spent_micro = PILOT_USD * 1_000_000 if stage == "main" else Decimal(0)
        self.last = None
        self.index = -1
        self.failed = False
        self.pending = False

    def record(self, **entry):
        self.journal.write(json.dumps(dict(index=self.index, **entry)) + "\n")
        self.journal.flush()
        os.fsync(self.journal.fileno())

    def begin(self, row):
        require(not self.failed and not self.pending)
        self.failed = True
        now = self.clock()
        self.index += 1
        require(self.index < len(self.rows) and row == self.rows[self.index])
        require(self.last is None or now - self.last >= 30)
        self.last = now
        self.previous = []
        self.tool = None
        self.record(event="assigned", arm=row["arm"], family=row["family"])
        self.pending = True
        self.failed = False

    def request(self, body, tools, encode, transport):
        require(not self.failed and self.pending)
        self.failed = True
        row = self.rows[self.index]
        validate_request(body, row, self.previous, tools)
        if self.previous:
            require(self.tool and self.tool == body["messages"][2]["tool_calls"][0]["id"])
        wire = payload(body["messages"], encode)
        now = self.clock()
        require(now - self.last < 60 and sum(now - t < 60 for t in self.starts) < 4)
        require(len(self.starts) < 2 * len(self.rows) and self.spent_micro + FULL_MICRO <= CAP)
        self.starts.append(now)
        self.record(event="reserved", call=len(self.starts), micro_usd=FULL_MICRO)
        reply = transport(wire)
        counts = accounting(reply)
        self.record(event="reported", call=len(self.starts), **counts)
        self.spent_micro += Decimal(counts["cost_usd"]) * 1_000_000
        require(self.clock() - self.last < 60 and len(reply["choices"]) == 1)
        choice = reply["choices"][0]
        calls = choice["message"].get("tool_calls") or []
        require(len(calls) <= 1 and (not calls or not self.previous))
        require(choice["finish_reason"] == ("tool_calls" if calls else "stop"))
        self.tool = calls[0]["id"] if calls else None
        self.previous.append(body)
        self.failed = False
        return reply

    def finish(self):
        require(not self.failed and self.pending)
        self.failed = True
        require(not self.tool and self.clock() - self.last < 60)
        self.record(
            event="finished", main_calls=len(self.previous), auxiliary_calls=0, retry_calls=0
        )
        self.pending = False
        self.failed = False
