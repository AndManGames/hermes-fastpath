"""No provider client. SDK rehearsal is optional, as in test_sdk.py."""

from urllib.parse import urlsplit

import pytest

from benchmarks.d05.pilot import CAP, MODEL, RESERVATION, Pilot, Stop, read_tool, schemas
from benchmarks.d05.plan import schedule, seed
from tests.loopback import server


def fake(**options):
    assert options == dict(
        model=MODEL, max_completion_tokens=256, reasoning={"effort": "minimal"}, stream=False
    )
    return {"usage": {"prompt_tokens": 3000, "completion_tokens": 20}}


def test_maximum_schedule_and_no_main():
    now = [0]
    pilot = Pilot(lambda: now[0])
    for row in schedule("pilot"):
        usage = pilot.turn(row, lambda send: (send(8192, fake), send(8192, fake)))
        assert usage == dict(main_calls=2, input_tokens=6000, output_tokens=40, cached_tokens=None)
        now[0] += 30
    assert pilot.reserved == 24 * RESERVATION == 61440 < CAP
    with pytest.raises(Stop):
        pilot.turn(next(schedule("main")), lambda send: send(1, fake))


@pytest.mark.parametrize("bound", [None, -1, 8193, True])
def test_refuse_before_dispatch(bound):
    pilot = Pilot()
    with pytest.raises(Stop):
        pilot.turn(next(schedule("pilot")), lambda send: send(bound, fake))
    assert pilot.stopped and not pilot.starts


def test_failed_usage_is_not_free():
    pilot = Pilot()
    with pytest.raises(KeyError):
        pilot.turn(next(schedule("pilot")), lambda send: send(4000, lambda **kw: {}))
    assert pilot.stopped and pilot.reserved == RESERVATION


def test_stop_on_third_call_or_fast_start():
    pilot = Pilot()
    with pytest.raises(Stop):
        pilot.turn(next(schedule("pilot")), lambda send: [send(4096, fake) for _ in range(3)])
    assert len(pilot.starts) == 2
    pilot = Pilot(lambda: 0)
    plan = schedule("pilot")
    pilot.turn(next(plan), lambda send: None)
    with pytest.raises(Stop):
        pilot.turn(next(plan), lambda send: None)


def test_deadline_and_rolling_window():
    now = [0]
    pilot = Pilot(lambda: now[0])
    plan = schedule("pilot")

    def late(send):
        now[0] = 59
        send(4000, fake)
        send(4000, fake)

    pilot.turn(next(plan), late)
    pilot.turn(next(plan), lambda send: (send(4000, fake), send(4000, fake)))
    now[0] += 30
    with pytest.raises(Stop):
        pilot.turn(next(plan), lambda send: send(4000, fake))
    assert len(pilot.starts) == 4
    pilot = Pilot(lambda: now[0])
    with pytest.raises(Stop):
        pilot.turn(next(schedule("pilot")), lambda send: now.__setitem__(0, 149))


def test_tools():
    assert len(schemas()) == 3
    with server() as (base, api):
        seed(api)
        port = urlsplit(base).port
        assert read_tool(port, "utc_now", {}).endswith("+00:00")
        assert read_tool(port, "shopping_list", {}) == [dict(product="Tea", amount=1, unit="box")]
        assert read_tool(port, "product_stock", {"name": "tea"}) == dict(
            product="Tea", amount=3, unit="box"
        )
        with pytest.raises(ValueError):
            read_tool(port, "product_stock", {"name": "milk"})
        with pytest.raises(ValueError):
            read_tool(port, "write", {})


def test_pilot_sdk_rehearsal(tmp_path):
    pytest.importorskip("hermes_sdk")
    from tests.test_sdk import fire, host

    now = [0]
    pilot = Pilot(lambda: now[0])
    with server() as (base, api):
        seed(api)
        secrets = {"GROCY_URL": base, "GROCY_API_KEY": "fixture"}
        for i, row in enumerate(schedule("pilot")):

            def handle(send, row=row, i=i):
                if row["arm"] == "A":
                    with host(
                        {"timezone": "UTC", "list_id": 2},
                        secrets=secrets,
                        data_dir=tmp_path / str(i),
                    ) as h:
                        (result,) = fire(h, row["text"])
                    if row["family"] != "control":
                        assert result["action"] == "block" and result["message"]
                        return
                    assert result is None
                send(4096, fake)
                tool = {
                    "time": "utc_now",
                    "date": "utc_now",
                    "list": "shopping_list",
                    "stock": "product_stock",
                }.get(row["family"])
                if tool:
                    read_tool(
                        urlsplit(base).port,
                        tool,
                        {"name": "Tea"} if tool == "product_stock" else {},
                    )
                    send(4096, fake)

            pilot.turn(row, handle)
            now[0] += 30
    assert len(pilot.starts) == 11
