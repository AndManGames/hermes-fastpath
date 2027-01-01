# Optional local Grocy writer

Alpha.5 · separate `hermes-fastpath-writer-0.1.0-alpha.5.zip`. Nothing here is installed by the plugin installer. `writes: true` remains invalid. With no `writer_actions`, the SDK never calls this bridge. Without an independent writer policy and socket, the plugin cannot change Grocy. Never enable this for an untrusted device, shared room, arbitrary plugins, or a gateway with shell/tool access to the writer, database, service management or other write credentials.

## Commands and limits

One admitted Gadget, one list, German only. Examples with a synthetic catalog:

- `Setze zwei Packungen Reis auf die Einkaufsliste.` Add an absent product; never increase or replace an existing row. An existing row is not confirmation of the requested quantity.
- `Entferne zwei Packungen Reis von der Einkaufsliste.` Remove only a unique, open, unchanged, note-free row with exactly that amount and unit. No partial deletion or unconditional HTTP DELETE.
- `Buche eine Packung Testrolle als Einkauf.` / `Buche eine Packung Testrolle als Verbrauch.` One separately reviewed, nonperishable product. No list synchronization or stock correction.

Explicit whole counts 1–10. Multiple units: Packungen, Packs or Liter for lists; Packungen only for stock. List products must be active and uniquely resolved with matching purchase and stock units. An exact alias is a grant: review after catalog changes. No product creation. Avoid simultaneous editing: Grocy does not enforce uniqueness. A concurrent manual add can still duplicate a row. Verification is not a transaction across HTTP calls.

**Device authorization, not speaker authentication.** Anyone who can make the paired device send audio can cause writes. The gateway process is trusted: peer credentials prove process identity, not user intent. Only serialized turns are supported; the SDK lacks an authenticated common inbound ID for delayed speech. No second confirmation. Disable other Grocy tools and isolate the gateway from privileged accounts, container sockets and credentials. Use only a separate read identity for ordinary reads and verify its effective permissions. Invalid configuration, missing admission, an unsupported phrase or timeout can still reach normal Hermes. Do not rely on phrase matching as an access control.

## Operator setup (Linux, systemd, Python 3.11+, Grocy 4.7.1)

Rehearse with disposable data first. Use a protected, version-matched checkout at `/opt/fastpath`, root owned, not writable by any service. Include `install.py`, `plugin/hermes-fastpath` and `mutation` from the same reviewed public commit. Verify both ZIPs against the release `SHA256SUMS` before extraction. Use the writer ZIP for `/opt/fastpath` and the matching plugin ZIP for the [guide](../GUIDE.md). Both contain the same plugin bytes. The plugin ZIP alone does not include the services. For a fresh, backed-up, stopped profile, run `fppkg --stopped install` and `fppkg verify` as the gateway user with PyYAML available, then enable the plugin in Hermes. Verification checks the plugin, not the writer or its permissions. Review all unit files against your host before installation.

1. Run `hermes-gateway.service` as a dedicated non-root `hermes-gateway` user. The SDK runs in its MainPID. Create a different locked system user and group `fastpath-writer`, no shell or supplementary groups. The writer needs the system bus to check MainPID and `/proc/net/tcp` to verify a root-owned IPv4 listener on the configured port (>1024). The writer connects directly over HTTP to `127.0.0.1`. It requires exactly one listening IPv4 socket on that port, owned by root and bound specifically to `127.0.0.1` (not `0.0.0.0`), with the same inode before and after connecting. Check `ss -lnt` for unintended IPv4 **and IPv6** exposure. No redirects, external proxies or remote backends. Do not run Grocy as root: a root-owned systemd socket with `ListenStream=127.0.0.1:8080` can forward to a separate unprivileged Grocy server on another local-only port using `systemd-socket-proxyd`. Protect both endpoints. The listener check is not a firewall.
2. Provision a separate Grocy identity with **only** `SHOPPINGLIST_ITEMS_ADD` for additions. This permission can also allow PUT inside Grocy; the fixed adapter sends only one specific POST and allowlisted GETs. For removal alone use a read identity. Verify resolved grants including defaults and inheritance; no administrator key. Disable automatic restocking. Restrict `/etc/fastpath-writer` to root (0700), credential files root-only (0600). Never store credentials in the gateway profile, source tree, environment variables, arguments or logs. `LoadCredential` delivers each file to the designated service.
3. Create `/etc/fastpath-writer/policy` as JSON. Replace every placeholder, including numeric IDs. `source` is the lowercase SHA-256 hex of the exact UTF-8 Gadget sender ID, **not** a password. `gateway_uid` is the numeric Linux account ID. `list` and `name` must match the selected list. `aliases` maps normalized names to numeric IDs. Optional `product_id` restricts list operations to one product; omitting it allows any eligible catalog product. Start with one action.

