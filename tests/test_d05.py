"""Synthetic ledger tests, not benchmark observations."""

from collections import Counter

import pytest

from benchmarks.d05.analyze import report
from benchmarks.d05.plan import QUESTIONS, template


def ledger(stage="pilot"):
    rows = list(template(stage))
    for r in rows:
        r.update(status="ok", correct=True, response_ms=10 if r["arm"] == "A" else 20)
    return rows


def test_main_balance():
    rows = ledger("main")
    assert len(rows) == 108
    assert len(ledger()) == 12
    for a, b in zip(rows[::2], rows[1::2], strict=True):
        assert a["pair"] == b["pair"] and a["text"] == b["text"] and a["arm"] != b["arm"]
    for family in QUESTIONS:
        n = 2 if family == "control" else 5
        assert Counter(r["arm"] for r in rows[::2] if r["family"] == family) == {"A": n, "B": n}
    for i, r in enumerate(rows):
        if r["family"] == "time" and r["arm"] == "B":
            r["response_ms"] += i
    time = report(rows, "main")["families"]["time"]
    assert time["B"]["response_ms"]["p95"] == max(r["response_ms"] for r in rows)
    assert time["paired"]["median_interval_ms"] is not None


def test_projection_requires_complete_data():
    rows = ledger("main")
    for r in rows:
        hit = r["arm"] == "A" and r["family"] != "control"
        r.update(execution="local" if hit else "standard", main_calls=0 if hit else 1)
    projection = report(rows, "main")["illustrative_projection_B_minus_A"]
    assert projection["main_calls"]["25%"] == 0.25
    assert projection["input_tokens"] is None
    rows[0]["correct"] = False
    assert report(rows, "main")["illustrative_projection_B_minus_A"]["main_calls"] is None


def test_failed_attempts_and_missing_usage():
    rows = ledger()
    rows[0].update(main_calls=0)
    rows[1].update(
        status="timeout", correct=None, response_ms=None, reason="deadline", main_calls=1
    )
    results = report(rows, "pilot")["families"]
    time = results["time"]
    assert time["paired"]["excluded"] == ["1-time"]
    assert time["paired"]["median_B_over_A"] is None
    assert time["paired"]["main_calls"] == dict(paired_n=1, mean_B_minus_A=1)
    assert time["B"]["status"] == {"timeout": 1}
    assert time["B"]["input_tokens"] == dict(known_n=0, known_sum=None)
    assert results["date"]["paired"]["median_B_over_A"] == 2
    assert results["date"]["paired"]["median_interval_ms"] is None


@pytest.mark.parametrize(
    "bad",
    [
        dict(text="changed"),
        dict(status="pending"),
        dict(extra="log"),
        dict(input_tokens=-1),
        dict(correct=1),
        dict(response_ms=float("nan")),
    ],
)
def test_reject_invalid(bad):
    rows = ledger()
    rows[0].update(bad)
    with pytest.raises(ValueError):
        report(rows, "pilot")
    with pytest.raises(ValueError):
        report(ledger()[:-1], "pilot")
