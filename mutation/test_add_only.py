import secrets
import time
from contextlib import closing

import pytest

from mutation.add_only import counted, execute
from mutation.gate import LINES, ledger, provision
from mutation.test_real import ADD, catalog  # noqa: F401


@pytest.fixture
def household(catalog, tmp_path):  # noqa: F811
    api, policy, *_ = catalog
    for line in api.request("GET", LINES):
        api.request("DELETE", f"{LINES}/{line['id']}")
    cfg = dict(source="device", list=policy.list_id, name=policy.list_name, aliases={})
    directory = tmp_path / "ledger"
    provision(directory)
    with api.as_role("add"):

        def run(command=ADD, **changes):
            request = dict(
                source="device",
                list=policy.list_id,
                token=secrets.token_hex(32),
                command=command,
                expires=time.monotonic() + 10,
            )
            return execute(api, directory, cfg, request | changes)

        yield api, cfg, directory, run


def test_verified_replay_and_new_product(household):
    api, cfg, directory, run = household
    token = secrets.token_hex(32)
    assert run(token=token) == "verified"
    assert run(token=token) == "blocked"
    assert run() == "present"
    assert run(ADD.replace("Testreis", "Reiskorn")) == "verified"
    assert len(api.request("GET", LINES)) == 2
    with closing(ledger(directory)) as db:
        assert db.execute("select count(*) from attempts where status='verified'").fetchone() == (
            2,
        )


@pytest.mark.parametrize(
    "bad",
    [
        "zwei Packungen Testreis",
        "eine Packung Tee",
        "eine Packung Testmehl",
        "eine Packung Unbekannt",
        "eine Flasche Testreis",
        "nicht eine Packung Testreis",
    ],
)
def test_denied(household, bad):
    api, cfg, _, run = household
    assert run(ADD.replace("eine Packung Testreis", bad)) == "refused"
    assert run(source="other") == "refused"
    assert run(expires=0) == "refused"
    assert run(list=9999) == "refused"
    cfg["product_id"] = 9999
    assert run() == "refused"
    assert not api.request("GET", LINES)


@pytest.mark.parametrize("count,unit", [(2, "packungen"), (4, "packs"), (10, "liter")])
def test_bound_count_roundtrip(count, unit):
    from fastpath.writer import canonical_command

    for action, phrase in [
        ("add", f"setz {count} {unit} testreis auf meine einkaufsliste"),
        ("remove", f"entferne {count} {unit} testreis von der einkaufsliste"),
    ]:
        cmd = counted(canonical_command(phrase))
        assert (cmd.action, cmd.quantity, cmd.unit) == (action, count, unit)


@pytest.mark.parametrize(
    "bad",
    [
        "0 packungen",
        "1 packungen",
        "11 packungen",
        "02 packungen",
        "2 packung",
        "2.5 liter",
        "2 bis 3 liter",
        "-2 liter",
        "ein paar packungen",
    ],
)
def test_unclear_count_rejected_by_broker(household, bad):
    api, _, _, run = household
    assert run(f"setze {bad} testreis auf die einkaufsliste") == "refused"
    assert not api.request("GET", LINES)


def test_loss_after_commit(household, monkeypatch):
    api, _, _, run = household
    original = api.request

    def lose(method, path, body=None):
        result = original(method, path, body)
        if method == "POST":
            raise TimeoutError
        return result

    monkeypatch.setattr(api, "request", lose)
    assert run() == "uncertain"
    assert run() == "blocked"
    assert len(api.request("GET", LINES)) == 1
