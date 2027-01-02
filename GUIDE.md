# Install and operate FastPath

## Verify first

For trusted local profiles only. Target Hermes v1.1.1 (`4f19896848cf7d09d934ec99c12f1c2e6c7de6ec`), SDK 0.1.0-beta. Windows x64 CPython 3.11–3.14 standalone; full disposable host checks on 3.14 only. An earlier Alpha.4 candidate was installed and rolled back on Linux ARM64, not a general compatibility guarantee. A usable Hermes provider runtime may be required even for local commands. Use the same non-admin account as Hermes, a local private filesystem and an absolute Python path with PyYAML (normally supplied by Hermes) and IANA zone data. No pip install of the plugin. Don't change a serving Python environment.

1. Get `hermes-fastpath-0.1.0-alpha.5.zip` and `SHA256SUMS` from the [release](https://github.com/AndManGames/hermes-fastpath/releases/tag/v0.1.0-alpha.5). Compare SHA-256 with the trusted published checksum (`Get-FileHash .\hermes-fastpath-0.1.0-alpha.5.zip` or `sha256sum hermes-fastpath-0.1.0-alpha.5.zip`). Stop on any mismatch. Extract into a **new private folder outside Hermes**, without modifying line endings. Keep this folder for management. Run commands below from the extracted root containing `install.py`.
2. Check `hermes --version`, `hermes config path`, `hermes plugins list --enabled --plain` and `hermes gateway status`. Identify the exact profile the gateway uses; choose the **directory containing config.yaml**, not the file. No competing FastPath install. Verify the trusted deployment with `hermes plugins validate ./plugin/hermes-fastpath --require-sdk`. Never point these instructions at another profile by trial and error.
3. Set up one shell shortcut. Substitute actual absolute paths. Save the definitions with a fixed absolute installer path in your own shell profile to reuse them. The launcher prints the selected profile, checks package identity and never discovers profiles, obtains credentials or restarts Hermes. The CLI runs from the verified release copy and requires the same installed bytes.

PowerShell:

```powershell
$fpPython = 'C:\absolute\path\to\python.exe'
$fpHome = 'C:\absolute\path\to\profile'
$fpScript = (Resolve-Path .\install.py).Path
function fppkg { & $fpPython -X utf8 -IB $fpScript --profile $fpHome @args }
function fp { fppkg cli @args }
& $fpPython -IB -c "import sys,yaml,zoneinfo; print(sys.version,zoneinfo.ZoneInfo('UTC'))"
```

Bash:

```bash
fpPython=/absolute/path/to/python
fpHome=/absolute/path/to/profile
fpScript="$PWD/install.py"
fppkg() { "$fpPython" -X utf8 -IB "$fpScript" --profile "$fpHome" "$@"; }
fp() { fppkg cli "$@"; }
"$fpPython" -IB -c "import sys,yaml,zoneinfo; print(sys.version,zoneinfo.ZoneInfo('UTC'))"
```

## Install and activate

Wait for idle; stop the gateway (`hermes gateway stop` for a CLI-managed service, Ctrl+C for foreground), and stop other users of that profile. Check it is stopped. Back up `config.yaml`, private `.env`, any existing `plugins/hermes-fastpath` and `plugin-data/hermes-fastpath` including SQLite sidecars and any legacy journal to protected local storage. Verify a separate extraction and compare file hashes. `--stopped` is your confirmation, **not** service control or a backup. Package changes require exclusive access.

On POSIX the profile and `plugins` directory must belong to the installing account and must not be group- or world-writable. If verification fails, stop and have the owner check other users, plugins, ACLs and maintenance workflows. Do not change permissions recursively or bypass the check. Keep these conditions for CLI use, not just installation.

For a new installation merge only the following under your existing `plugins` mapping in `config.yaml`, no duplicate keys. Start with clock and calculator. Default integrations otherwise include Grocy if credentials are available.

```yaml
plugins:
  entries:
    hermes-fastpath:
      settings:
        options:
          platforms: [gadget]
          languages: [de, en]
          integrations: [clock, calculator]
          writes: false
          metrics: true
```

```text
fppkg --stopped install
fppkg verify
hermes plugins enable hermes-fastpath
hermes plugins list --enabled --plain
hermes gateway start
```

Use your existing service manager instead if appropriate, or `hermes gateway run` in foreground. Inspect the active read-only version in private logs. Ask **Wie spät ist es?** on an admitted Gadget. Check `FastPath hit clock.time` and the correlated zero main API calls; a spoken answer alone does not establish routing. Disable `metrics` after verification if desired. Reload after settings or revision changes: drain, then `hermes gateway restart` for a CLI-managed service, or stop/start the original foreground process or service. No automatic reload.

## Configuration

**Fallback** means that FastPath does not handle the request and the original request continues through the standard Hermes processing path. An explicit local refusal instead ends the turn without performing a read.

See [example options](examples/config.yaml). Use YAML booleans. Unknown settings or invalid resources disable FastPath, not the agent. `enabled` defaults true. `platforms` defaults to `[gadget]`, `languages` to `[de, en]`. Restrict both `senders` and `chats` to exact quoted IDs (omitted means unrestricted within admitted sources; `[]` denies all). Optional `intents` further limits the seven reads in the README and any separately granted writer actions. Disabled intents fall through. `timezone` is an IANA zone; omitted uses local time. Arithmetic takes two operands, one operation (+, −, ×, ÷, percentage-of), no chains, grouping or exponent notation. Some bare numeric audio fragments can be interpreted as arithmetic. Leave `voice_opt_ins` empty by default. Two independent German clock aliases can mean a reference to something else: `de.time-das` for “wie spät ist das” and `de.hours-das` for “wie viel Uhr ist das” (also with “wieviel”). Only enable a form you want interpreted as the **current local time**, for example `voice_opt_ins: [de.hours-das]` under `options`. Both require the complete voice envelope; neither applies to text or enables the other. Reload after editing. CLI previews use the language selection, not live SDK options; they do not enable these aliases.

For Grocy, review [security](SECURITY.md), restrict sources, add `grocy` to integrations and supply `GROCY_URL` (trusted HTTPS base without `/api`, query or embedded credentials) and `GROCY_API_KEY` through the selected Hermes profile's secret settings, never command arguments. No MCP child credentials are discovered. Verify `list_id` against the Grocy list selector or authorized `GET /api/objects/shopping_lists`; never guess. A shopping-list read returns **all open items on that one list**, never a subset filtered by purchase date, person or store. Only enable it where the entire list can be spoken safely. Stock uses fresh product records independently of the list. Use distinct `aliases` mapped to checked positive product IDs for difficult names. One to five words, letters, spaces and hyphens; names and free-text rows are spoken as stored, quantities in stock units. Unknown, ambiguous, inactive or unsafe data can cause fallback. Socket `timeout` defaults to 2 s (0.1–3); action budget up to 10 s. `verbose`, `metrics` and `diagnostics` are optional, off by default.

**Multilingual example (synthetic):** an English stock question can use a German product name. If the stored name is `Hafermilch`, try “How much Hafermilch do we have in stock?” If the recognizer instead delivers `oat milk`, first verify that the intended active product really has ID `42` in this example and that no different product has that English name. An operator could then set `aliases: {"oat milk": 42}` under `options` and reload. Substitute your own checked ID; do not copy this number. Alias and exact matches must agree on one product. No automatic translation, guessing, product creation or alias learning.

### Shopping-list membership

New in Alpha.5: enabling Grocy without an intent allowlist also enables `grocy.contains`. If you restrict `intents`, add `grocy.contains` explicitly to allow it. It requires a verified `list_id`. The same `{product}` slot works in personal rules.

Try “Is tea on my shopping list?”, “Are peas on our shopping list?” or “Sind Nudeln auf der Einkaufsliste?” using a catalog name or a verified alias. FastPath checks fresh lists, rows and products. Only an open row linked to that product on the selected list counts. A known, active product with no matching open row gets a negative answer only if all open rows can be accounted for. Free text and missing links cannot prove absence. Unknown or ambiguous names get an uncertain answer, not a guess. No unrelated notes are spoken. Unsupported phrasing and disabled intents still fall through to Hermes.

### Keep failed Gadget reads local

Set `gadget_local_grocy: true` under plugin options to answer a failed admitted Gadget list, membership or stock read with local uncertainty instead of handing the request to Hermes. There is no second network attempt. With German membership enabled, this also stops otherwise unmatched phrases containing “auf der Einkaufsliste”, “auf meiner Einkaufsliste” or “auf unserer Einkaufsliste” (including ambiguous or negated questions). This can suppress unrelated questions containing those words. It grants no permissions and is independent of the writer.

Default `false` preserves ordinary fallback. This is not a general privacy filter: other platforms, missing admission, cancellation, disabled integrations, malformed input or plugin failure can still reach Hermes. Restrict other tools independently.

### Optional Grocy writer (Linux only)

Native installation from `plugin/hermes-fastpath` provides the plugin only. Neither it nor the plugin ZIP installs system services or grants permissions. Leave `writer_actions` unset for read-only behavior. `writes: true` remains invalid. The separate [writer setup and recovery guide](mutation/README.md) covers German Gadget commands, independent permissions, durable replay protection and verification. Do not enable delegation on a shared or untrusted gateway. Personal rules cannot grant it.

## Personal Command Packs

Try the [quick start](README.md) or inspect `fp --help`, `fp intent list`, `fp pack list`, `fp rule list`. Use `fp teach` interactively; choose language, phrase and existing intent. Private reads require acknowledgement. Teaching saves a **draft**. Typed sentences need a framed `{product}` or a final `{expression}` after a fixed prefix. Simple `[optional words]` and `(one|another)` are supported, not regexes or code.

German STT can join words. FastPath normalizes spacing and case, not compound boundaries. If you mean the same thing by two spellings, explicitly teach a finite alternative in a new draft, for example:

```text
fp teach --language de --pack clockdemo --id clockdemo.announce --intent clock.time --sentence "(Wanduhr ansagen|Wanduhransagen)" --save
fp explain --voice "Wanduhr ansagen"
fp explain --voice "Wanduhransagen"
fp test --voice "Wanduhr nicht ansagen"
fp validate
fp diff
```

Expect the first two to match and the negation to abstain. Review, activate and reload as above, or discard only this demo draft. If a form already exists, edit its personal rule instead of registering a duplicate. This example means local time, not control of a clock.

Review all [example pack](examples/pantry.json) rules, then replace `ABSOLUTE_FILE` below with its trusted absolute local path. Imports copy JSON (schema 1, ID, positive revision, language and rules). At most 14 local packs, 128 KiB and 256 rules per pack, 64 alternatives per rule, 4,096 total expansions including defaults. Masks still count.

```text
fp pack import ABSOLUTE_FILE
fp pack show pantry
fp validate
fp diff
fp explain --voice "Pantry count for rice"
fp test "Pantry count for rice and beans"
fp activate
fp revision list
fp test --active "Pantry count for rice"
```

Expect the first phrase to match structurally and the conjunction to abstain. A preview never resolves products, executes, tests permissions or proves what is live. `test` uses the draft unless `--active`; exit 0 match, 1 abstain, 2 error. Use `activate --expect TOKEN` with the full draft token from `validate` when scripting. Reload deliberately. `fp rule disable pantry.count` or `fp pack disable pantry` stages a mask. `fp pack export pantry` prints definitions, not grants or local masks. Keep outputs private. `fp draft discard` loses pending edits. `fp rollback` selects the previous disk revision; `fp rollback ID` selects a checked one. Resolve any draft first. Check masks, run `fp doctor`, reload. Rollback does not clear history.

## Upgrade, recovery and uninstall

- ZIP installer only: stop all profile users and verify backups. **Never overlay code.** `upgrade` accepts only the pinned public Alpha.4 plugin. Keep both verified installer folders. For both directions, drain and stop any writer first, reconcile outstanding operations and preserve the current ledger. Require explicit `writes: false`; remove `writer_actions`, `gadget_local_grocy` and Alpha.5-only intent names. Review access: Grocy without an allowlist enables membership in Alpha.5.
- Language resources changed. With the installed version's CLI, record the active revision, finish drafts, export or retain the original pack sources and record masks and disabled packs. Select `fp rollback defaults` before switching. **Do not start with defaults if you rely on masks.** Run the Alpha.5 installer `fppkg --stopped upgrade`. Import trusted packs again, reapply restrictions, review contrasts, validate, diff and activate before restart. Old revisions remain on disk; a snapshot mismatch is not approval to use new resources.
- To revert, use the same stopped/defaults procedure and Alpha.5 `fppkg --stopped restore`. It verifies and stages only the saved Alpha.4 code. Use the Alpha.4 CLI to select the recorded Alpha.4 revision (`fp rollback REVISION`). In either direction use the matching installer for `fppkg verify`, check effective settings and enablement, then restart and verify reads. No automatic migration of native installs, other versions or writer services.
- For removal, disable via `hermes plugins disable hermes-fastpath`, confirm disabled, then `fppkg --stopped remove`. Restart only when verified. The helper moves the package out of discovery and preserves settings and both stores. Do not use a purge command.
- Wrong profile, digest, ACL or malformed resource? Stop. Check the printed profile, trusted permissions, active revision and `fp doctor`. If resources changed, review `fp draft refresh`, validate, diff, explicitly activate and reload only if compatible. The private store is `plugin-data/hermes-fastpath/commands-v1`; use owner-only files and directories (POSIX 0600/0700; Windows owner, Administrators and SYSTEM). Never copy a database across profiles. An interrupted swap can leave the destination absent: keep Hermes stopped, verify the retained package against your backup and restore **only** the missing package. Preserve newer journal fences and data. For damaged state recover a consistent private backup to the original path. Never reset security settings to make activation pass.

## Troubleshooting

- **Quota or provider error, no FastPath decision:** the tested gateway resolves the model runtime before the turn hook. STT may have completed, yet Hermes can return an error with zero inference calls before FastPath runs. Check provider availability or wait for the quota to recover before retrying a harmless read. A FastPath hit skips main inference and its tokens, not provider setup. This is not offline operation.
- **Miss followed by a provider error:** check the failure before the fallback separately. Check admission, transcript, integration, language, profile, activation, list ID, unique product, timeout and `diagnostics` reason code privately. A translated name may fail even when the sentence matched. Do not post logs. Recheck ordinary tool permissions independently.
- **Old or changed language resources:** a selected pack is bound to the reviewed resources. Review any conflicts and masks before refreshing a draft. Never bypass a failed verification or copy another profile's database.
