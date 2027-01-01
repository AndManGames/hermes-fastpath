import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import pytest

from mutation.add_only import execute
from mutation.gate import LINES
from mutation.remove_one import conditional_remove
from mutation.test_add_only import household  # noqa: F401
from mutation.test_real import REMOVE, catalog  # noqa: F401


@pytest.fixture
def removal(household):  # noqa: F811
    api, cfg, ledger, add = household
    path = Path(api.process.args[-1]).parent / "app/data/grocy.db"
    assert path.is_file() and add() == "verified"

    def apply(text, expected, expires):
        return conditional_remove(path, cfg, text, expected, expires)

    def run(operation=apply, token=None, text=REMOVE):
        req = dict(
            source="device",
            list=cfg["list"],
            token=token or secrets.token_hex(32),
            command=text,
            expires=time.monotonic() + 10,
        )
        return execute(api, ledger, cfg, req, remove=operation)

    return api, path, apply, run, add


def test_exact_removal_and_no_replay_after_readdition(removal):
    api, _, _, run, add = removal
    token = secrets.token_hex(32)
    assert run(None) == "refused"
    assert run(token=token) == "removed"
    assert not api.request("GET", LINES)
    assert run() == "absent"
    assert add() == "verified"
    assert run(token=token) == "blocked"
    assert len(api.request("GET", LINES)) == 1


@pytest.mark.parametrize(
    "edit",
    [
        "amount=2",
        "note='keep'",
        "done=1",
        # The Grocy AFTER UPDATE trigger replaces NULL with the purchase unit.
        "qu_id=(SELECT id FROM quantity_units WHERE name='Carton')",
        "shopping_list_id=1",
        "row_created_timestamp='changed'",
    ],
)
def test_competing_change_kept(removal, edit):
    api, path, apply, run, _ = removal

    def race(*args):
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("UPDATE shopping_list SET " + edit)  # noqa: S608 - fixed synthetic cases
        return apply(*args)

    assert run(race) == "refused"
    assert len(api.request("GET", LINES)) == 1


def test_ambiguous_request_or_rows_do_not_delete(removal):
    api, _, _, run, _ = removal
    for wrong in ("zwei Packungen Testreis", "eine Packung Testreis und Tee", "eine Packung Tee"):
        assert run(text=REMOVE.replace("eine Packung Testreis", wrong)) == "refused"
    (row,) = api.request("GET", LINES)
    api.request(
        "POST",
        LINES,
        {k: row[k] for k in ("shopping_list_id", "product_id", "qu_id", "amount", "done")},
    )
    assert run() == "refused"
    assert len(api.request("GET", LINES)) == 2


def test_disconnect_after_delete_rolls_back(removal, household):  # noqa: F811
    api, path, _, run, _ = removal
    _, cfg, _, _ = household
    states = iter([True, False])

    def disconnect(*args):
        return conditional_remove(path, cfg, *args, connected=lambda: next(states))

    assert run(disconnect) == "refused"
    assert len(api.request("GET", LINES)) == 1


def test_extra_trigger_refuses_before_mutation(removal):
    api, path, _, run, _ = removal
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TRIGGER test_other BEFORE DELETE ON shopping_list BEGIN SELECT 1; END")
        try:
            assert run() == "refused"
            assert len(api.request("GET", LINES)) == 1
        finally:
            db.execute("DROP TRIGGER test_other")


def test_lost_reply_fences_add_and_remove(removal):
    api, _, apply, run, add = removal

    def lose(*args):
        assert apply(*args) == "committed"
        raise TimeoutError

    assert run(lose) == "uncertain"
    assert not api.request("GET", LINES)
    assert run() == "blocked" and add() == "blocked"
