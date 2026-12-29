import logging

import pytest
from fastpath.application import build
from fastpath.config import Settings
from fastpath.core import Request
from fastpath.transport import HTTP

from tests.loopback import server


def test_real_http_local_only(tmp_path, caplog):
    with server() as (base, api), caplog.at_level(logging.INFO):
        settings = Settings.parse({"list_id": 2, "senders": ["device"], "metrics": True})
        api.entries.append(dict(id=9, product_id=8, shopping_list_id=2, done=0, amount=1))
        router = build(settings, tmp_path, base, "fixture")
        assert router.route("Add tea to my shopping list.", Request("one")).startswith("Read-only")
        assert (
            router.route("Was ist auf meiner Einkaufsliste?")
            == "Auf deiner Einkaufsliste: 1 box “Tea”."
        )
        assert router.route("Remove tea from my shopping list.", Request("two")).startswith(
            "Read-only"
        )
        assert len(api.entries) == 1
        assert "fixture" not in caplog.text and "Tea" not in caplog.text
        assert "http_ms=" in caplog.text and "format_ms=" in caplog.text
        assert sorted(api.calls) == [
            ("GET", "/api/objects/" + p)
            for p in ("products", "quantity_units", "shopping_list", "shopping_lists")
        ]


@pytest.mark.parametrize(
    "status,body",
    [(302, b""), (401, b""), (500, b"private"), (200, b"junk"), (200, b'[{"id":1,"id":2}]')],
)
def test_no_redirect_follow_or_retry(tmp_path, status, body):
    with server() as (base, api):
        api.failure = (status, body)
        assert (
            build(Settings(list_id=2), tmp_path, base, "fixture").route("Read my shopping list.")
            is None
        )
        # Either peer can fail first and abort its sibling. No redirects, retries or second wave.
        assert 1 <= len(api.calls) <= 2 and len(set(api.calls)) == len(api.calls)
        assert set(api.calls) <= {
            ("GET", "/api/objects/shopping_lists"),
            ("GET", "/api/objects/shopping_list"),
        }


@pytest.mark.parametrize(
    "base",
    [
        "file:///x",
        "https://user:pass@example.com",
        "http://example.com?q=x",
        "http://a\\b",
        "https://example.com#fragment",
        "http://x\ny",
    ],
)
def test_url_validation(base):
    with pytest.raises(ValueError):
        HTTP(base, "key", 1, False, bool)


def test_slow_trickle_releases_capacity(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from time import monotonic, sleep

    with server() as (base, api):
        api.failure = (200, b" " * 1000)
        api.trickle = True
        router = build(Settings(list_id=2, timeout=0.1), tmp_path, base, "fixture")
        with ThreadPoolExecutor(4) as pool:
            assert list(pool.map(router.route, ["Read my shopping list."] * 4)) == [None] * 4
        api.trickle = False
        api.failure = None
        end = monotonic() + 1
        while monotonic() < end:
            if router.route("Read my shopping list.") == "Your shopping list is empty.":
                return
            sleep(0.01)
        pytest.fail("worker capacity did not recover")


def test_bad_credentials():
    for key in ("", "key\nInjected: yes"):
        with pytest.raises(ValueError):
            HTTP("https://grocy.example.org", key, 1, False, bool)
