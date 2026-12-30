<h1 align="center"><img src="assets/fastpath.svg" width="100%" alt="Hermes FastPath — Skip the LLM. Not the intelligence."></h1>

<p align="center">
  <a href="https://github.com/AndManGames/hermes-fastpath/actions/workflows/ci.yml"><img alt="CI on main" src="https://github.com/AndManGames/hermes-fastpath/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <a href="https://github.com/AndManGames/hermes-fastpath/releases"><img alt="First public alpha" src="https://img.shields.io/badge/release-alpha-8250df"></a>
  <a href="../GUIDE.md"><img alt="Python 3.11 to 3.14" src="https://img.shields.io/badge/Python-3.11%E2%80%933.14-27669c"></a>
  <a href="../LICENSE"><img alt="MIT license" src="https://img.shields.io/badge/license-MIT-087965"></a>
</p>

**A shortcut for everyday questions in [Hermes Agent](https://github.com/NousResearch/hermes-agent).** FastPath recognizes complete German and English commands locally. A match can tell the time, do the math or read from Grocy without a main model call. Ask something else and Hermes takes over.

[**Try the demo**](#try-the-demo) · [Install](../GUIDE.md) · [Teach a phrase](#teach-a-phrase) · [Field results](#field-results) · [Contribute](CONTRIBUTING.md)

## Try the demo

From a **repository checkout**, run this with Python 3.11–3.14. No Hermes profile, API key, model or Grocy server required.

```console
$ python -IB .github/demo.py
What is 20% of 80?
  → The result is 16.
Wie spät ist es?
  → clock.time (match only)
Why is the sky blue?
  → No match. Leave to Hermes.
```

The demo checks three fixed examples in memory. Only the arithmetic runs. It doesn't send the last question anywhere.

> [!IMPORTANT]
> **Read-only applies to FastPath, not to Hermes.** A miss or failed read can reach the model and its tools with their own permissions. Hermes can also check provider availability *before* FastPath runs. A hit skips main inference; it doesn't make the gateway offline. [Security and privacy](../SECURITY.md)

## Six things you can ask

| Command | English | Deutsch |
| --- | --- | --- |
| Time | What time is it? | Wie spät ist es? |
| Date | What is today's date? | Welches Datum haben wir? |
| Weekday | What day of the week is it? | Welcher Wochentag ist heute? |
| Calculate | What is 20% of 80? | Was ist 5 mal 3? |
| Shopping list | Read my shopping list. | Was steht auf meiner Einkaufsliste? |
| Stock | How much milk do we have in stock? | Wie viel Milch haben wir auf Lager? |

**Start with the clock and calculator.** For a real gateway, use the [release ZIP and checksum](https://github.com/AndManGames/hermes-fastpath/releases), not GitHub's generated source archives. [Verify, back up and install](../GUIDE.md#verify-first) with the gateway stopped. The guide defines the `fp` shell shortcut. Target: Hermes Agent v1.1.1, SDK 0.1.0-beta and Gadget.

**Grocy is optional.** A list read speaks **all open items** on one configured list. Stock needs one current, unambiguous product. Keep the catalog name when switching languages, or [review an alias](../GUIDE.md#configuration). A paired device doesn't identify the speaker. Replies can be heard by others and retained in conversation history.

## Teach a phrase

Speech recognition sometimes joins two words. Instead of guessing where to split them, teach exactly the two forms you want. In a private test profile with no pending edits:

```sh
fp teach --language de --pack clockdemo --id clockdemo.announce --intent clock.time --sentence "(Wanduhr ansagen|Wanduhransagen)" --save
fp explain --voice "Wanduhransagen"
fp validate
fp diff
```

This saves a **draft**. Check that `fp test --voice "Wanduhr nicht ansagen"` still abstains (exit 1). Review the changes, run `fp activate`, then drain and reload Hermes. `fp rollback` and another reload undo the selection. [Command Packs guide](../GUIDE.md#personal-command-packs)

## Field results

One operator tested the alpha on a Raspberry Pi 3 Model B with a StickS3. **All eleven replies were correct and heard once** according to the operator. Three came from ordinary Hermes. Those are not FastPath hits.

| Follow-up trial | FastPath handled |
| --- | ---: |
| New spontaneous questions, first pass | 2 of 3 |
| Previously missed goals, asked again | 2 of 4 |
| Documented controls | 2 of 2 |
| Taught phrase, joined by speech recognition | 1 of 1 |

An extra German calculation also worked. Across the eight hits, median time from gateway receipt was **1.67 s to response ready** and **3.66 s to the first audio file**, with zero main model calls. Neither time measures playback.

<details>
<summary>What the numbers do and don't show</summary>

The two default language revisions made the same decisions in replay. The explicitly taught phrase made the difference for the joined form. These small, different sets of questions don't establish a speedup or a general recognition rate. The historical 85% language goal was missed. Unfamiliar wording, combined questions and ambiguous products can still fall through.

For the earlier trial, architecture diagram and synthetic results, see the [archive README](../README.md#known-limitations). For speech, provider or installation problems, see [troubleshooting](../GUIDE.md#troubleshooting).

</details>

## Help with the next phrase

A useful contribution can be just **two invented sentences**: one that should match and one similar sentence that must not. Please keep transcripts, logs, shopping lists and identifying details private.

[Suggest a phrase](https://github.com/AndManGames/hermes-fastpath/issues/new?template=phrase.yml) · [Report a bug](https://github.com/AndManGames/hermes-fastpath/issues/new?template=bug.yml) · [Get help](SUPPORT.md) · [Contributor guide](CONTRIBUTING.md) · [Code of conduct](CODE_OF_CONDUCT.md)

[MIT](../LICENSE) · [Release notes](../CHANGELOG.md) · Independent community plugin, not affiliated with or endorsed by Nous Research.
