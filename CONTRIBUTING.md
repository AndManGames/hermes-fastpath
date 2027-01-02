# Contributing to the alpha

Start with a synthetic unsupported example, its language, text vs speech envelope, expected intent and a close negative. Do not submit actual private transcripts, logs, keys, device IDs, addresses, profile files or household catalogs. For vulnerabilities use [private reporting](SECURITY.md).

Propose a small schema-1 JSON pack like [pantry](examples/pantry.json), or edit `plugin/hermes-fastpath/fastpath/languages/{de,en}.json`. Supply original MIT-compatible material and provenance. Do not copy third-party sentence corpora. Add whole-command positives, negation, ambiguous slots, unrelated near matches and admission contrasts. No permission grants, executable pack actions, remote registry or supported Python extension ABI. Propose future integrations as separate discussions.

Use an isolated Python 3.11–3.14 environment at the source root:

```text
python -m pip install --only-binary=:all: -r requirements-dev.txt
python -B -m pytest -q
ruff check .
ruff format --check .
mypy
python -IB benchmarks/d03/perf.py
```

SDK contract tests require a trusted Hermes v1.1.1 source on the test import path. For the upgrade rehearsal set `FASTPATH_ALPHA4` to the verified Alpha.4 ZIP's extracted `plugin/hermes-fastpath` directory; otherwise it skips. Never use a serving profile. For performance run three separate processes; report p50/p95/p99 per workload. The benchmark builds default and maximum snapshots, times recognition separately from allocation sampling, and never executes handlers. Historical comparative corpora and earlier private builds are not dependencies or public fixtures. The installer pins exact LF package bytes: after a reviewed plugin change, regenerate `CURRENT` from the sorted relative path components, hashing each POSIX path + NUL + raw SHA-256 of its file into one SHA-256. Do not bypass a failing integrity check.

Project code, docs and original language resources: MIT. No vendored third-party code or model. Runtime: Python standard library (PSF), host Hermes/SDK (MIT), system zone data or tzdata (Apache-2.0 package); installer uses the host's PyYAML (MIT). Test and analysis tools are development-only. Contributions under MIT.
