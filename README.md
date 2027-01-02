# Hermes FastPath · 0.1.0-alpha.5

**Skip the LLM. Not the intelligence.**

Ask for the time, calculate a percentage or read a shopping list without waiting for a model to pick a tool. FastPath is an independent, configurable command-routing plugin for Hermes Agent. It matches whole German and English commands against built-in rules and phrases you explicitly teach. It is an **alpha**, not a general language model or a replacement for Hermes, speech recognition or TTS.

**What “skip” means:** a successful FastPath execution skips main LLM inference and spends no inference tokens on that answer. It does **not** make Hermes offline. In the tested Hermes gateway, an exhausted model-provider quota stopped a transcribed request **before** the plugin ran. The host can still use network services, auxiliary models and later conversation history.

**Alpha.5 is read-only by default.** It can delegate explicit commands to an [optional isolated Grocy writer](mutation/README.md). A miss, disabled command, missing admission, failed read or unavailable plugin can reach Standard Hermes with the original input, including tools and MCP integrations with their own permissions. Restrict those separately. A device is not a verified speaker. Read [Security](SECURITY.md) before enabling private reads.

| Capability | Deutsch | English |
|---|---|---|
| `clock.time` | Wie spät ist es? | What time is it? |
| `clock.date` | Welches Datum haben wir? | What is today's date? |
| `clock.weekday` | Welcher Wochentag ist heute? | What day of the week is it? |
| `calculator.calculate` | Was ist 5 mal 3? | What is 20% of 80? |
| `grocy.list` | Was steht auf meiner Einkaufsliste? | Read my shopping list. |
| `grocy.contains` | Sind Nudeln auf der Einkaufsliste? | Is tea on my shopping list? |
| `grocy.stock` | Wie viel Milch haben wir auf Lager? | How much milk do we have in stock? |

**Optional Grocy access:** FastPath gets `GROCY_URL` and `GROCY_API_KEY` from Hermes for the active profile. It sends the key directly to that endpoint in network GET requests, outside Hermes tool approval. Use trusted HTTPS: HTTP exposes the key and data. Grocy may return other lists before FastPath filters the response.

Stock requires one uniquely resolved current product or a reviewed alias. Keep the **catalog name** even when changing command language. List reads require a verified list ID and return all its open items, without date or store filters. Try the clock first: it needs no Grocy account.

## How a request reaches FastPath

```text
Hermes admission + input processing (including STT for voice)
                 |
    Hermes resolves the model runtime ---- failure: no FastPath turn
                 |
       FastPath before inference
         /          |           \
   unique read    sealed       other / failed read
         |        refusal              |
   local or GET     |           Standard Hermes
         |          |           model and tools
         +----------+------------------+
                    |
          Hermes delivery (may use TTS)
```

A successful read or an explicit local refusal returns an SDK `BlockTurn` with no main LLM inference. A refusal is not a successful read. **Fallback** means that FastPath does not handle the request and the original request continues through the standard Hermes processing path. Unsupported commands are not rewritten. In disposable Hermes tests later model requests included a withheld placeholder instead of the matched user wording **and the actual assistant reply**. That can include private inventory. This is not a promise of zero network traffic or history erasure.

## Quick start

Target: Hermes Agent v1.1.1, SDK 0.1.0-beta, Gadget. Tested offline on Windows x64 (both isolation modes, CPython 3.14); standalone runtime and CLI target CPython 3.11–3.14. Alpha.4 candidates ran on Linux ARM64; see the scope of the field observations below. No new service for reads. Neither native installation nor the plugin ZIP installs the optional Linux services. For German list additions, exact removals and selected inventory changes, use the separate `hermes-fastpath-writer-0.1.0-alpha.5.zip` and [operator guide](mutation/README.md) (Grocy 4.7.1 only). The tested native Git install uses `plugin/hermes-fastpath`; the repository root is not the plugin directory. This is not a Marketplace listing. Don't mix installation methods in one profile.

