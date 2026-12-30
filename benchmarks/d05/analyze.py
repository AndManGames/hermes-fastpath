"""Read one complete D05 assignment ledger from stdin. Never infer missing usage."""

import argparse
import json
import math
import sys
from collections import Counter
from pathlib import Path
from statistics import mean, median

if __package__:
    from .plan import COUNTS, QUESTIONS, template
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from plan import COUNTS, QUESTIONS, template

STATUSES = ("ok", "refusal", "error", "timeout", "not_run")
REASONS = (
    "quota",
    "provider",
    "gateway",
    "tool",
    "deadline",
    "budget",
    "safety",
    "instrumentation",
    "other",
)


def validate(rows, stage):
    for i, (row, expected) in enumerate(zip(rows, template(stage), strict=True), 1):

        def invalid(i=i):
            raise ValueError(f"Invalid assignment or measurement at row {i}")

        if row.keys() != expected.keys() or any(
            row[k] != v for k, v in expected.items() if v is not None and k != "status"
        ):
            invalid()
        status = row["status"]
        if status not in STATUSES or row["audio_ms"] is not None:
            invalid()
        if row["recognition"] not in (None, "hit", "miss", "disabled", "not_reached"):
            invalid()
        if row["execution"] not in (
            None,
            "local",
            "standard",
            "fallback",
            "refusal",
            "failed",
            "not_reached",
        ):
            invalid()
        if row["arm"] == "B" and (
            row["recognition"] not in (None, "disabled", "not_reached")
            or row["execution"] in ("local", "fallback")
        ):
            invalid()
        if row["arm"] == "A" and row["recognition"] == "disabled":
            invalid()
        if status == "not_run" and any(
            row[k] is not None for k in (*COUNTS, "recognition", "execution")
        ):
            invalid()
        if status in ("ok", "refusal"):
            ms = row["response_ms"]
            if type(ms) not in (float, int) or not 0 < ms <= 60000 or row["reason"] is not None:
                invalid()
            if type(row["correct"]) is not bool or (status == "refusal" and row["correct"]):
                invalid()
        elif (
            row["reason"] not in REASONS
            or row["response_ms"] is not None
            or row["correct"] is not None
        ):
            invalid()
        for k in COUNTS:
            n = row[k]
            if n is not None and (type(n) is not int or n < 0):
                invalid()
        if (
            None not in (row["reasoning_tokens"], row["output_tokens"])
            and row["reasoning_tokens"] > row["output_tokens"]
        ):
            invalid()
        if (
            None not in (row["cached_tokens"], row["input_tokens"])
            and row["cached_tokens"] > row["input_tokens"]
        ):
            invalid()


def distribution(values):
    data = sorted(values)
    n = len(data)
    return dict(
        n=n, p50=median(data) if n else None, p95=data[math.ceil(0.95 * n) - 1] if n else None
    )


def summary(rows):
    output = {}
    for key in ("status", "recognition", "execution", "correct", "reason"):
        output[key] = Counter("unknown" if r[key] is None else str(r[key]) for r in rows)
    output["assigned"] = len(rows)
    output["response_ms"] = distribution(
        [r["response_ms"] for r in rows if r["response_ms"] is not None]
    )
    for key in COUNTS:
        known = [r[key] for r in rows if r[key] is not None]
        output[key] = dict(known_n=len(known), known_sum=sum(known) if known else None)
    return output


def matched(pairs):
    valid = [(a, b) for a, b in pairs if a["correct"] and b["correct"]]
    delta = sorted(b["response_ms"] - a["response_ms"] for a, b in valid)
    n = len(delta)
    # Central sign-test interval with at least 95% nominal coverage.
    k = max(
        (
            i
            for i in range(1, n // 2 + 1)
            if 2 * sum(math.comb(n, j) for j in range(i)) <= 0.05 * 2**n
        ),
        default=0,
    )
    result = dict(
        assigned=len(pairs),
        both_correct=n,
        excluded=[a["pair"] for a, b in pairs if not (a["correct"] and b["correct"])],
        median_B_minus_A_ms=median(delta) if n else None,
        median_interval_ms=[delta[k - 1], delta[-k]] if k else None,
        median_B_over_A=median(b["response_ms"] / a["response_ms"] for a, b in valid)
        if n
        else None,
    )
    for key in COUNTS:
        differences = [b[key] - a[key] for a, b in pairs if None not in (a[key], b[key])]
        result[key] = dict(
            paired_n=len(differences), mean_B_minus_A=mean(differences) if differences else None
        )
    return result


def compare(group):
    # Only called after strict schedule validation. Preserve assignments on fallback.
    arms = {arm: [r for r in group if r["arm"] == arm] for arm in "AB"}
    pairs = list(zip(arms["A"], arms["B"], strict=True))
    if any(a["pair"] != b["pair"] for a, b in pairs):
        raise ValueError("mismatched pair")
    return dict(A=summary(arms["A"]), B=summary(arms["B"]), paired=matched(pairs))


def report(rows, stage):
    validate(rows, stage)
    out = dict(stage=stage, channel="text", families={})
    for family in QUESTIONS:
        out["families"][family] = compare([r for r in rows if r["family"] == family])
    if stage == "main":
        supported = [r for r in rows if r["family"] != "control"]
        out["supported"] = compare(supported)
        out["supported_without_first_pair"] = compare(supported[2:])
        out["supported_by_order"] = {}
        for first in "AB":
            selected = [r for i, r in enumerate(supported) if supported[i - i % 2]["arm"] == first]
            out["supported_by_order"][first + "_first"] = compare(selected)
        out["illustrative_projection_B_minus_A"] = projection(rows)
    return out


def projection(rows):
    # Use means, never a weighted sum of medians or percentiles.
    result = {}
    for key in ("response_ms", "main_calls", "input_tokens", "output_tokens"):
        if any(
            r[key] is None
            or not r["correct"]
            or (
                r["arm"] == "A"
                and r["execution"] != ("standard" if r["family"] == "control" else "local")
            )
            or (r["arm"] == "B" and r["execution"] != "standard")
            for r in rows
        ):
            result[key] = None
            continue
        savings = []
        for supported in (False, True):
            group = [r for r in rows if (r["family"] != "control") == supported]
            b, a = (mean(r[key] for r in group if r["arm"] == arm) for arm in "BA")
            savings.append(b - a)
        miss, hit = savings
        result[key] = {f"{p}%": (p * hit + (100 - p) * miss) / 100 for p in (0, 25, 50, 75, 100)}
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["pilot", "main"])
    args = parser.parse_args()
    print(
        json.dumps(
            report([json.loads(line) for line in sys.stdin], args.stage), indent=2, allow_nan=False
        )
    )
