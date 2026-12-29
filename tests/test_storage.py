"""Private revision integrity, failure and trust boundaries; synthetic profiles only."""

import os
import shutil
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest
from fastpath.application import build
from fastpath.config import Settings
from fastpath.grammar import MAX_BYTES, parse_pack
from fastpath.recognition import Status, recognize
from fastpath.storage import State, Store, check_path, encode, load, read_local


def definition(text="pantry report", intent="grocy.list", key="home", lang="en"):
    return dict(
        schema=1,
        revision=1,
        id=key,
        language=lang,
        rules=[dict(id=f"{key}.first", intent=intent, sentence=text)],
    )


def select(store, state):
    store.save(state)
    return store.activate(state.token)


def test_select_disable_restore(tmp_path):
    store = Store(tmp_path)
    assert store.history() == ["defaults"] and not store.root.exists()
    state = store.draft()
    state.packs["home"] = definition("meridian check", "clock.time")
    state.disabled.add("en.time-now")
    first = select(store, state)
    router = build(Settings(), tmp_path)
    assert router.route("meridian check") and not router.route("what time is it")
    state = store.draft()
    state.off.update({"home", "de"})
    second = select(store, state)
    snap = load(tmp_path)
    for query in ("meridian check", "wie spät ist es", "what time is it"):
        assert recognize(query, snap).status == Status.BLOCKED
    assert router.route("meridian check")
    assert store.rollback() == first
    assert store.history() == ["defaults", first, second]
    assert store.get(second).off == {"home", "de"}
    assert not build(Settings(intents=("clock.date",)), tmp_path).route("meridian check")
    assert store.rollback("defaults") == "defaults"
    assert build(Settings(), tmp_path).route("what time is it")
    assert not build(Settings(), tmp_path).route("meridian check")


def test_stale_and_concurrent(tmp_path):
    store = Store(tmp_path)
    original = store.draft()
    a, b = store.draft(), store.draft()
    a.packs["home"] = definition()
    store.save(a)
    with pytest.raises(ValueError, match="stale"):
        store.save(b)
    with pytest.raises(ValueError, match="draft"):
        store.rollback()
    a.disabled.add("home.first")
    old = a.token
    store.save(a)
    with pytest.raises(ValueError, match="stale"):
        store.discard(old)
    with pytest.raises(ValueError, match="stale"):
        store.activate(old)

    def race(_):
        try:
            return Store(tmp_path).activate(a.token)
        except ValueError:
            return None

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(race, range(4)))
    assert sum(bool(x) for x in results) == 1
    assert store.active().base in results and len(store.history()) == 2
    store.rollback()
    with pytest.raises(ValueError, match="stale"):
        store.save(original)


def test_interruption_does_not_publish(tmp_path, monkeypatch):
    store = Store(tmp_path)
    a = store.draft()
    a.disabled.add("en.time-now")
    first = select(store, a)
    draft = store.draft()
    draft.disabled.clear()
    store.save(draft)
    point = store._point

    def interrupt(*args):
        point(*args)
        raise KeyboardInterrupt

    with monkeypatch.context() as m:
        m.setattr(store, "_point", interrupt)
        with pytest.raises(KeyboardInterrupt):
            store.activate(draft.token)
    assert store.history() == ["defaults", first] and store.active().base == first
    assert store.draft().token == draft.token
    assert not build(Settings(), tmp_path).route("what time is it")
    store.discard()
    with pytest.raises(ValueError):
        store.rollback("../bogus")
    assert store.active().base == first


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE pointer SET current='defaults'",
        "DELETE FROM pointer",
        "UPDATE pointer SET epoch=x'42'",
        "UPDATE revisions SET body=x'7B7D' WHERE id=(SELECT current FROM pointer)",
    ],
)
def test_corruption_requires_explicit_recovery(tmp_path, sql):
    store = Store(tmp_path)
    a = store.draft()
    a.disabled.add("en.time-now")
    first = select(store, a)
    second = select(store, store.draft())
    with closing(sqlite3.connect(store.root / "state.sqlite")) as db, db:
        db.execute(sql)
    with pytest.raises(ValueError):
        load(tmp_path)
    assert second in store.history()
    store.rollback(first)
    assert not build(Settings(), tmp_path).route("what time is it")


def test_isolation_and_no_missing_db_fallback(tmp_path):
    a, b = Store(tmp_path / "a"), Store(tmp_path / "b")
    state = a.draft()
    state.disabled.add("en.time-now")
    select(a, state)
    assert b.active().disabled == set()
    shutil.copytree(a.root, b.root)
    with pytest.raises(ValueError):
        b.active()
    (a.root / "state.sqlite").unlink()
    with pytest.raises((ValueError, OSError)):
        a.active()


