"""Exercise grading, sanitization and paired summaries without invoking the live runner."""

from decimal import Decimal
from pathlib import Path

import pytest

from benchmarks.d05.analyze import report
from benchmarks.d05.ledger import assemble, export, load, review, save
from benchmarks.d05.plan import template
from benchmarks.d05.plots import coverage, paired


def test_main_01_artifacts():
    root = Path(__file__).resolve().parents[1] / "benchmarks/d05/main-01"
    rows = load(root / "trials.jsonl")
    calls = load(root / "usage.jsonl")
    result = report(rows, "main")
    assert result["supported"]["paired"]["both_correct"] == 50
    assert result["families"]["control"]["paired"]["both_correct"] == 4
    assert [r["call"] for r in calls] == list(range(1, 99))
    assert sum(Decimal(c["cost_usd"]) for c in calls) == Decimal("0.01616736")
    assert sum(r["main_calls"] for r in rows) == len(calls)
    for i, r in enumerate(rows, 1):
        group = [c for c in calls if c["trial"] == i]
        assert len(group) == r["main_calls"]
        assert sum(c["tool"] is not None for c in group) == r["tool_calls"]
        for field in ("input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens"):
            assert sum(c[field] for c in group) == r[field]
    assert paired(rows) == (root / "paired.svg").read_text(encoding="utf8")
    assert coverage(result["illustrative_projection_B_minus_A"]) == (
        root / "coverage.svg"
    ).read_text(encoding="utf8")


def synthetic():
    events = []
    call = 0
    for i, r in enumerate(template("main")):
        local = r["arm"] == "A" and r["family"] != "control"
        events.append(dict(index=i, event="assigned", arm=r["arm"], family=r["family"]))
        if not local:
            call += 1
            events.append(dict(index=i, event="reserved", call=call))
            events.append(
                dict(
                    index=i,
                    event="reported",
                    call=call,
                    input_tokens=10,
                    output_tokens=2,
                    cached_tokens=None,
                    reasoning_tokens=1,
                    cost_usd="0.00001",
                )
            )
        events.append(
            dict(
                index=i,
                event="response",
                response_ms=10 if local else 100,
                received_utc="2026-01-01T00:00:00Z",
                recognition="hit" if local else None,
                execution="local" if local else "standard",
                tool_calls=0,
                tool_names=[],
                grocy_gets=0,
                extra="do-not-export",
            )
        )
        events.append(
            dict(
                index=i,
                event="finished",
                main_calls=int(not local),
                auxiliary_calls=0,
                retry_calls=0,
            )
        )
    events.append(dict(index=107, event="reconciled", cost_usd="0.00058"))
    return events


def test_offline_review_export(tmp_path):
    out = tmp_path / "public"
    out.mkdir()
    save(tmp_path / "assigned.jsonl", template("main"))
    save(tmp_path / "events.jsonl", synthetic())
    save(
        tmp_path / "grading-private.jsonl",
        [
            dict(index=i, answer="do-not-export", ready_utc="2026-01-01T00:00:01Z")
            for i in range(108)
        ],
    )
    review(tmp_path)
    cards = load(tmp_path / "cards-private.jsonl")
    assert len(cards) == 108 and all("arm" not in c and "index" not in c for c in cards)
    save(tmp_path / "grades-private.jsonl", ["correct"] * 108)
    export(tmp_path, out)
    assert all("do-not-export" not in f.read_text(encoding="utf8") for f in out.iterdir())
    rows = load(out / "trials.jsonl")
    assert rows[1]["cached_tokens"] is None
    summary = report(rows, "main")
    assert summary["supported"]["paired"]["assigned"] == 50
    assert summary["supported_without_first_pair"]["paired"]["assigned"] == 49
    assert all(v["paired"]["assigned"] == 25 for v in summary["supported_by_order"].values())
    assert paired(rows).count("<title>") == len(rows)
    assert "Illustrative" in coverage(summary["illustrative_projection_B_minus_A"])
    with pytest.raises(FileExistsError):
        export(tmp_path, out)


def test_unknown_bill_and_unverified_tool_block_export():
    events = synthetic()
    grades = dict.fromkeys(range(108), "correct")
    for key, value in [("cost_usd", "0"), ("event", "halted")]:
        with pytest.raises(ValueError):
            assemble([*events[:-1], events[-1] | {key: value}], grades)
    events[1].update(tool_names=["unknown"], tool_calls=1)
    with pytest.raises(ValueError):
        assemble(events, grades)
