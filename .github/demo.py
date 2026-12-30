"""Run three synthetic examples. No host, live settings, clock read or network."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugin/hermes-fastpath"))
from fastpath.calculator import calculate  # noqa: E402
from fastpath.grammar import compile_packs  # noqa: E402
from fastpath.recognition import recognize  # noqa: E402


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    snapshot = compile_packs()
    for question, expected in (
        ("What is 20% of 80?", "calculator.calculate"),
        ("Wie spät ist es?", "clock.time"),
        ("Why is the sky blue?", None),
    ):
        hit = recognize(question, snapshot).candidate
        route = hit.intent.name if hit else None
        if route != expected:
            raise SystemExit(f"Unexpected route for {question}")
        result = f"{route} (match only)" if hit else "No match. Leave to Hermes."
        if hit and route == "calculator.calculate":
            result = calculate(hit.intent)
        print(f"{question}\n  → {result}")


if __name__ == "__main__":
    main()
