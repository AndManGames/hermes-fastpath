"""One offline measurement. Repeat with fresh interpreters; no subprocess driver."""

import json
import platform
import sys
import tempfile
import tracemalloc
from pathlib import Path
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "plugin/hermes-fastpath"))
from fastpath.grammar import MAX_FRAMES, builtin_bytes, compile_packs, parse_pack  # noqa: E402
from fastpath.recognition import recognize  # noqa: E402
from fastpath.storage import State, Store, load  # noqa: E402

QUERIES = (
    "How much milk do we have in stock?",
    "Wie viel Milch haben wir auf Lager?",
    "What time is it?",
    "Was ist 5 mal 3?",
    "Read my shopping list.",
    "Welcher Tag ist heute?",
    "Write me a poem",
    "Why is the sky blue?",
    "Add milk to my list",
    "What time was it?",
    "How much milk and tea do we have?",
    "Calculate 2**3",
    "Nicht die Einkaufsliste vorlesen.",
    "x" * 256,
)


def warm(snapshot, inputs):
    samples = []
    for _ in range(500):
        for query in inputs:
            start = perf_counter_ns()
            recognize(query, snapshot)
            samples.append(perf_counter_ns() - start)
    samples.sort()
    return [samples[len(samples) * q // 100 - 1] / 1000 for q in (50, 95, 99)]


def measure(builder):
    start = perf_counter_ns()
    snap = builder()
    ms = (perf_counter_ns() - start) / 1e6
    tracemalloc.start()
    copy = builder()
    retained, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert snap == copy
    return snap, dict(
        build_ms=ms,
        retained_bytes=retained,
        peak_bytes=peak,
        expansions=snap.count,
        frames=sum(map(len, snap.frames.values())),
        bucket=max(map(len, snap.frames.values())),
        mixed_us=warm(snap, QUERIES),
    )


def capacity(size):
    state = State()
    for i in range(size):
        key = "scale" + str(i % 14)
        pack = state.packs.setdefault(
            key, dict(schema=1, revision=1, id=key, language="en", rules=[])
        )
        template = f"crowded {{product}} marker{i}" if i < 128 else f"bucket{i} inspect {{product}}"
        pack["rules"].append(dict(id=f"{key}.r{i}", intent="grocy.stock", sentence=template))
    return state


def main():
    base, compiler = measure(compile_packs)
    assert all(recognize(t, base).candidate for t in QUERIES[:6])
    assert not any(recognize(t, base).candidate for t in QUERIES[6:])
    with tempfile.TemporaryDirectory() as temp:
        profile = Path(temp)
        _, defaults = measure(lambda: load(profile))
        state = capacity(MAX_FRAMES - base.count)
        store = Store(profile)
        store.save(state)
        store.activate(state.token)
        maximum, scale = measure(lambda: load(profile))
        assert maximum.count == MAX_FRAMES and len(maximum.frames["crowded"]) == 128
        assert recognize("crowded tea marker127", maximum).candidate
        scale["bucket_us"] = warm(maximum, ("crowded tea marker127", "crowded coffee unknown"))
    rules = sum(len(parse_pack(data)["rules"]) for data in builtin_bytes())
    print(
        json.dumps(
            dict(
                platform=platform.platform(),
                python=platform.python_version(),
                revision=base.revision,
                rules=rules,
                compiler=compiler,
                defaults=defaults,
                maximum=scale,
            ),
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