```json
{"actions":["add"],"gateway_uid":1234,"port":8080,"source":"<64 hex>","key":"<48 hex>","list":2,"name":"Example","aliases":{},"product_id":8}
```

4. **New installation only:** create `/var/lib/fastpath-writer` owned by the writer, mode 0700. From the trusted checkout initialize a new ledger exactly once as that account:

```sh
cd /opt/fastpath
sudo -u fastpath-writer /usr/bin/python3 -IBS -c 'import sys; sys.path[:0]=["/opt/fastpath","/opt/fastpath/plugin/hermes-fastpath"]; from pathlib import Path; from mutation.gate import provision; provision(Path("/var/lib/fastpath-writer/ledger"))'
```

5. Install `fastpath-writer.socket` and `fastpath-writer@.service` under `/etc/systemd/system/`. Verify units, reload systemd, then `systemctl enable --now fastpath-writer.socket`. Do not start a template instance by hand. Keep optional units disabled unless needed. The service processes one connection and exits. Set the following plugin options, replacing `fixture` with the exact same paired sender and chat. If restricting `intents`, also allow each corresponding `grocy.<action>`. Restart the drained gateway. Confirm refusal for a different source and a disabled operation in a disposable setup.

```yaml
platforms: [gadget]
senders: [fixture]
chats: [fixture]
integrations: [clock, calculator, grocy]
languages: [de, en]
list_id: 2
writes: false
writer_actions: [add]
```

### Additional permissions, independently optional

- **Remove:** only for local SQLite in DELETE journal mode with the exact supported schema and no shopping-list custom fields. This is direct database access, not an API permission. Back up Grocy natively first. If unsupported, leave removal off. Only a separate non-root DB owner `grocy` may access `/var/lib/grocy/data/grocy.db`. Adjust the sandbox and fixed path together if necessary. Install `fastpath-remove.socket` and `fastpath-remove@.service` and enable the socket as above. Its root-only `removal` JSON credential in the same directory has `writer_uid` (numeric writer UID), `list`, `name`, `aliases` and the same optional `product_id`; **no key**. Only the writer group can connect; the helper verifies peer UID, re-resolves under a short SQLite write lock, checks the row fingerprint and performs a conditional delete. It cannot accept arbitrary SQL or paths. Add `remove` to both action lists only after verification.
- **Purchase/consume:** create another Grocy user with only the required `STOCK_PURCHASE` and/or `STOCK_CONSUME` permissions. Set `shopping_list_auto_add_below_min_stock_amount` to `0` for that identity and verify. Add a writer service drop-in with `[Service]` and `LoadCredential=inventory:/etc/fastpath-writer/inventory`. Its JSON fields are `key` (distinct API key), `uid` (Grocy user ID), `product`, `name`, `location`, `unit` (numeric IDs except key and exact product name). Use one simple, active, countable non-food product with unit `Pack` for purchase, consumption and stock, no expiry tracking, label printing, tare, children, opened entries or other locations. Purchase uses Grocy's `2999-12-31` sentinel. Check initial stock manually. Reload systemd and add only `purchase` and/or `consume` to both action lists. Identical verified deltas are suppressed for 90 seconds.

Install units and drop-ins as root, mode 0644. After changing unit files run `systemctl daemon-reload`. For example, the optional stock drop-in is `/etc/systemd/system/fastpath-writer@.service.d/inventory.conf`:

