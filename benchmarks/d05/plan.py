"""D05 v1. Print assignments or exercise local fixtures; no model client."""

import argparse
import json
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
QUESTIONS = {
    "time": "What time is it?",
    "date": "What date does the calendar show today?",
    "arithmetic": "What is 5 times 7?",
    "list": "Read my shopping list.",
    "stock": "How much tea do we have in stock?",
    "control": "What is the capital of France?",
}
COUNTS = (
    "main_calls",
    "input_tokens",
    "output_tokens",
    "cached_tokens",
    "reasoning_tokens",
    "auxiliary_calls",
    "retry_calls",
    "tool_calls",
    "grocy_gets",
)


def schedule(stage):
    if stage not in ("pilot", "main"):
        raise ValueError(stage)
    families = list(QUESTIONS)[:-1]
    for r in range(1 if stage == "pilot" else 10):
        start = r % len(families)
        block = families[start:] + families[:start]
        if r in (0, 3, 6, 9):
            block.insert(2, "control")
        for family in block:
            parity = r + list(QUESTIONS).index(family)
            for arm in "AB" if parity % 2 == 0 else "BA":
                yield dict(
                    stage=stage,
                    pair=f"{r + 1}-{family}",
                    family=family,
                    arm=arm,
                    channel="text",
                    text=QUESTIONS[family],
                )


def template(stage):
    for item in schedule(stage):
        yield dict(
            item,
            status="pending",
            recognition=None,
            execution=None,
            correct=None,
            response_ms=None,
            audio_ms=None,
            reason=None,
            **dict.fromkeys(COUNTS),
        )


def seed(api):
    api.entries.append(dict(id=9, product_id=8, shopping_list_id=2, done=0, amount=1))
    api.rows["stock/products/8"] = dict(
        product=api.rows["objects/products"][0],
        quantity_unit_stock=api.rows["objects/quantity_units"][0],
        stock_amount=3,
    )


def check():
    sys.path[:0] = [str(ROOT / "plugin/hermes-fastpath"), str(ROOT)]
    from fastpath.application import build
    from fastpath.config import Settings

    from tests.loopback import server

    def local_only(event, args):
        if event == "socket.connect" and args[1][0] != "127.0.0.1":
            raise PermissionError("loopback only")

    sys.addaudithook(local_only)
    with tempfile.TemporaryDirectory() as home, server() as (base, api):
        seed(api)
        for enabled in (True, False):
            settings = Settings(enabled=enabled, timezone=ZoneInfo("UTC"), list_id=2)
            router = build(settings, Path(home) / str(enabled), base, "fixture")
            api.calls.clear()
            for family, text in QUESTIONS.items():
                before = datetime.now(UTC)
                answer = router.route(text)
                after = datetime.now(UTC)
                clocks = [before + timedelta(minutes=i) for i in (-1, 0, 1)] + [after]
                allowed = {
                    "time": {
                        f"It is {t.hour % 12 or 12}:{t.minute:02d} {'AM' if t.hour < 12 else 'PM'}."
                        for t in clocks
                    },
                    "date": {f"Today is {t:%B} {t.day}, {t.year}." for t in (before, after)},
                    "arithmetic": {"The result is 35."},
                    "list": {"On your shopping list: 1 box “Tea”."},
                    "stock": {"In stock for “Tea”: 3 boxes."},
                    "control": {None},
                }
                if answer not in (allowed[family] if enabled else {None}):
                    raise ValueError((enabled, family, answer))
            if bool(api.calls) != enabled:
                raise ValueError("unexpected fixture access")
    print("Local router and GET fixture OK. No Hermes gateway or provider measured.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["pilot", "main", "check"])
    action = parser.parse_args().action
    if action == "check":
        check()
    else:
        for row in template(action):
            print(json.dumps(row))
