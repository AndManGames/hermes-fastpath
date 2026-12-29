# Hermes FastPath · 0.1.0-alpha.4

**Skip the LLM. Not the intelligence.**

Ask for the time, calculate a percentage or read a shopping list without waiting for a model to pick a tool. FastPath is an independent, configurable command-routing plugin for Hermes Agent. It recognizes whole German and English commands locally. It is an **alpha**, not a general language model or a replacement for Hermes, speech recognition or TTS.

**What “skip” means:** a successful FastPath hit skips main model inference and spends no inference tokens on that answer. It does **not** make Hermes offline. In the tested Hermes gateway, an exhausted model-provider quota stopped a transcribed request **before** the plugin ran. The host can still use network services, auxiliary models and later conversation history.

**Read-only applies to FastPath alone.** A miss, disabled command, missing admission, failed read or unavailable plugin can reach ordinary Hermes with the original input, including tools and MCP integrations with their own permissions. Restrict those separately. A device is not a verified speaker. Read [Security](SECURITY.md) before enabling private reads.

| Capability | Deutsch | English |
|---|---|---|
| `clock.time` | Wie spät ist es? | What time is it? |
| `clock.date` | Welches Datum haben wir? | What is today's date? |
| `clock.weekday` | Welcher Wochentag ist heute? | What day of the week is it? |
| `calculator.calculate` | Was ist 5 mal 3? | What is 20% of 80? |
| `grocy.list` | Was steht auf meiner Einkaufsliste? | Read my shopping list. |
| `grocy.stock` | Wie viel Milch haben wir auf Lager? | How much milk do we have in stock? |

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
   local or GET     |           ordinary Hermes
         |          |           model and tools
         +----------+------------------+
                    |
          Hermes delivery (may use TTS)
```

A successful read or recognized refusal returns an SDK `BlockTurn`, skipping the main inference loop. Unsupported commands are not rewritten. In disposable Hermes tests later model requests included a withheld placeholder instead of the matched user wording **and the actual assistant reply**. That can include private inventory. This is not a promise of zero network traffic or history erasure.

## Quick start

Target: Hermes Agent v1.1.1, SDK 0.1.0-beta, Gadget. Tested offline on Windows x64 (both isolation modes, CPython 3.14); standalone runtime and CLI target CPython 3.11–3.14. An earlier candidate ran on Linux ARM64; see the scope of the field observations below. No new runtime service. The package is a source ZIP, not a pip distribution.

1. Follow [Install and operate](GUIDE.md) to verify the ZIP, bind `fp` to one profile and install with Hermes stopped. Enable `hermes-fastpath`, restart deliberately and ask **Wie spät ist es?** on an admitted device.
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

## Known limitations

Recognition is deliberately bounded. Ask for one thing. “What time was it?”, “How much milk and tea do we have?” and “Why is the sky blue?” are not supported. No context inference, fuzzy names, automatic learning, user code, write actions or generic tool dispatch. No speed or zero-error guarantee.

A provider outage or quota limit can stop a request before the hook. A zero call counter by itself is not a hit. See [troubleshooting](GUIDE.md#troubleshooting). Speech can merge words or translate a product name; explicit alternatives and reviewed product aliases are separate settings.

### Earlier field trial (Alpha.4 RC1, not the current language revision)

One operator, StickS3, Raspberry Pi 3 Model B, Debian Trixie ARM64, Python 3.14.9, Hermes Agent v1.1.1 / SDK 0.1.0-beta and Gadget 0.7.0:

- **Spontaneous:** 4 confirmed hits in 10 reported attempts, five ordinary fallbacks and one request without a separate gateway trace. A correct answer from ordinary Hermes is not a FastPath hit.
- **Documented:** the right intent was recognized on all 12 requests (six commands in two languages), 11 handled on the first attempt. A translated product name did not resolve; ordinary Hermes then hit a provider limit. A repeat stopped before FastPath. After quota reset, using the catalog name brought the total to 12/12 including retests.
- **Taught:** 2/3 first pass, 3/3 after repeating a phrase whose words had been joined by STT. All three intentional fallbacks reached ordinary Hermes. The operator reported correct answers and single playback apart from the noted exceptions, and found the speed sufficient for everyday use.
- **19 confirmed hits** across the session and repeats, zero main inference calls on those hits. Median from gateway receipt: **1.59 s to response ready, 3.47 s to first audio file**, not to playback or end of speech. Observational timings, not a controlled comparison or representative accuracy estimate.

### Offline measurements

Windows x64, CPython 3.14.10: **43.8 µs warm recognition p95** (median of three processes, 14 mixed synthetic inputs × 500, default snapshot). The earlier RC1 ARM64 recognition-only p95 was **0.602 ms**. Neither includes gateway, Grocy, STT, TTS, network or playback. Reproduce the local workload with `python -IB benchmarks/d03/perf.py`.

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