```ini
[Service]
LoadCredential=inventory:/etc/fastpath-writer/inventory
```

The `actions` array in `policy` and the plugin's `writer_actions` must both include each requested operation. The writer and removal helper do not create accounts, assign Grocy permissions, initialize the ledger or install each other.

## Stop and recovery

Stop socket activation first (`systemctl disable --now fastpath-writer.socket` and the optional removal socket). Drain running instances, remove gateway opt-ins, restart and verify reads. Stopping a socket does not cancel a dispatched change. Never blindly retry, undo, recreate a missing ledger or restore an older ledger over live state. Back up the entire ledger directory while stopped, alongside consistent Grocy backups and protected policy. Preserve the journal across upgrades. Test recovery on an isolated copy.

A durable reservation precedes handoff; `reserved` or `pending` blocks all subsequent operations, including fresh tokens. Verified and closed tokens cannot be reused. After uncertainty, keep writes stopped. Compare Grocy rows and transaction history with independent before-state evidence. Only if the outcome is established, have a trusted operator archive the stopped state and reconcile the exact outstanding token under an exclusive transaction (`verified` for a proven effect, `closed` for proven no effect). Preserve the token, verify integrity and any stock cooldown before restarting. If evidence is insufficient, keep the service off. No automatic repair. Treat the ledger and logs as private.

## Local diagnostics

From the trusted checkout on the writer host, with permission to read the journal:

```bash
set -o pipefail
journalctl --no-pager -o json --since '7 days ago' -u 'fastpath-writer@*.service' | python3 -IBS mutation/usage.py
```

Only known outcome totals are printed, never messages, IDs, timestamps or individual events. Nothing is uploaded or stored by the counter. This measures logged writer outcomes, not voice recognition, unique purchases or physical stock. Missing logs, interrupted workers and unrecognized events are not counted. Ignore the result if the pipeline fails. Zero logged uncertainty is not proof of a clean ledger.

## Tests

**Linux installation smoke test (disposable data only).** On Ubuntu 24.04 with systemd 255, Python 3.12 and Grocy 4.7.1 (PHP 8.5), the installed plugin was exercised by the Hermes v1.1.1 SDK TestHost as `hermes-gateway.service` MainPID, not by a live voice device. The real worker units, socket activation, peer checks, credentials, ledger, HTTP endpoint and database helper were used. To check a new deployment independently:

1. With the writer socket active but no plugin opt-in, send a synthetic add. Verify no increase in `systemctl show fastpath-writer.socket -p NAccepted` and no Grocy change. Confirm the gateway cannot read the credential files, database or ledger. An unrelated UID must be denied at the socket; a different process under the gateway UID must not be accepted as MainPID.
2. Enable add only. Add two packs of a known fixture, replay the same message ID, then ask again with a fresh ID. Expect one row of two, not three writes. Removal must still be refused. Enable the optional components and verify exact removal, purchase of two, consumption of one, and no new list row. Replay the original add after removal: it must stay blocked.
3. In a throwaway instance only, suppress the creation receipt after a committed add. Expect uncertainty, exactly one row and a pending journal entry. Restart the writer socket. Retrying the token and requesting a different operation with a fresh token must both be blocked. Verify the list, stock and journal independently before discarding the fixture.

`python -B -m pytest tests/test_writer.py` is offline. For real disposable integration on Windows x64, set `FASTPATH_LAB` to a trusted local folder containing Grocy 4.7.1 release ZIP (`grocy.zip`), PHP 8.5.14 NTS x64 (`php85.zip`) and SQLite 3.50.4 x64 DLL ZIP (`sqlite.zip`). Exact SHA-256 pins are in `lab.py`. With the tested Hermes SDK on `PYTHONPATH`, run `python -B -m pytest mutation`. The fixture launches a fresh loopback PHP process, uses synthetic credentials and deletes its temporary database. It substitutes the listener ownership check and SDK socket exchange; it does not certify your systemd sandbox, grants or production data.
