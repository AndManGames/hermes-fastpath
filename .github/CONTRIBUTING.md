# Contributing to Hermes FastPath

You don't need a Raspberry Pi or a Grocy account. A useful first contribution is a [pair of invented phrases](https://github.com/AndManGames/hermes-fastpath/issues/new?template=phrase.yml). German and English are welcome.

| Should match | Must not match the same route | Why |
| --- | --- | --- |
| What time is it? | What time was it? | The clock knows **now**, not a past event. |
| Wie viel Reis haben wir auf Lager? | Wie viel Reis und Tee haben wir auf Lager? | One stock question must identify **one** product. |

Use a new pair with the language, desired intent, expected slots and input type. An ordinary Hermes answer is not evidence that FastPath matched. Never paste an actual transcript, profile, secret, household catalog, log or device ID. [Report vulnerabilities privately](../SECURITY.md).

## From idea to pull request

1. Check [open issues](https://github.com/AndManGames/hermes-fastpath/issues). Discuss changes to recognition or behavior before implementation. Keep all seven reads and the separate Linux writer boundary intact. No new writes, executable packs, integrations, global spelling repairs or automatic learning.
2. Fork the repository, create a short-lived branch from `main`, and keep the change focused. Use original examples under MIT, with provenance. Do not copy a third-party language corpus.
3. For a language change, start in [the language resources](../plugin/hermes-fastpath/fastpath/languages) and [the contrast tests](../tests/test_language_delta.py). Include text and synthetic voice cases, ambiguous slots, negation, filters and a close unrelated command. Check the [package pin instructions](../CONTRIBUTING.md) after reviewing every runtime change. Do not weaken the installer or rewrite historical release checksums.
4. Open a PR against `main`. Explain the user-visible difference and include test results. Resolve conversations, update your branch when necessary and wait for **Verify FastPath**. Keep the original commits. Only **@AndManGames** merges, using a merge commit. The owner checks workflow, dependency and permission changes before running or merging untrusted code.

## Reproduce the checks

Use a clean Python 3.11–3.14 virtual environment from the repository root. Never use a serving Hermes environment. Installation of test dependencies and downloading the SDK need network access; the tests use synthetic data and loopback servers.

```sh
python -m pip install --only-binary=:all: -r requirements-dev.txt
python -m pip check
python -IB .github/demo.py
ruff check plugin tests tools benchmarks install.py .github
ruff format --check plugin tests tools benchmarks install.py .github
mypy
```

To include the SDK contract suite, put the pinned `hermes_sdk` package under `.scratch/hermes` (Git 2.25+):

```sh
git clone --filter=blob:none --no-checkout https://github.com/NousResearch/hermes-agent.git .scratch/hermes
git -C .scratch/hermes sparse-checkout set --no-cone /hermes_sdk/
git -C .scratch/hermes checkout --detach 4f19896848cf7d09d934ec99c12f1c2e6c7de6ec
```

Set `export PYTHONPATH="$PWD/.scratch/hermes"` in Bash or `$env:PYTHONPATH = (Resolve-Path .scratch/hermes).Path` in PowerShell. Then run:

```sh
python -B -c "from hermes_sdk.testing import TestHost"
python -B -m pytest -q tests .github/test_repository.py --cov=plugin/hermes-fastpath/fastpath --cov-fail-under=90
```

[CI](workflows/ci.yml) runs the suite on Windows and Linux for each supported Python minor, including admission, read-only transport, parser contrasts, teaching, storage, permissions, installation and rollback. Formatting and strict typing run on 3.14. One OS-specific test and the optional Alpha.4 upgrade fixture are expected skips per public run. Full Hermes delivery, hardware, real credentials and the Alpha.4 upgrade fixture are **not** public CI jobs.

## Project conventions

- Follow the [code of conduct](CODE_OF_CONDUCT.md). For setup questions, see [support](SUPPORT.md).
- The root [release guide](../README.md) and `RELEASE.json` describe the packaged alpha. The GitHub landing page, community files and CI are repository-only. A change to this directory does not change the ZIP.
- [Ruleset files](rulesets) describe the intended protection. They do not configure GitHub by themselves. `CODEOWNERS` requests review; it does not grant or restrict merge access.
- By contributing you agree to license your original work under [MIT](../LICENSE). No separate contributor agreement is required.
