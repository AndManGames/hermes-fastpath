# D05 main 01 — paired gateway text benchmark

[Issue #2](https://github.com/AndManGames/hermes-fastpath/issues/2) · [Frozen main protocol](protocol.md) · [Common methods](../README.md) · [Trial data](trials.jsonl) · [Generation usage](usage.jsonl)

**On five fixed supported inputs repeated ten times each, FastPath returned the requested fact sooner in all 50 pairs.** The median within-pair saving was 2.873 s, with zero main model calls on those 50 FastPath turns versus 90 in Standard Hermes. The four unmatched pairs went through the model in both arms. FastPath was slower in three of them. These are measurements of one text setup, not an estimate of household coverage, speech latency or general accuracy.

## What was measured

A = Hermes with FastPath enabled; B = the same Hermes checkout with the plugin absent. Each pair used identical text at normalized gateway ingress. The endpoint was the final text response ready for delivery. No audio, transcription, messaging service or playback was involved. No pilot samples were included. The [first pilot](../pilot-01/README.md) prompted changes to tool instructions, grading and accounting before [freezing the main design](protocol.md).

All 108 assigned turns returned, with 108 valid latencies and **54 complete, both-correct pairs**. No refusals, timeouts, errors, retries, extra attempts or exclusions. A had 50 hits with successful local execution and four ordinary misses; B had recognition disabled on all 54 turns. Each arm answered 10/10 correctly in each supported family and 4/4 on the control. Grading used shuffled answers without arm labels against synthetic facts or UTC references. There were no false incidental timestamps. The first Standard time answer added a generic greeting. Style and clock references could reveal the arm or order; this was not independent adjudication. Repeating six prompts cannot estimate recognition accuracy on new phrasings.

## Response-ready latency

All times in ms. **n** is both the number of pairs and the number of valid observations per arm. Positive B−A favors A. The ratio is the median of individual B/A ratios, **not** a ratio of column medians.

| Text family | n | A p50 | A p95 | B p50 | B p95 | Median B−A [interval] | Median B/A |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Time | 10 | 133.2 | 3,677.6 | 3,218.7 | 6,350.0 | 2,907 [2,570–3,152] | 21.89× |
| Date | 10 | 139.9 | 148.8 | 3,141.2 | 5,086.0 | 3,000 [2,779–3,345] | 22.49× |
| Arithmetic | 10 | 136.3 | 147.4 | 1,578.1 | 2,284.9 | 1,439 [1,211–1,866] | 11.49× |
| Shopping list | 10 | 137.0 | 150.1 | 3,042.3 | 3,536.8 | 2,900 [2,769–3,319] | 22.20× |
| Product stock | 10 | 135.6 | 154.0 | 3,107.8 | 3,925.3 | 2,973 [2,725–3,640] | 23.01× |
| **Selected supported mix** | **50** | **136.2** | **150.6** | **3,026.1** | **3,925.3** | **2,873 [2,732–2,969]** | **21.60×** |
| Unmatched control | 4 | 1,588.5 | 1,813.9 | 1,414.0 | 1,840.0 | −175 [insufficient n] | 0.89× |

![All 54 paired observations, in collection order within each family, on a log time axis](paired.svg)

- **First use:** the first pair, time, took 3,677.6 ms in A and 6,350.0 ms in B. It stays in the primary analysis. Omitting only that pair as planned gives a median saving of 2,874 ms over the other 49 pairs. With A first vs B first, the corresponding full-sample medians were 2,913 and 2,866 ms (25 pairs each). No claim that start-up alone caused the outlier.
- **Unmatched traffic:** A−B on the four control pairs was −291, +100, +250 and +364 ms, respectively. Median +175 ms, mean +106 ms. Both arms used one generation per turn. This includes model and network variability; it does not isolate routing CPU time or establish a stable penalty.
- **Uncertainty:** p50 is the median; p95 is nearest rank `ceil(0.95 n)`, the maximum at n=10 or 4 and the 48th ordered value at n=50. These small groups are poor tail estimates. Brackets are central sign-test intervals for the median paired difference, nominally at least 95% under independent, identically distributed continuous differences (orders 2–9 at n=10; 18–33 at n=50). Repeated prompts, shared caches, fixed family mix and time dependence weaken those assumptions. Treat the intervals as descriptive, not population guarantees.

## Inference and billing

Counts are sums, not estimates. Cached tokens are a subset of input. The output includes all reported reasoning tokens (zero). The model provider reported complete usage on all 98 generations, including 40 tool follow-ups. No auxiliary generation or retry was forwarded. All local zeroes were verified at the isolated relay.

| Scope | Arm | Turns | Main calls | Input | Cached | Output | Agent tools | Grocy GETs | USD |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Supported | A | 50 | 0 | 0 | 0 | 0 | 0 | 60 | 0 |
| Supported | B | 50 | 90 | 221,192 | 202,880 | 2,174 | 40 | 50 | 0.01501240 |
| Control | A | 4 | 4 | 9,744 | 9,216 | 85 | 0 | 0 | 0.00057848 |
| Control | B | 4 | 4 | 9,744 | 9,216 | 84 | 0 | 0 | 0.00057648 |
| **Main total** | A+B | **108** | **98** | **240,680** | **221,312** | **2,343** | **40** | **110** | **0.01616736** |

| Standard Hermes supported family (n=10 each) | Calls | Input | Cached | Output | Tool invocations | USD |
| --- | ---: | ---: | ---: | ---: | --- | ---: |
| Time | 20 | 49,292 | 43,904 | 506 | 10 UTC reads | 0.00367612 |
| Date | 20 | 49,170 | 43,776 | 434 | 10 UTC reads | 0.00352978 |
| Arithmetic | 10 | 24,370 | 23,040 | 231 | none | 0.00148570 |
| List | 20 | 49,130 | 46,080 | 515 | 10 list reads | 0.00317490 |
| Stock | 20 | 49,230 | 46,080 | 488 | 10 stock reads | 0.00314590 |

A performed local reads directly: 40 list GETs and 20 stock GETs, versus 30 and 20 via B's narrow tools. The paths used the same fixture but not the same HTTP implementation. Input caching was substantial (92.0% overall); uncached pricing alone would misstate costs. OpenRouter's key usage delta and the account balance change both matched the per-call sum. Main plus pilot cost **$0.01914885** in total. The pilot is included only in this budget reconciliation.

## Workload projection — illustrative, not observed coverage

Assume a share `c` of traffic is handled locally with the five supported families equally weighted. Assume all remaining traffic behaves like the one control. The mean projected saving in ms per turn is `c × 2721.395 + (1−c) × (−105.794)`. This is a blend of means, not percentiles. Negative values mean extra time or tokens. The control estimate rests on four pairs; do not infer a reliable break-even point.

| Assumed coverage | Mean ms saved | Main calls avoided | Input tokens avoided | Output tokens avoided |
| ---: | ---: | ---: | ---: | ---: |
| 0% | −106 | 0.00 | 0 | −0.25 |
| 25% | 601 | 0.45 | 1,106 | 10.68 |
| 50% | 1,308 | 0.90 | 2,212 | 21.62 |
| 75% | 2,015 | 1.35 | 3,318 | 32.55 |
| 100% | 2,721 | 1.80 | 4,424 | 43.48 |

![Illustrative coverage scenarios for mean latency and generation savings](coverage.svg)

## Run manifest and limitations

- FastPath v0.1.0-alpha.4, plugin Git tree `244227d86231f16f2fce4ed31940d46856937eef`. Hermes Agent **source tag v1.1.1**, commit `4f19896848cf7d09d934ec99c12f1c2e6c7de6ec`, SDK 0.1.0-beta. The upstream checkout's Python distribution metadata says `1.0.6`; the gateway import resolved to the pinned editable source, not a separately installed release. Pin by commit.
- Windows 11 build 26300, AMD Ryzen 9 5900X (12 cores, 24 logical CPUs), 32 GiB RAM, CPython 3.14.10. `openai` 2.54.0, `httpx` 0.28.1, `pydantic` 2.14.4, `tzdata` 2026.6, `tiktoken` 0.14.0. CPU load snapshot 11% before launch. The host used SQLite DELETE journaling. No dedicated machine isolation or continuous power/load trace.
- Host-reported UTC 2026-12-30 20:36–21:30. Eleven successful NTP checks (offset −0.577 to −0.137 s); starts 30.09–34.98 s apart. Ethernet interfaces active; same host and direct HTTPS client throughout. Exact path, VPN status, packet loss, provider region, service load and inference RTT were not independently measured. NTP RTT is not model RTT.
- OpenRouter, **not a household Codex subscription**, `openai/gpt-5-mini-2025-08-07`, Azure only, no fallback, minimal reasoning, temperature unset. Route price caps $0.25/M input and $2/M output, no request fee. Same `MAIN_PROMPT`, tool definitions, normalized text and scheduling policy in A/B. The [adapter](../gateway_probe.py) and [request contract](../openrouter.py) preserve the configuration. The public harness omits the authenticated transport. See the [execution history](../README.md#execution-history) for authorization and publication changes. SHA-256 of UTF-8 `MAIN_PROMPT`: `2244bc085a1ed07e704a6ad93b4152a743860bc21cfdb35a43f0e6936ec9e05d`; canonical tool schemas (sorted keys, compact JSON): `240355ee043145379ef368ff48fc7f09f4e35ceae4caa3b15364d8df5bb00dfe`.
- Two disposable profiles, unique chats, no model warm-ups, no client response cache. Loopback HTTP for the synthetic inventory. No evidence about real devices, voice pipelines, private data, different models, other languages or production concurrency. Repeated fixed inputs and an artificial tool configuration are not a representative workload.

## Reproduce the analysis without credentials

From the repository root using CPython 3.14:

```sh
python -IB benchmarks/d05/analyze.py main < benchmarks/d05/main-01/trials.jsonl
python -B -m benchmarks.d05.plots benchmarks/d05/main-01
python -B -m pytest -q tests/test_d05_main.py
```

`trials.jsonl` is in assignment order, with milliseconds rounded to four decimals. In `usage.jsonl`, `trial` is its one-based line number, `call` is global dispatch order, and `tool` names the invocation requested by that generation or is null. A local turn has no generation row. Full replies, keys and personal paths are not included. An independent reviewer can recompute the statistics but cannot regrade the private replies from these sanitized files alone. See the [common procedure](../README.md) for offline gateway replay and safeguards. Collection authorization has been used; do not rerun paid traffic.
