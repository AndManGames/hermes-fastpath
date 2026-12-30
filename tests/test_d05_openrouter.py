import json
from decimal import Decimal
from pathlib import Path

import pytest

from benchmarks.d05.analyze import report
from benchmarks.d05.gateway_probe import simulate
from benchmarks.d05.live import run
from benchmarks.d05.openrouter import (
    FULL_MICRO,
    MAIN_PROMPT,
    PILOT_MICRO,
    Meter,
    accounting,
    check_funds,
    payload,
    verify_route,
)
from benchmarks.d05.pilot import MODEL, PROMPT, Stop, schemas
from benchmarks.d05.plan import schedule


@pytest.mark.parametrize("bad", ["retry", "auxiliary", "route", "timeout", "duplicate", "no_usage"])
def test_meter_stops_without_refund(tmp_path, bad):
    path = tmp_path / "events.jsonl"
    row = next(schedule("pilot"))
    body = dict(
        model=MODEL,
        tools=schemas(),
        messages=[dict(role="developer", content=PROMPT), dict(role="user", content=row["text"])],
    )

    def transport(wire):
        assert "reserved" in path.read_text(encoding="utf8")
        if bad == "timeout":
            raise TimeoutError
        if bad == "no_usage":
            return {}
        return simulate(wire)

    with path.open("x", encoding="utf8") as journal:
        meter = Meter(journal)
        meter.begin(row)
        if bad == "auxiliary":
            body["tools"] = []
        if bad == "route":
            body["model"] = "auto"
        if bad in ("retry", "duplicate"):
            meter.request(body, [], None, transport)
        if bad == "duplicate":
            body["messages"] = body["messages"] + [dict(role="assistant"), dict(role="tool")]
        with pytest.raises((Stop, TimeoutError, KeyError)):
            meter.request(body, [], None, transport)
        assert meter.failed and len(meter.starts) == (0 if bad in ("auxiliary", "route") else 1)
        with pytest.raises(Stop):
            meter.request(body, [], None, transport)


def test_reconcile_pilot_01():
    root = Path(__file__).resolve().parents[1] / "benchmarks/d05/pilot-01"

    def load(name):
        return [json.loads(line) for line in (root / name).read_text(encoding="utf8").splitlines()]

    rows = load("trials.jsonl")
    calls = load("usage.jsonl")
    result = report(rows, "pilot")
    assert result["families"]["stock"]["paired"]["excluded"] == ["1-stock"]
    assert result["families"]["list"]["paired"]["excluded"] == ["1-list"]
    assert [c["call"] for c in calls] == list(range(1, 15))
    assert sum(Decimal(c["cost_usd"]) for c in calls) == Decimal("0.00298149")
    assert sum(r["main_calls"] for r in rows) == len(calls)
    for i, row in enumerate(rows, 1):
        group = [c for c in calls if c["trial"] == i]
        assert len(group) == row["main_calls"]
        for field in ("input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens"):
            assert sum(c[field] for c in group) == row[field]


def test_pinned_request():
    body = json.loads(payload([dict(role="user", content="Read my shopping list.")]))
    assert body["model"] == MODEL and "models" not in body
    assert body["provider"]["only"] == ["azure"] and not body["provider"]["allow_fallbacks"]
    assert body["provider"]["max_price"] == dict(prompt=0.25, completion=2, request=0)
    assert "temperature" not in body and body["max_completion_tokens"] == 256
    with pytest.raises(Stop):
        payload([dict(role="user", content="x" * 8192)])


def test_pricing():
    e = dict(
        name="Azure | " + MODEL,
        tag="azure",
        context_length=400000,
        status=0,
        supported_parameters=["tools", "tool_choice", "reasoning", "max_completion_tokens"],
        supports_tool_choice=dict(auto=True),
        pricing=dict(prompt="0.00000025", completion="0.000002"),
    )
    data = dict(id="openai/gpt-5-mini", endpoints=[e])
    verify_route(data)
    with pytest.raises(Stop):
        verify_route(data | dict(endpoints=[e | dict(context_length=400001)]))
    e["pricing"]["request"] = "0.01"
    with pytest.raises(Stop):
        verify_route(data)


def test_main_carries_pilot_spend_and_halts_before_dispatch(tmp_path):
    prior = Decimal("0.00298149")
    key = dict(usage=prior, limit=None, limit_remaining=None, limit_reset=None)
    check_funds(key, Decimal("0.37"), "main")
    with pytest.raises(Stop):
        check_funds(key | dict(usage=0), Decimal("0.37"), "main")
    with (tmp_path / "meter").open("x") as out:
        meter = Meter(out, stage="main")
        assert len(meter.rows) == 108 and meter.spent_micro == prior * 1_000_000
        row = meter.rows[0]
        meter.begin(row)
        meter.spent_micro = 250_000 - FULL_MICRO + 1
        messages = [
            dict(role="developer", content=MAIN_PROMPT),
            dict(role="user", content=row["text"]),
        ]
        with pytest.raises(Stop):
            meter.request(
                dict(model=MODEL, tools=schemas(), messages=messages), [], None, pytest.fail
            )
        assert not meter.starts and meter.failed


def test_no_implicit_provider_or_ci_execution(monkeypatch):
    # No transport method may be reached, even with synthetic credentials.
    monkeypatch.setenv("D05_OPENROUTER_API_KEY", "fixture")
    monkeypatch.setenv("CI", "true")
    with pytest.raises(Stop):
        run(None, authorize_main=True, max_micro_usd=250_000)
    monkeypatch.delenv("CI")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    with pytest.raises(Stop):
        run(None)
    with pytest.raises(Stop):
        run(None, authorize_main=True, max_micro_usd=250_001)
    monkeypatch.delenv("D05_OPENROUTER_API_KEY")
    with pytest.raises(Stop):
        run(None, authorize_main=True, max_micro_usd=250_000)


def test_key_limit():
    key = dict(usage=0, limit_reset=None, limit=Decimal(".25"), limit_remaining=Decimal(".25"))
    check_funds(key, Decimal(".38"))
    assert FULL_MICRO == 100512 and PILOT_MICRO == 159392
    unlimited = key | dict(limit=None, limit_remaining=None)
    check_funds(unlimited, Decimal("0.38"))
    with pytest.raises(Stop):
        check_funds(unlimited, Decimal("0.159391"))
    for change in (
        dict(limit_remaining=None),
        dict(limit_reset="daily"),
        dict(usage=0.01),
        dict(limit=0.5, limit_remaining=0.5),
        dict(limit=0.01, limit_remaining=0.01),
    ):
        with pytest.raises(Stop):
            check_funds(key | change, Decimal("1"))


def test_reasoning_is_subset():
    reply = dict(
        provider="Azure",
        model=MODEL,
        usage=dict(
            prompt_tokens=500,
            completion_tokens=200,
            total_tokens=700,
            completion_tokens_details=dict(reasoning_tokens=150),
            cost="0.000525",
        ),
    )
    counts = accounting(reply)
    assert counts["output_tokens"] == 200 and counts["reasoning_tokens"] == 150
    assert counts["cached_tokens"] is None
    with pytest.raises(Stop):
        accounting(reply | dict(provider="other"))
    with pytest.raises(Stop):
        accounting(reply | dict(usage=reply["usage"] | dict(cost="0.003")))
