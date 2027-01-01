"""Count fixed writer outcomes from local journal JSON lines. No event output."""

import json
import re
import sys
from collections import Counter

OUTCOMES = frozenset(
    "verified present removed absent purchased consumed insufficient recent blocked refused uncertain".split()
)


def summarize(lines):
    counts = Counter(uncertain=0)
    for line in lines:
        if len(line) > 65536:
            continue
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(event, dict):
            continue
        unit = event.get("_SYSTEMD_UNIT")
        message = event.get("MESSAGE")
        if not isinstance(unit, str) or not re.fullmatch(r"fastpath-writer@[^/]+\.service", unit):
            continue
        if isinstance(message, str) and message.startswith("FastPath writer: "):
            outcome = message.removeprefix("FastPath writer: ")
            if outcome in OUTCOMES:
                counts[outcome] += 1
    return dict(counts)


if __name__ == "__main__":
    print(json.dumps(summarize(sys.stdin.buffer), sort_keys=True))