1. Follow [Install and operate](GUIDE.md#verify-first) to verify the [release ZIP and checksum](https://github.com/AndManGames/hermes-fastpath/releases/tag/v0.1.0-alpha.5), bind `fp` to one profile, stop Hermes, verify backups and install. Enable `hermes-fastpath`, restart deliberately and ask **Wie spät ist es?** on an admitted device.
2. In your private shell, preview and teach another way to ask. These commands do not call Hermes, a model or Grocy:

```text
fp doctor
fp test "What time is it?"
fp teach --language en --pack local --id local.clock --intent clock.time --sentence "Kitchen clock check" --save
fp validate
fp diff
fp explain "Kitchen clock check"
fp activate
fp test --active "Kitchen clock check"
```

3. Drain and reload Hermes. Try the new phrase. To undo the selection, use `fp rollback` and reload again. For sensitive phrases use interactive `fp teach` and `fp test --stdin` instead of shell history. See [Command Packs and recovery](GUIDE.md#personal-command-packs).

## Controlled gateway text benchmark

**21.6× median paired speedup — zero main-model inference on 50 supported requests.** FastPath answered sooner in all 50 pairs. The test repeated five fixed English inputs ten times each on Windows with Hermes v1.1.1, comparing FastPath against Standard Hermes using GPT-5 Mini via OpenRouter (Azure).

| Supported text requests | FastPath | Standard Hermes |
| --- | ---: | ---: |
| Median response-ready latency | 136 ms | 3,026 ms |
| p95 response-ready latency | 151 ms | 3,925 ms |
| Correct requested facts | 50/50 | 50/50 |
| Main model calls | 0 | 90 |

Median paired time saved: **2.873 seconds**. The speedup is the median of the 50 individual latency ratios, not the ratio of the two medians. On **four unmatched control pairs**, both modes used the model. FastPath was slower in three (median 175 ms slower). This small control group cannot separate routing overhead from provider variability.

These are text results for this configuration, not voice timings, household coverage or a guarantee on other systems. [Report, charts and offline reproduction](https://github.com/AndManGames/hermes-fastpath/blob/a59d124d85269c83eb05954fd515a967d4a1b460/benchmarks/d05/main-01/README.md) · [Protocol and trial data](https://github.com/AndManGames/hermes-fastpath/tree/a59d124d85269c83eb05954fd515a967d4a1b460/benchmarks/d05/main-01)

## Known limitations

Recognition is deliberately bounded. Ask for one thing. “What time was it?”, “How much milk and tea do we have?” and “Why is the sky blue?” are not supported. No context inference, fuzzy names, automatic learning, user code, write actions or generic tool dispatch. No speed or zero-error guarantee.

A provider outage or quota limit can stop a request before the hook. A zero call counter by itself is not a hit. See [troubleshooting](GUIDE.md#troubleshooting). Speech can merge words or translate a product name; explicit alternatives and reviewed product aliases are separate settings.

### Earlier field trial (Alpha.4 RC1, not the current language revision)

One operator, StickS3, Raspberry Pi 3 Model B, Debian Trixie ARM64, Python 3.14.9, Hermes Agent v1.1.1 / SDK 0.1.0-beta and Gadget 0.7.0:

- **Spontaneous:** 4 confirmed hits in 10 reported attempts, five Standard Hermes turns and one request without a separate gateway trace. A correct answer from Standard Hermes is not a FastPath hit.
- **Documented:** the right intent was recognized on all 12 requests (six commands in two languages), 11 handled on the first attempt. A translated product name did not resolve; Standard Hermes then hit a provider limit. A repeat stopped before FastPath. After quota reset, using the catalog name brought the total to 12/12 including retests.
- **Taught:** 2/3 first pass, 3/3 after repeating a phrase whose words had been joined by STT. All three intentional non-matches reached Standard Hermes. The operator reported correct answers and single playback apart from the noted exceptions, and found the speed sufficient for everyday use.
- **19 confirmed hits** across the session and repeats, zero main inference calls on those hits. Median from gateway receipt: **1.59 s to response ready, 3.47 s to first audio file**, not to playback or end of speech. Observational timings, not a controlled comparison or representative accuracy estimate.

### Follow-up field trial (Alpha.4 RC2)

One operator, StickS3 and Raspberry Pi 3 Model B. Successful FastPath executions: 2/3 new spontaneous questions on first attempt, 2/4 earlier problem goals, 2/2 controls, 1/1 taught joined form and one extra German calculation. Both default revisions made identical decisions in replay; the joined form needed the personal rule. The operator reported all eleven answers correct and heard once, including three from Standard Hermes.

| From gateway receipt, median | Response ready | First audio file ready | Total main LLM calls |
| --- | ---: | ---: | ---: |
| FastPath (n=8) | 1.6665 s | 3.659 s | 0 |
| Standard Hermes (n=3) | 8.853 s | 11.743 s | 6 |

Different requests, not a paired comparison. File readiness measures neither audible playback nor speech completion. Do not pool these timings or coverage counts with RC1.

### Recognition microbenchmark

Warm recognition p95: with rules loaded, 95% of measured recognition operations completed within this time. Alpha.4 RC2, default snapshot (3,033 expansions), 14 mixed synthetic inputs × 500:

- Windows x64, CPython 3.14.10: **43.8 µs** (median of three processes' p95 values).
- Raspberry Pi 3 Model B, ARM64, CPython 3.14.9: **603.5 µs** (603.488 µs, one isolated run). The earlier RC1 ARM64 p95 was **0.602 ms**.

Reproduce from a source checkout, not the plugin ZIP, with `python -IB benchmarks/d03/perf.py`. This excludes gateway, network, Grocy, action execution, speech processing and playback.

### Synthetic recognition coverage

Historical synthetic regression results (exact target hits; the current resource update did not change these counts):

| Sample | Internal Alpha.3 | Foundation | Command Packs |
|---|---:|---:|---:|
| Known positives | 24/58 | 45/58 | 47/58 |
| Structural variations | 20/48 | 48/48 | 48/48 |
| Fresh natural formulations | 8/72 | 15/72 | 35/72 |
| Fresh voice transcripts | 2/36 | 2/36 | 20/36 |
| Clear supported reserve | 23/240 | 39/240 | 71/240 |

These are separate synthetic sets, not acoustic trials or a user population. The historical positives include sealed write recognition, not write execution. In 360 separate negative trials (180 sentences, text and synthetic voice) there were 26 raw candidates and 18 flags after synthetic resolution under the original labels, including arithmetic and sealed refusals; these are not observed real-world actions. The 85% natural-language objective was **not met**. Stock and shopping-list paraphrases are the weakest areas. Teach a precise phrase instead of assuming broad coverage.

[Release notes](CHANGELOG.md) · [Contribute](CONTRIBUTING.md) · [MIT license](LICENSE). Community project, not affiliated with or endorsed by Nous Research.
