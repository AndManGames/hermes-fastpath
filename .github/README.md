<h1 align="center"><img src="assets/fastpath.svg" width="100%" alt="Hermes FastPath — Skip the LLM. Not the intelligence."></h1>

<p align="center">
  <a href="https://github.com/AndManGames/hermes-fastpath/actions/workflows/ci.yml"><img alt="CI on main" src="https://github.com/AndManGames/hermes-fastpath/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <a href="https://github.com/AndManGames/hermes-fastpath/releases/tag/v0.1.0-alpha.5"><img alt="Prerelease v0.1.0-alpha.5" src="https://img.shields.io/badge/release-v0.1.0--alpha.5-8250df"></a>
  <a href="../GUIDE.md"><img alt="Standalone Python 3.11 to 3.14" src="https://img.shields.io/badge/Python-3.11%E2%80%933.14-27669c"></a>
  <a href="../LICENSE"><img alt="MIT license" src="https://img.shields.io/badge/license-MIT-087965"></a>
</p>

**Hermes FastPath** is a lightweight command-routing plugin for [Hermes Agent](https://github.com/NousResearch/hermes-agent). Get the time, calculate a percentage or read your shopping list without waiting for the main LLM to choose a tool. **Teach it your own phrases** for supported commands. Other requests continue through Hermes as usual.

[**Try the demo**](#try-the-demo) · [**Install**](#quick-start) · [Commands](#supported-commands) · [Personal commands](#teach-your-own-phrases) · [Architecture](#how-it-works) · [Benchmarks](#benchmarks) · [Contribute](#contribute)

## 21.6× median paired speedup — zero main-model inference

**On 50 supported text pairs**, FastPath returned the answer sooner every time. We sent five fixed English requests ten times each to the same Hermes gateway setup, with and without FastPath. Standard Hermes used GPT-5 Mini via OpenRouter (Azure).

<p align="center"><a href="../benchmarks/d05/main-01/README.md"><img src="assets/benchmark.svg" width="880" alt="Response-ready latency, FastPath vs Standard Hermes: median 136 vs 3,026 ms; p95 151 vs 3,925 ms. 50 supported text pairs."></a></p>

Both modes answered **50/50** correctly. FastPath made **0 main-model calls**, Standard Hermes **90**. Median time saved within a pair: **2.873 seconds**. The speedup is the median of the individual pair ratios.

**On four unmatched pairs**, both modes called the model. FastPath was slower in three (median paired difference: 175 ms slower). That's too few to isolate routing overhead. This test doesn't measure voice or everyday coverage, and Hermes still needs a working provider.

[**Results and limitations**](../benchmarks/d05/main-01/README.md) · [Protocol](../benchmarks/d05/main-01/protocol.md) · [Trial data](../benchmarks/d05/main-01/trials.jsonl) · [Reproduce offline](../benchmarks/d05/main-01/README.md#reproduce-the-analysis-without-credentials)

## Key features

- ⚡ Skip main LLM inference for supported commands.
- 🎯 Match one complete German or English request against explicit rules.
- 🛠️ Add personal phrases without training a model.
- 🪶 Run on a Raspberry Pi 3 with no extra routing service.
- 🔀 Keep Standard Hermes for everything FastPath doesn't handle.

## Try the demo

From a **repository checkout**, run these three fixed examples with Python 3.11–3.14. No Hermes installation, API key, Grocy or network needed.

```console
$ python -IB .github/demo.py
What is 20% of 80?
  → The result is 16.
Wie spät ist es?
  → clock.time (match only)
Why is the sky blue?
  → No match. Leave to Hermes.
```

The calculator **executes** the first request. The second **matches** the clock rule without reading the time. The third **doesn't match** and would continue through Hermes in a gateway. The demo sends nothing.

## Quick start

**[Download v0.1.0-alpha.5](https://github.com/AndManGames/hermes-fastpath/releases/tag/v0.1.0-alpha.5) · [Installation guide](../GUIDE.md#verify-first)**

Tested with Hermes Agent v1.1.1, SDK 0.1.0-beta and Gadget. Standalone: CPython 3.11–3.14. Full Windows host checks: 3.14. Use the verified ZIP below. Native Git installation from `plugin/hermes-fastpath` has been tested separately; this does not mean FastPath is listed in the Marketplace.

1. Download `hermes-fastpath-0.1.0-alpha.5.zip` and `SHA256SUMS`, not GitHub's generated source archives. Verify the checksum **before extracting**.
2. Follow the guide to select a private profile, stop Hermes, verify backups, install, enable and restart. It also defines the `fp` shell shortcut.
3. Try **What time is it?** and **What is 20% of 80?** on an admitted device. Grocy is optional.

> [!IMPORTANT]
> **FastPath is read-only by default.** German mutations need the [separate Linux writer ZIP and explicit grants](../mutation/README.md). Native installation does not install these services. Device authorization does not identify a speaker. A miss or failed read can reach the model and tools with their own permissions. Hermes prepares the provider first, so a quota limit can stop even a clock request. This is not an offline gateway. [Security and privacy](../SECURITY.md)

## Supported commands

| Command | English | Deutsch |
| --- | --- | --- |
| Time | What time is it? | Wie spät ist es? |
| Date | What is today's date? | Welches Datum haben wir? |
| Weekday | What day of the week is it? | Welcher Wochentag ist heute? |
| Calculate | What is 20% of 80? | Was ist 5 mal 3? |
| Shopping list | Read my shopping list. | Was steht auf meiner Einkaufsliste? |
| Stock | How much milk do we have in stock? | Wie viel Milch haben wir auf Lager? |
| On the list? | Is tea on my shopping list? | Sind Nudeln auf der Einkaufsliste? |

[Shopping-list membership](../GUIDE.md#shopping-list-membership) checks a single product without reading out unrelated items.

**Optional Grocy reads** send direct network GET requests outside Hermes tool approval. Hermes supplies the active profile's `GROCY_URL` and `GROCY_API_KEY`. Use a trusted HTTPS endpoint: HTTP exposes the key and data.

A list read speaks **all open items** on one configured list. Stock needs one current, unambiguous product. Keep the catalog name when switching languages, or [review an alias](../GUIDE.md#configuration). A paired device doesn't identify the speaker. Others may hear the reply.

## Teach your own phrases

The examples above use built-in rules. A personal **Command Pack** groups your own alternatives for existing commands. If speech recognition joins two words, teach both forms explicitly. In Bash, use the guide's `fp` shortcut with a private test profile and no pending edits:

```bash
fp teach --language de \
  --pack clockdemo \
  --id clockdemo.announce \
  --intent clock.time \
  --save --sentence \
  "(Wanduhr ansagen|Wanduhransagen)"
fp explain --voice "Wanduhransagen"
fp validate
fp diff
```

This saves a **draft**. Check that `fp test --voice "Wanduhr nicht ansagen"` still finds no match (exit 1). Review the diff, run `fp activate`, then drain and reload Hermes. To undo, run `fp rollback` and reload again.

Keep sensitive phrases out of shell history with interactive `fp teach` and `fp test --stdin`. [Command Packs and recovery](../GUIDE.md#personal-command-packs)

## How it works

<p align="center"><img src="assets/route.svg" width="720" alt="Hermes checks access and processes input. Provider preparation can stop the request before FastPath. FastPath checks rules and policy. A read or explicit refusal skips main LLM inference. Misses and failed reads continue unchanged through Standard Hermes. Hermes delivers both paths' replies."></p>

A successful read or an explicit local refusal ends the turn with `BlockTurn`. A refusal is **not** a successful read. Otherwise Standard Hermes receives the original input. Matched wording can be withheld from history while the assistant's reply, including a private list, can reach a model in later turns.

## Benchmarks

The [paired gateway text study](../benchmarks/d05/main-01/README.md) measures complete text responses. The voice and recognition measurements below answer different questions.

### Real-world voice latency

One StickS3 session on a Raspberry Pi 3 Model B (Alpha.4 RC2). Eight FastPath executions used **no main LLM inference**. Three different requests went through Standard Hermes. **Not a controlled speedup comparison.**

<p align="center"><img src="assets/voice.svg" width="720" alt="Median response ready: FastPath (n=8) 1.67 s, Standard Hermes (n=3) 8.85 s. First audio file ready: 3.66 s and 11.74 s, respectively. Different requests."></p>

Timing starts at gateway receipt. The first audio file being ready measures neither audible playback nor speech completion.

### Recognition microbenchmark

**Warm recognition p95** means that, with rules already loaded, 95% of measured recognition operations completed within the indicated time. This is not the time to answer.

<p align="center"><img src="assets/recognition.svg" width="720" alt="Warm recognition p95 only: Windows x64 43.8 µs; Raspberry Pi 3 Model B 603.5 µs. Both below one millisecond."></p>

<details>
<summary>Reproduce the recognition benchmark</summary>

From a checkout, run `python -IB benchmarks/d03/perf.py`. The default workload repeats 14 synthetic inputs 500 times with 3,033 compiled entries. No gateway, network, Grocy, speech processing or action execution is timed.

Alpha.4 RC2: Windows x64, CPython 3.14.10, **43.8 µs** (median of three runs' 95th percentiles). Raspberry Pi 3 Model B, ARM64, CPython 3.14.9, **603.5 µs** (one run, 603.488 µs before rounding). No desktop voice trial or latency guarantee.

</details>

### Recognition coverage

One operator reported **all eleven replies correct and heard once** in the RC2 session. Three came from Standard Hermes and don't count as FastPath successes.

| Follow-up trial | Successful FastPath executions |
| --- | ---: |
| New spontaneous questions, first pass | 2 of 3 |
| Previously missed goals, asked again | 2 of 4 |
| Documented controls | 2 of 2 |
| Taught phrase, joined by speech recognition | 1 of 1 |
| Extra German calculation | 1 of 1 |

Both default rule revisions made the same decisions in replay. The personal alternative enabled the joined form. These targeted trials don't establish a general recognition rate. In RC1, only **4 of 10** spontaneous attempts were confirmed hits; one lacked a separate trace. The historical 85% language goal was **not met**. [First attempts, retests and synthetic results](../README.md#known-limitations)

## Known limitations

Ask for one thing at a time. Unfamiliar wording, combined questions and ambiguous products can still miss. Recognizing a stock question doesn't mean the product will resolve. FastPath can't write data or dispatch arbitrary tools. [Troubleshooting](../GUIDE.md#troubleshooting)

## Roadmap

Possible directions, not commitments: broader phrase coverage, easier teaching with more Command Pack examples, clearer diagnostics, and investigation of earlier interception in Hermes.

## Contribute

[Suggest a phrase](https://github.com/AndManGames/hermes-fastpath/issues/new?template=phrase.yml) with **two invented sentences**: one that should match and one similar sentence that must not. Keep real transcripts, logs, shopping lists and household details private.

[Report a bug](https://github.com/AndManGames/hermes-fastpath/issues/new?template=bug.yml) · [Get help](SUPPORT.md) · [Contributor guide](CONTRIBUTING.md) · [Report a security issue privately](../SECURITY.md) · [Code of conduct](CODE_OF_CONDUCT.md)

[MIT](../LICENSE) · [Release notes](../CHANGELOG.md) · Independent community plugin, not affiliated with or endorsed by Nous Research.
