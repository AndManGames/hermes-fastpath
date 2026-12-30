# D05 pilot 01 — text gateway feasibility, not a speedup estimate

[Issue #2](https://github.com/AndManGames/hermes-fastpath/issues/2) · [Protocol](../README.md) · [Trial order and measurements](trials.jsonl) · [Per-generation accounting](usage.jsonl)

**All 12 assigned turns returned.** The five selected FastPath requests executed locally, and the control reached Standard Hermes in both arms. Every model-handled turn used a tool and a second inference, including arithmetic and both controls. That is 14 generations instead of the projected 11. One pair per family cannot establish a typical speedup, tail behavior or household coverage. No main run or voice series is included.

## Observations

A = FastPath enabled, B = plugin absent. Times in ms from normalized gateway receipt through response readiness, not playback. Each family has one valid response per arm, so each observed value is both its p50 and p95. All values, including first turns and imperfect answers, are retained.

| Family | Order | A ms | B ms | A / B model calls | A / B tool calls | A / B strict correct |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| Time | AB | 3,416.3 | 7,307.1 | 0 / 2 | 0 / 1 | yes / yes |
| Date | BA | 135.9 | 2,653.9 | 0 / 2 | 0 / 1 | yes / yes |
| Arithmetic | AB | 140.0 | 3,113.0 | 0 / 2 | 0 / 1 | yes / yes |
| List | BA | 134.8 | 2,849.9 | 0 / 2 | 0 / 1 | yes / no* |
| Stock | AB | 134.6 | 3,188.0 | 0 / 2 | 0 / 1 | yes / no* |
| Unmatched control | BA | 3,417.3 | 3,283.5 | 2 / 2 | 1 / 1 | yes / yes |

```text
Response ready, linear axis (one column ≈ 200 ms; A/B are observations)
                0         2         4         6         8 s
Time            |                A                   B
Date            |A           B
Arithmetic      |A              B
List            |A            B
Stock           |A              B
Control         |               BA
```

| Scope | Arm | n | p50 ms | p95 ms | Main calls | Input (cached subset) | Output | USD |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Five selected families | A | 5 | 135.9 | 3,416.3 | 0 | 0 (0) | 0 | 0 |
| Five selected families | B | 5 | 3,113.0 | 7,307.1 | 10 | 24,903 (20,992) | 337 | 0.00228151 |
| Control only | A | 1 | 3,417.3 | 3,417.3 | 2 | 4,867 (4,608) | 72 | 0.00034699 |
| Control only | B | 1 | 3,283.5 | 3,283.5 | 2 | 4,867 (4,608) | 75 | 0.00035299 |

The median and nearest-rank p95 describe only this mix. At n=5 p95 is the maximum. The first request on both processes was time, so first-use costs and task effects cannot be separated. Standard Hermes also included an onboarding offer on that turn. Among the three supported pairs passing strict grading in both arms, B−A was 3,890.7, 2,518.1 and 2,973.0 ms respectively. There are too few independent pairs for the planned 95% median interval. The one control was **133.8 ms slower with A**, a net difference including network and provider noise, not an isolated router overhead measurement.

\* **Requested facts vs whole reply:** both modes supplied the requested facts on all six tasks. The B list reply appended an unsupported midnight UTC timestamp; the B stock reply explicitly claimed 00:58 UTC at about 20:25 UTC. The list timestamp is ambiguous, not explicitly labeled current. Conservatively marking both as incorrect for whole-reply grading yields A 6/6 vs B 4/6; counting only explicitly false current-time statements gives B 5/6. The Grocy pairs are excluded only from the strict paired latency comparison. The rubric did not anticipate incidental timestamps. Replies were inspected shuffled without arm labels; wording, timestamps and known schedule could reveal the arm. This is not independent blinded adjudication. There were no missing turns, refusals, timeouts or failed generations.

## Billing and reproducibility

- FastPath v0.1.0-alpha.4; Hermes v1.1.1 (`4f19896848cf7d09d934ec99c12f1c2e6c7de6ec`), SDK 0.1.0-beta. CPython 3.14.10, tiktoken 0.14.0. Windows 11 build 26300, AMD64 family 25 model 33, 24 logical CPUs, about 32 GiB RAM. Disposable local profiles, real gateway, synthetic Telegram-shaped events only, loopback Grocy. No physical devices or live messaging service.
- Host-reported 2026-12-30 20:20–20:26 UTC. Windows NTP checks approximately −0.82 s before and −0.72 s after. Ethernet interfaces active; path, load, power state, RTT, packet loss and provider region not independently established. Serial, approximately 30 s between starts. No model warm-up. No forced provider cache reset; 30,208 of 34,637 input tokens cached. The shared prefix and trial order matter. No inference through a household subscription.
- OpenRouter, `openai/gpt-5-mini-2025-08-07`, Azure only, minimal reasoning. 14 main calls including seven follow-ups; seven tool invocations. Zero forwarded auxiliary calls and retries. 484 output tokens including zero reported reasoning tokens. Total **USD 0.00298149** from response usage, subsequently confirmed by the dedicated key and account delta. The supervisor stopped at the final reconciliation after all 12 turns: the first subsequent key reading was USD 0.00264850, short by exactly the final two charges. A later GET matched. No generation was retried. Preserve this accounting incident separately from trial outcomes.
- `trial` in `usage.jsonl` is the one-based line number in `trials.jsonl`. No raw replies, credentials or profile paths are included. Recompute locally from the repository root without a provider:

```sh
python -IB benchmarks/d05/analyze.py pilot < benchmarks/d05/pilot-01/trials.jsonl
```

Before any separately authorized main run, freeze how incidental facts are scored, check why the common UTC instruction leads to extra tool use, capture exact tool names, balance first-use effects, improve the environment manifest and allow delayed read-only billing reconciliation. Do not pool this pilot with main data or project a real workload from these six pairs.