def test_invalid_draft_and_revision_compatibility(tmp_path, monkeypatch):
    store = Store(tmp_path)
    state = store.draft()
    state.packs["home"] = dict(definition(), rules=[])
    store.save(state)
    with pytest.raises(ValueError):
        store.activate(state.token)
    state.packs["home"] = definition()
    store.save(state)
    from fastpath import grammar

    changed = tuple(b" " + raw for raw in grammar.builtin_bytes())
    monkeypatch.setattr(grammar, "builtin_bytes", lambda: changed)
    with pytest.raises(ValueError, match="resources changed"):
        store.activate(state.token)
    assert store.active().base == "defaults"
    with closing(sqlite3.connect(store.root / "state.sqlite")) as db, db:
        db.execute("UPDATE draft SET body=x'01'")
    with pytest.raises(ValueError, match="draft"):
        store.draft()
    assert store.active().base == "defaults"


@pytest.mark.parametrize(
    "name",
    [
        "../data",
        "sub/../../pack",
        "//network/share/pack",
        "file:stream",
        "CON.json",
        "prn",
        "lpt1",
        "folder./child",
        "https://invalid/path",
    ],
)
def test_local_path_only(name):
    with pytest.raises(ValueError):
        check_path(Path(name))


def test_bounded_import(tmp_path):
    path = tmp_path / "local.json"
    path.write_bytes(encode(definition()))
    assert parse_pack(read_local(path)) == definition()
    path.write_bytes(b" " * (MAX_BYTES + 1))
    with pytest.raises(ValueError):
        read_local(path)
    link = tmp_path / "alias"
    link.hardlink_to(path)
    with pytest.raises(ValueError, match="links"):
        check_path(link)


def test_linked_parents_rejected(tmp_path):
    link = tmp_path / "ref"
    try:
        link.symlink_to(tmp_path, target_is_directory=True)
    except OSError:
        if sys.platform != "win32":
            raise
        import _winapi

        _winapi.CreateJunction(str(tmp_path), str(link))
    with pytest.raises(ValueError):
        Store(link)
    with pytest.raises(ValueError):
        read_local(link / "data")


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX modes")
def test_private_modes(tmp_path):
    store = Store(tmp_path)
    store.save(store.draft())
    os.chmod(store.root, 0o750)  # noqa: S103 - simulate unsafe ACL in disposable profile
    with pytest.raises(ValueError):
        store.active()


@pytest.mark.parametrize(
    "text,intent",
    [
        ("what time is it", "grocy.list"),
        ("what {product}", "grocy.stock"),
        ("how much milk do we have", "clock.time"),
        ("um what time is it", "grocy.list"),
        ("calculate 2 plus 2", "grocy.list"),
        ("add milk to my shopping list", "clock.time"),
        ("please add {product} to my shopping list", "grocy.stock"),
        ("please {product}", "grocy.stock"),
        ("wie spät ist das", "grocy.list"),
    ],
)
def test_collision_even_if_masked(text, intent):
    with pytest.raises(ValueError):
        State(
            packs={"home": definition(text, intent, lang="de")},
            off={"home"},
            disabled={"en.time-now"},
        ).compile()


def test_dynamic_preflight():
    first = definition("probe {product}", "grocy.stock")
    second = definition("probe blue {product}", "grocy.stock", "other", "de")
    for packs in ({"home": first, "other": second}, {"other": second, "home": first}):
        with pytest.raises(ValueError, match="frame conflict"):
            State(packs=packs).compile()
    first["rules"] = [
        dict(id=f"home.r{i}", sentence=f"probe x{i} {{product}}", intent="grocy.stock")
        for i in range(129)
    ]
    with pytest.raises(ValueError, match="128"):
        State(packs={"home": first}).compile()


@pytest.mark.parametrize("key", ["sealed", "leading", "calculator", "de", "en", "../id", "a.b"])
def test_pack_spoofing(key):
    with pytest.raises(ValueError):
        State(packs={key: definition(key=key)}).compile()


@pytest.mark.parametrize(
    "extra",
    [
        {"license": "\x1b[31m"},
        {"author": "https://example.invalid"},
        {"author": 42},
        {"aliases": {"tea": 1}},
        {"writes": True},
    ],
)
def test_metadata(extra):
    with pytest.raises(ValueError):
        parse_pack(encode(dict(definition(), **extra)))


def test_sealed_across_activation(tmp_path):
    store = Store(tmp_path)
    state = store.draft()
    state.off.add("en")
    state.packs["home"] = definition("check pantry for {product}", "grocy.stock")
    select(store, state)
    journal = tmp_path / "writes.sqlite"
    journal.write_bytes(b"pending marker")
    for target in (None, "defaults"):
        if target:
            store.rollback(target)
        router = build(Settings(), tmp_path)
        assert (
            router.route("Please add tea to my shopping list") == "Read-only mode. No change made."
        )
        assert journal.read_bytes() == b"pending marker"


def test_typed_personal_math(tmp_path):
    state = State(packs={"home": definition("quick maths {expression}", "calculator.calculate")})
    select(Store(tmp_path), state)
    router = build(Settings(), tmp_path)
    assert router.route("quick maths two times five") == "The result is 10."
    for suffix in ("", "2", "one plus", "2**4", "two plus three plus four", "1.000 plus two"):
        assert not router.route("quick maths " + suffix)
    assert not build(Settings(intents=()), tmp_path).route("quick maths two times five")
