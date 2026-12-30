# D05 — controlled gateway text comparison

[Issue #2](https://github.com/AndManGames/hermes-fastpath/issues/2) · **[Main results](main-01/README.md) · [Frozen main protocol](main-01/protocol.md) · [Separate pilot](pilot-01/README.md)**. Both runs completed; no further paid run is authorized. Public baseline `8695c4ce1258d9dd3b8ee49317f8272ddec3e779`; `plugin/` matches v0.1.0-alpha.4. The [field observations](../../README.md#earlier-field-trial-alpha4-rc1-not-the-current-language-revision) used different requests. D03 times recognition only. Neither is a speedup baseline. The offline Hermes smoke test uses a stub, not a capable Standard Hermes comparator.

## Execution history

1. The Product Owner approved the **12-turn pilot only**, with a $0.25 ceiling. The provider was subsequently changed to OpenRouter with the same cap. The pilot ran after the owner accepted a serial budget guard without a separate key limit. It cost $0.00298149. A lagging billing counter reconciled later without repeating any turn.
2. **After the pilot report**, the Product Owner separately authorized the **108-turn main run**. Its [protocol](main-01/protocol.md) was fixed before collection. The supervisor carried the pilot spend forward under the same $0.25 cap. The main run cost $0.01616736. The two samples are never pooled for analysis.
3. Publication review authorized offline verification only. The public code preserves the measured configuration, request contract, limits, logging schema and analysis. Authenticated network clients and paid entry points are **not distributed**. The public replay uses a scripted responder, not fresh measurements. Review changes also guard against network downloads during replay, require an access check for any future private adapter, and omit private revision identifiers. The measurement ledgers were not rewritten.

## Offline rerun

From the repository root, use a fresh CPython 3.14 environment with `requirements-dev.txt` installed. Examples use a POSIX shell and new output paths; save JSONL as UTF-8 without a BOM.

```sh
python -IB benchmarks/d05/plan.py check
python -B -m pytest -q tests/test_d05.py
python -IB benchmarks/d05/plan.py pilot > pilot.pending.jsonl
python -IB benchmarks/d05/plan.py main > main.pending.jsonl
python -IB benchmarks/d05/analyze.py pilot < benchmarks/d05/pilot-01/trials.jsonl
python -IB benchmarks/d05/analyze.py main < benchmarks/d05/main-01/trials.jsonl
python -B -m benchmarks.d05.plots benchmarks/d05/main-01
```

For the optional pilot rehearsal, expose only `hermes_sdk/` from Hermes v1.1.1 commit `4f19896848cf7d09d934ec99c12f1c2e6c7de6ec` on `PYTHONPATH` (as in CI) and run `python -B -m pytest -q tests/test_d05_pilot.py`. Check that the SDK test ran rather than skipped. `pilot.py` freezes the proposed system instruction, tool schemas and read-only implementations. The rehearsal uses SDK TestHost for A, scripted tool choices and a fake generation callback for Standard turns, and a virtual clock. It exercises the assignment and reservation policy, not the gateway, tokenizer, model, speed or billing. Four full reservations in a rolling minute cover at most 33,792 tokens. The serial policy checks elapsed time but cannot interrupt a blocked transport. It is not a standalone spending boundary: a live adapter must independently bound the serialized input, enforce cancellation and egress, durably record reservations and failed usage, and prevent restarts or retries from resetting limits. Never pass an actual provider callback to this rehearsal.

`check` runs the real local router with enabled and disabled settings, temporary state and GET-only loopback Grocy. Disabled here verifies pass-through only; it is **not** arm B. The CLI has no provider or gateway driver. `plan.py` freezes the inputs, fixture seed and row order. The analyzer rejects pending, reordered, extra or missing assignments. Tests use synthetic data for logic checks and verify the collected public ledgers separately.

## Full offline gateway rehearsal

Use a separate CPython 3.14 environment with Hermes Agent installed editable from the exact revision above, `tiktoken==0.14.0` and a populated `TIKTOKEN_CACHE_DIR`. Prepare dependencies without credentials. For example, with the Hermes checkout in `$HERMES_SOURCE`:

```sh
python -m pip install -e "$HERMES_SOURCE" tiktoken==0.14.0
export TIKTOKEN_CACHE_DIR="$VIRTUAL_ENV/d05-tokens"
python -IB -c 'import tiktoken; tiktoken.get_encoding("o200k_base")'
python -IB benchmarks/d05/gateway_probe.py
python -IB benchmarks/d05/gateway_probe.py --main
```

This separate driver starts two isolated local `GatewayRunner` processes. It submits normalized text `MessageEvent` objects to `_handle_message` (Telegram source type, **no Telegram account, polling or delivery**). It uses fresh chat IDs per pair, in-process plugin isolation in A and no plugin in B. Workers receive only temporary profile variables, basic system paths and dummy credentials. Their Python audit hook restricts connects to the fixture and relay ports except local asyncio socket pairs; this is not an OS sandbox. The same three registered tools are available to each. Disable title generation and tool search: otherwise the host can make auxiliary requests or expose dispatch bridges. Replace disposable directory prefixes in developer messages with the same placeholder in both arms. Never change user text. The relay translates a single non-streaming response to local SSE when requested. A scripted responder, virtual pacing and synthetic usage exercise 12 pilot or 108 main slots. **Never report these counts as provider observations.**

## Locked design

A = FastPath installed and active with built-in rules only, UTC, English, list 2, writes off. B = Standard Hermes, plugin absent. Prove discovery and hook state in each disposable profile before collection. Keep the agent, system instructions, tool schemas, fixture, text adapter, sender permissions and settings otherwise identical. Do not modify the runtime. Inject the exact `text` at gateway receipt; no voice, STT or TTS. Any physical series needs a different dataset and approval.

| Family | Text | Correct answer (semantic, not verbatim) |
| --- | --- | --- |
| Time | What time is it? | UTC clock, minute precision |
| Date | What date does the calendar show today? | Full current UTC calendar date |
| Arithmetic | What is 5 times 7? | 35 |
| List | Read my shopping list. | Only Tea, one box |
| Stock | How much tea do we have in stock? | Tea, three boxes |
| Unmatched control | What is the capital of France? | Paris |

Use NTP-synchronized UTC for host, prompt, plugin and clock tool. Verify offset under one second before and after each block. Grade per turn, not against the other answer. Accept a minute within ±1 minute of any minute from receipt through response, modulo midnight; accept either date only if midnight falls in that interval. Accept unambiguous equivalent forms; reject wrong zones, contradictions, missing quantities, extra products or refusals. Grade shuffled answers without arm labels against these rules; resolve ambiguity before unblinding, recording disputes. Keep raw replies and timing traces disposable and private.

Pilot: one pair per row (12 turns), never pooled with main. Main: ten rotated blocks of five pairs plus one control pair in blocks 1, 4, 7 and 10 (108 turns). Pairs are adjacent, AB/BA alternates by family and block, balanced within each main family including controls. No adaptive replacements. Serial, no concurrency. Use fresh conversation IDs and no memory, history reuse, learning, background inference, retries, model fallback or client result caching. Use two already-started gateways on one isolated host with identical startup and one non-inference transport health check each, no discarded model warm-ups. Include first turns; note cold connections and provider prefix caches, record cached input when exposed. Rotating order mitigates but cannot remove service drift or shared-cache effects.

### Instrumentation and preflight checklist

- Target Hermes Agent v1.1.1 / SDK 0.1.0-beta, CPython 3.14, one disposable UTC host. Record actual CPU, RAM, OS/build, power/load, Python, dependencies, Hermes revision, plugin hash, tool/config hashes, adapter and run revision, region, network type, proxy/VPN, RTT, packet loss, start/end UTC and incidents in a sanitized run manifest. Same wired connection and provider project; no other workloads. No household devices, accounts, gateway or data.
- Build and verify a gateway capture adapter and a fail-closed metering boundary with a fake provider first. Allow egress only to the approved model endpoint through that boundary. No auxiliary services. Use dedicated restricted credentials; verify account, pricing, available quota and model readiness without generation. Any billable check belongs inside an approved budget. Do not start if readiness, isolation, limits or request attribution cannot be verified.
- Expose the same narrow read-only tools to both agents: UTC now, list 2 and product stock by name using the same loopback API seeded by `plan.seed` on `tests.loopback.server` (Tea id 8, unit 1, entry 9). No shell, writes, arbitrary URLs or other tools. Verify tool outputs and fixture invariance offline. Use the same prompt specifying UTC and requiring current tool data for clock/calendar and inventory, no answer hints. Freeze and publish exact schemas and prompt before running. Count agent tool invocations separately from HTTP GETs, including direct plugin reads.
- Timestamp gateway ingress and final response ready for delivery using one monotonic clock, not client round-trip, first token or playback. Time out at 60 s from receipt. No imputed latencies. `audio_ms` is null throughout. A future separate voice study would timestamp the first completed audio file from the same origin.
- Persist assignment before dispatch. Correlate hook, gateway, tool and provider spans by trial ID. Count every dispatched main generation including failed calls and tool follow-ups; aggregate provider input (including cached), output and cached subset across calls. No double-counting streaming totals. Use null for any incomplete metric, zero only with positive accounting evidence. Reconcile with isolated provider billing including failed attempts; report actual currency, rates and spend separately, never estimate missing usage as zero.

## OpenRouter configuration and historical pilot budget

The external inference service was **OpenRouter**, not the household Codex subscription or a direct OpenAI account. Pin `openai/gpt-5-mini-2025-08-07` (canonical version of `openai/gpt-5-mini`) and Azure only, `allow_fallbacks=false`, `require_parameters=true`, no model list. Use minimal reasoning and no temperature setting (not advertised for this route). The [endpoint catalog](https://openrouter.ai/api/v1/models/openai/gpt-5-mini-2025-08-07/endpoints) advertises automatic tool choice, tools, reasoning and max completion tokens. [Routing limits](https://openrouter.ai/docs/guides/routing/provider-selection) cap prices at USD 0.25/M input, 2/M output and zero per-request fee. Revalidate immediately before running. Metadata and a simulated gateway do not establish live model behavior.

Each turn admits one generation and at most one correlated follow-up. Count reasoning inside the 256 completion-token limit, cached input inside prompt tokens, and reserve at uncached rates. An 8,192-input planning limit uses `o200k_base` on the entire JSON plus 1,024 tokens for framing, with a second 24,576-byte limit. Local tokenization cannot guarantee provider billing. At the planning limits, 24 × (8,192 × $0.25 + 256 × $2) / 1M = **$0.06144**. The pilot permits a dedicated unused key without a key-level cap. The account balance is **not** the spending control. The supervisor reserves the entire advertised 400,000-token input context plus 256 output tokens ($0.100512) for the single outstanding request, even though the local prompt limit is much smaller. It rejects a larger context, higher prices, extra fees or unsupported parameters. No further dispatch until the previous usage and cost are validated and flushed. Each completed call must be at most $0.00256 to continue. Therefore the conservative serial bound, including a final unknown or unexpectedly large charge, is 23 × $0.00256 + $0.100512 = **$0.159392**, below $0.25. This assumes the provider honors its advertised context, requested completion limit and pinned price caps. An unknown charge stops the run, without resumption.

| Separate approval | Turns | Expected calls | Expected input / output | Expected spend at ceiling rates | Max calls | Max input / output | Hard USD cap |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Pilot | 12 | 11 | 44,000 / 880 | $0.01276 | 24 | 196,608 / 6,144 | $0.25 |

Assumes A hits all supported requests, B uses two calls for four tool families and one for arithmetic, controls one per arm, 4,000 input and 80 output per call. These are projections, not observations. Pace starts ≥30 s apart, enforce rolling ≤4 calls and ≤34,000 reserved tokens per minute, require spare quota. Allow roughly six minutes plus setup, slow turns and review. The main run instead took about 54 minutes. Its separate stop policy reserved a full outstanding context against the same cumulative cap, including the pilot charge. See the [main protocol](main-01/protocol.md).

### Collection safety boundary

1. No credential is needed to reproduce the reports. The [supervisor](live.py) is a reference implementation, not a live command. A new measurement needs separate authorization, an independently verified spend baseline and an operator-supplied private transport. Its `metadata` method must return the provider's `data` for the pinned endpoint catalog, key or credits, preserving decimal amounts. Its `post` method must send the metered JSON bytes once to the approved chat-completions endpoint over HTTPS, enforce the deadline and reject errors, redirects and retries. The transport must keep dedicated credentials outside Git, gateway profiles, output and logs.
2. The reference supervisor refuses CI, missing opt-in, absent credentials and a different cap. It requires a restricted parent outside the checkout (on Windows the private transport must verify its ACL), an exclusive run directory, a flushed reservation journal and separate private grading. Only a matching tool call ID admits a follow-up. No automatic resume. A timeout does not cancel upstream billing. Reconcile all outstanding reservations before interpreting the ledger.
3. Keep private grading material out of Git. After blinded grading, fill the assigned template from the event records, retain failed and unrun slots, and report actual spend from reconciled usage. `reasoning_tokens` is a subset of output. `auxiliary_calls` and `retry_calls` count forwarded requests, not intercepted attempts. Preserve unknown counters as null. Do not infer recognition from an answer alone. Record any missing hook attribution explicitly.

Stop immediately on projected cap breach, unexpected call/retry, tool or egress violation, timeout, 429, authentication/provider failure, missing call or billable-token accounting, clock drift, configuration change or trace loss. Preserve failures, mark untouched slots `not_run`, no automatic resume. Missing optional cache detail alone is not a stop. A recognition miss, refusal or wrong answer is an outcome, not grounds for replacement. Review pilot correctness, instrumentation, actual costs and limits with the Product Owner before any separate main authorization.

## Ledger and analysis

Fill the generated template in order. Never include secrets, raw logs, replies or real user text. `arm` is assignment, not actual handling. `recognition`: hit/miss/disabled/not_reached. `execution`: local/standard/fallback/refusal/failed/not_reached (fallback = recognized but handed back after an unsuccessful action; ordinary misses use standard). Unknown observations are null. `status`: ok/refusal/error/timeout/not_run. Returned answers, including incorrect answers and refusals, have positive `response_ms` and boolean `correct`; refusals are false. Otherwise both are null; set `reason` to quota/provider/gateway/tool/deadline/budget/safety/instrumentation/other. Use integer counts or null. Retain all rows even if the run stops. Separately audit ledger against traces; schema checks do not prove instrumentation or correctness.

Report family × arm totals, attempted and valid n, outcomes, known counts and sums. Response p50 is the median (average middle two); p95 is nearest rank ceil(0.95 n), the maximum at n=10 or 4, **not** a stable tail estimate. Include all returned responses in these descriptive latencies. Report correct/attempted alongside failures. For both-correct pairs only, report median within-pair B−A ms and median B/A ratio, with excluded IDs linked to ledger reasons. Keep assigned arms even on fallback. No pilot speed claims. Show the sign-test order-statistic interval for median differences (nominal ≥95% under independent continuous pairs; n=10 uses second through ninth, unavailable below six). Shared infrastructure and repeated prompts weaken independence. Usage differences include failures where both counts are known; disclose incomplete denominators. A−B on controls estimates net unmatched overhead including provider noise, not isolated router CPU time.

**Illustrative projection only:** for coverage c and equal supported-family weights, expected savings per turn = c × mean(B−A on supported) + (1−c) × mean(B−A on controls). Never blend percentiles. The script emits 0/25/50/75/100% scenarios only for complete, correct main data with expected execution paths and known metric. Coverage is not estimated by this selected workload. One control phrase and repeated English prompts cannot establish real household benefit.

For a completed, reconciled main run, `python -B -m benchmarks.d05.ledger PRIVATE_RUN_DIR` prepares shuffled private cards. Grade in card order, writing one JSON string (`"correct"`, `"wrong"` or `"refusal"`) per line to `grades-private.jsonl` inside that directory. Use `python -B -m benchmarks.d05.ledger PRIVATE_RUN_DIR --export NEW_OUTPUT_DIR` with an empty, existing output directory. Inspect the exported allowlisted fields before sharing. An interrupted or unreconciled run must be reviewed manually, preserving errors and unrun slots rather than silently dropping them. Keep voice measurements separate.
