# Hermes FastPath 0.1.0-alpha.4 — First Public Alpha

**Skip the LLM. Not the intelligence.**

**Not an offline gateway.** Successful hits skip main model inference and use no inference tokens for that answer. Hermes still initializes its provider; an exhausted quota prevented the hook from running in a device trial. A failed read can also fall back to ordinary Hermes, where provider limits apply.

- Deterministic German and English commands for time, date, weekday, two-operand arithmetic, Grocy shopping-list reads and single-product stock quantities. Successful SDK turn vetoes skip main model inference.
- Personal, data-only Command Packs. Teach, inspect, validate and preview locally; explicitly activate or roll back a profile selection, then reload Hermes. Optional reason codes and timings omit transcripts and credentials.
- Read-only FastPath runtime. No setting, CLI command or pack can activate writes. Ordinary Hermes and independent integrations are **not** restricted by FastPath.
- Offline integration target: Hermes v1.1.1 / SDK 0.1.0-beta, Windows x64 CPython 3.14. The other runtime and deployment boundaries are in the [guide](GUIDE.md). No guarantee of device playback or response latency.
- Added bounded shopping-list, time, weekday and quantity phrases, and a separate, disabled-by-default German clock voice alias. Personal alternatives can cover joined speech; product aliases require explicit operator review. No automatic splitting or translation.
- Limited paraphrase coverage, especially stock and shopping lists. The synthetic 85% objective was missed. In the earlier RC1 Pi trial, 4/10 spontaneous hits were confirmed. Documented requests went from 11/12 handled to 12/12 with retries and taught requests from 2/3 to 3/3 with a repeat. These are **not** field results for the updated resources. See [examples and results](README.md).

Use the verified source ZIP and [installation instructions](GUIDE.md). Alpha.1–Alpha.3 were internal builds. Earlier operators: stop and back up first; explicit `writes: false` required for a supported upgrade or restore. Never overlay a package or discard private state.
