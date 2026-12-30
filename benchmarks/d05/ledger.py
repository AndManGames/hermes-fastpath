"""Offline review and allowlisted export of a completed, reconciled main run."""

import argparse
import json
from decimal import Decimal
from pathlib import Path
from secrets import SystemRandom

from .analyze import validate
from .plan import template

TOKENS = ("input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens")
TOOLS = {"utc_now", "shopping_list", "product_stock"}


def require(condition):
    if not condition:
        raise ValueError("incomplete or inconsistent ledger; inspect privately, never rerun")


def load(path):
    return [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()]


def save(path, records):
    with path.open("x", encoding="utf8", newline="\n") as stream:
        for row in records:
            stream.write(json.dumps(row, separators=(",", ":"), allow_nan=False) + "\n")


def review(folder):
    """Private only. Keep the permutation out of the reviewer view."""
    answers = load(folder / "grading-private.jsonl")
    responses = {e["index"]: e for e in load(folder / "events.jsonl") if e["event"] == "response"}
    plan = list(template("main"))
    require(len(answers) == len(responses) == len(plan))
    SystemRandom().shuffle(answers)
    save(folder / "order-private.jsonl", [r["index"] for r in answers])
    review_rows = []
    for number, answer in enumerate(answers, 1):
        i = answer["index"]
        family = plan[i]["family"]
        card = dict(card=number, family=family, answer=answer["answer"])
        if family in ("time", "date"):
            card["utc"] = [responses[i]["received_utc"][:16], answer["ready_utc"][:16]]
        review_rows.append(card)
    save(folder / "cards-private.jsonl", review_rows)


def assemble(events, grades):
    rows = list(template("main"))
    require(sorted(grades) == list(range(len(rows))))
    require(events[-1]["event"] == "reconciled")
    require([e["index"] for e in events if e["event"] == "assigned"] == list(range(len(rows))))
    usage = []
    for i, row in enumerate(rows):
        spans = [e for e in events if e["index"] == i]
        (assigned,) = [e for e in spans if e["event"] == "assigned"]
        require((assigned["arm"], assigned["family"]) == (row["arm"], row["family"]))
        (response,) = [e for e in spans if e["event"] == "response"]
        (end,) = [e for e in spans if e["event"] == "finished"]
        calls = [e for e in spans if e["event"] == "reported"]
        reservations = [e["call"] for e in spans if e["event"] == "reserved"]
        require(reservations == [e["call"] for e in calls] and len(calls) == end["main_calls"])
        names = response["tool_names"]
        require(
            set(names) <= TOOLS and len(names) == response["tool_calls"] == max(0, len(calls) - 1)
        )
        for j, call in enumerate(calls):
            require(call["call"] == len(usage) + 1)
            item = {k: call[k] for k in ("call", *TOKENS)}
            usage.append(
                dict(
                    trial=i + 1,
                    **item,
                    tool=names[j] if j < len(names) else None,
                    cost_usd=str(Decimal(call["cost_usd"])),
                )
            )
        for field in TOKENS:
            values = [c[field] for c in calls]
            row[field] = sum(values) if None not in values else None
        row.update({k: end[k] for k in ("main_calls", "auxiliary_calls", "retry_calls")})
        row.update(
            {k: response[k] for k in ("recognition", "execution", "tool_calls", "grocy_gets")}
        )
        require(grades[i] in ("correct", "wrong", "refusal"))
        row.update(
            response_ms=round(response["response_ms"], 4),
            correct=grades[i] == "correct",
            status="refusal" if grades[i] == "refusal" else "ok",
        )
    require(sum(Decimal(c["cost_usd"]) for c in usage) == Decimal(events[-1]["cost_usd"]))
    validate(rows, "main")
    return rows, usage


def export(folder, out):
    order = load(folder / "order-private.jsonl")
    decisions = load(folder / "grades-private.jsonl")
    require(len(order) == len(set(order)) == len(decisions))
    grades = dict(zip(order, decisions, strict=True))
    rows, usage = assemble(load(folder / "events.jsonl"), grades)
    require(load(folder / "assigned.jsonl") == list(template("main")))
    save(out / "trials.jsonl", rows)
    save(out / "usage.jsonl", usage)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("private_dir", type=Path)
    parser.add_argument("--export", type=Path, help="Output directory after private grading")
    args = parser.parse_args()
    if args.export:
        export(args.private_dir, args.export)
    else:
        review(args.private_dir)
