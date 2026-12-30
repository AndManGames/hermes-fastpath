"""Render a main ledger as accessible, self-contained SVGs (no network)."""

import argparse
import math
from html import escape
from pathlib import Path

from .analyze import report
from .ledger import load

LABELS = {
    "time": "Time",
    "date": "Date",
    "arithmetic": "Arithmetic",
    "list": "Shopping list",
    "stock": "Stock",
    "control": "Control",
}
A_COLOR = "#00745e"
B_COLOR = "#af4508"
INK = "#132f45"
GRID = "#d7e1e9"


def start(title, subtitle, height):
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="960" height="{height}" role="img" viewBox="0 0 960 {height}" aria-labelledby="title desc">',
        f'<title id="title">{escape(title)}</title><desc id="desc">{escape(subtitle)}</desc>',
        '<rect width="100%" height="100%" fill="white"/>',
        '<g font-family="system-ui, sans-serif" fill="#132f45">',
        text(28, 38, title, 23),
        text(28, 66, subtitle, 14),
    ]


def text(x, y, label, size=13, anchor="start", color=INK):
    return f'<text x="{x:.2f}" y="{y:.2f}" font-size="{size}" text-anchor="{anchor}" fill="{color}">{escape(str(label))}</text>'


def line(x, y, end_x, end_y, color=GRID, width=1):
    return f'<path d="M{x:.2f},{y:.2f} L{end_x:.2f},{end_y:.2f}" stroke="{color}" stroke-width="{width}"/>'


def finish(elements):
    return "\n".join([*elements, "</g></svg>", ""])


def paired(rows):
    chart = start(
        "Gateway text latency · all assigned pairs",
        "Log scale in milliseconds. One line per pair, in collection order within each family. Lower is faster.",
        1050,
    )
    chart.extend(
        [
            text(28, 94, "● A  FastPath enabled", 14, color=A_COLOR),
            text(240, 94, "■ B  Standard Hermes", 14, color=B_COLOR),
            text(480, 94, "Hollow = incorrect   /   × = no latency", 14),
        ]
    )
    values = [r["response_ms"] for r in rows if r["response_ms"] is not None]
    lo = math.floor(math.log10(min(values)))
    hi = math.ceil(math.log10(max(values)))

    def x(v):
        return 175 + 730 * (math.log10(v) - lo) / max(1, hi - lo)

    for power in range(lo, hi + 1):
        for step in (1, 2, 5):
            tick = step * 10**power
            if tick <= 10**hi:
                chart.append(line(x(tick), 140, x(tick), 1010))
                chart.append(text(x(tick), 130, f"{tick:,}", anchor="middle"))
    y = 153
    for family, label in LABELS.items():
        group = [r for r in rows if r["family"] == family]
        chart.append(text(28, y + 4, label, 15))
        chart.append(text(28, y + 23, f"{len(group) // 2} pairs", 12))
        for i in range(0, len(group), 2):
            pair = group[i : i + 2]
            chart.append(text(142, y + 4, i // 2 + 1, 11, anchor="end"))
            if all(r["response_ms"] is not None for r in pair):
                chart.append(
                    line(x(pair[0]["response_ms"]), y, x(pair[1]["response_ms"]), y, "#829bad", 1.4)
                )
            for row in pair:
                enabled = row["arm"] == "A"
                ms = row["response_ms"]
                color = A_COLOR if enabled else B_COLOR
                if ms is None:
                    chart.append(text(155, y + 4, "×", 12, color=color))
                    continue
                pos = x(ms)
                fill = color if row["correct"] else "white"
                shape = (
                    f'circle cx="{pos:.2f}" cy="{y - 2}" r="3.5"'
                    if enabled
                    else f'rect x="{pos - 3:.2f}" y="{y - 1}" width="6" height="6"'
                )
                tag = shape.split()[0]
                chart.append(
                    f'<{shape} fill="{fill}" stroke="{color}"><title>{row["pair"]} {row["arm"]}: {ms:.1f} ms</title></{tag}>'
                )
            y += 14
        y += 17
    chart.append(
        text(
            28,
            1032,
            "D05 main 01  /  Hermes v1.1.1  /  GPT-5 Mini via OpenRouter · Azure  /  no voice or playback",
            13,
        )
    )
    return finish(chart)


def coverage(projection):
    chart = start(
        "Illustrative workload projection · not measured coverage",
        "Mean savings per request (B − A), with the five supported families weighted equally. Negative means added cost.",
        405,
    )
    for offset, key, label, color in (
        (0, "response_ms", "Response time saved (ms)", A_COLOR),
        (470, "main_calls", "Main calls avoided", B_COLOR),
    ):
        chart.append(text(offset + 30, 106, label, 17))
        series = projection[key]
        if series is None:
            chart.append(text(offset + 30, 166, "Suppressed: incomplete or unexpected outcomes."))
            continue
        low, high = min(0, *series.values()), max(0, *series.values())

        def y(v, low=low, high=high):
            return 310 - 151 * (v - low) / (high - low or 1)

        chart.append(line(offset + 46, y(0), offset + 444, y(0), INK))
        prev = None
        for i, (p, v) in enumerate(series.items()):
            x = offset + 62 + 90 * i
            chart.append(line(x, 143, x, 318))
            if prev is not None:
                chart.append(line(*prev, x, y(v), color, 2.5))
            chart.append(f'<circle cx="{x}" cy="{y(v):.2f}" r="4" fill="{color}"/>')
            chart.append(
                text(
                    x,
                    y(v) - 12,
                    f"{v:.0f}" if key == "response_ms" else f"{v:.2f}",
                    14,
                    "middle",
                    color,
                )
            )
            chart.append(text(x, 341, p, 13, "middle"))
            prev = (x, y(v))
    chart.append(
        text(
            480,
            382,
            "Assumed share served locally • remaining traffic behaves like the one control phrase",
            14,
            "middle",
        )
    )
    return finish(chart)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    folder = parser.parse_args().folder
    data = load(folder / "trials.jsonl")
    summary = report(data, "main")
    for file, svg in [
        ("paired.svg", paired(data)),
        ("coverage.svg", coverage(summary["illustrative_projection_B_minus_A"])),
    ]:
        (folder / file).write_text(svg, encoding="utf8", newline="\n")
