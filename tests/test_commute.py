from datetime import datetime

import requests

from src import commute, notify
from tests.helpers import FakeResponse

CONFIG = {
    "depart_time": "08:00",
    "destinations": [{"name": "神谷町", "goal": "00001"}, {"name": "大森", "goal": "00002"}],
}


def room(danchi_id="30_512_0", place="千葉県浦安市明海4-2", **kw):
    return {"key": f"{danchi_id}:1", "danchi_id": danchi_id, "danchi_name": "望海の街", "place": place, **kw}


def navitime(*moves):
    return FakeResponse({"items": [{"summary": {"move": {"time": t, "transit_count": c}}} for t, c in moves]})


class GetSession:
    """GET の宛先ごとに返すレスポンスを決めておけるセッション。"""

    def __init__(self, gsi=None, routes=None):
        self.gsi = gsi or FakeResponse([{"geometry": {"coordinates": [139.91, 35.64]}}])
        self.routes = routes or {}
        self.calls = []

    def get(self, url, params=None, headers=None, timeout=None):
        if url == commute.GSI_URL:
            self.calls.append(("gsi", params["q"]))
            return self.gsi
        self.calls.append(("route", params["start"], params["goal"]))
        assert headers["x-rapidapi-key"] == "KEY"
        item = self.routes[params["goal"]]
        if isinstance(item, Exception):
            raise item
        return item


def make(session, **kw):
    return commute.Commuter(
        CONFIG, api_key="KEY", session=session, sleep=lambda _: None, now=datetime(2026, 12, 4, 10, 0), **kw
    )


def test_clean_place():
    assert commute.clean_place("浦安市明海4-2望海の街") == "浦安市明海4-2"
    assert commute.clean_place("墨田区立花1-26ほか") == "墨田区立花1-26"
    assert commute.clean_place("江東区大島４丁目１") == "江東区大島4丁目1"
    assert commute.clean_place(None) is None


def test_next_weekday_morning_skips_weekend():
    friday = datetime(2026, 12, 4, 10, 0, tzinfo=commute.JST)
    assert commute.next_weekday_morning("08:00", friday) == "2026-12-07T08:00:00"
    monday = datetime(2026, 12, 7, 10, 0, tzinfo=commute.JST)
    assert commute.next_weekday_morning("07:30", monday) == "2026-12-08T07:30:00"


def test_annotates_fastest_route_and_caches_position_only():
    session = GetSession(routes={"00001": navitime((45, 2), (38, 1)), "00002": navitime((50, 0))})
    c = make(session)
    original = [room(), room()]
    out = c.annotate(original)
    assert out[0]["commute"] == [
        {"name": "神谷町", "minutes": 38, "transfers": 1},
        {"name": "大森", "minutes": 50, "transfers": 0},
    ]
    assert "commute" not in original[0]  # 元の部屋（state に入る）は変えない
    # 同じ団地は1回だけ調べる
    assert [x[0] for x in session.calls] == ["gsi", "route", "route"]
    assert c.geocode_cache == {"30_512_0": {"place": "千葉県浦安市明海4-2", "lat": 35.64, "lon": 139.91}}


def test_uses_cached_position():
    session = GetSession(routes={"00001": navitime((38, 1)), "00002": navitime((50, 0))})
    cache = {"30_512_0": {"place": "千葉県浦安市明海4-2", "lat": 1.0, "lon": 2.0}}
    make(session, geocode_cache=cache).annotate([room()])
    assert session.calls[0] == ("route", "1.0,2.0", "00001")


def test_no_api_key_does_nothing():
    session = GetSession()
    c = commute.Commuter(CONFIG, api_key=None, session=session)
    rooms = [room()]
    assert c.annotate(rooms) is rooms
    assert session.calls == []


def test_route_failure_is_not_fatal():
    session = GetSession(routes={"00001": FakeResponse("", status=429), "00002": navitime((50, 0))})
    [r] = make(session).annotate([room()])
    assert r["commute"][0] == {"name": "神谷町", "minutes": None, "transfers": None}
    assert r["commute"][1]["minutes"] == 50


def test_geocode_failure_skips_room():
    session = GetSession(gsi=FakeResponse([]))
    [r] = make(session).annotate([room()])
    assert "commute" not in r


def test_network_error_is_not_fatal():
    session = GetSession(routes={"00001": requests.ConnectionError("x"), "00002": requests.ConnectionError("x")})
    [r] = make(session).annotate([room()])
    assert notify._fmt_commute(r["commute"]) is None


def test_limits_danchi_per_run():
    session = GetSession(routes={"00001": navitime((38, 1)), "00002": navitime((50, 0))})
    c = commute.Commuter({**CONFIG, "max_danchi_per_run": 1}, api_key="KEY", session=session, sleep=lambda _: None)
    out = c.annotate([room("30_512_0"), room("30_513_0")])
    assert "commute" in out[0] and "commute" not in out[1]


def test_format_line():
    line = notify._fmt_commute(
        [{"name": "神谷町", "minutes": 38, "transfers": 1}, {"name": "大森", "minutes": 50, "transfers": 0}]
    )
    assert line == "🕘 神谷町まで 約38分（乗換1回） ／ 大森まで 約50分（乗換なし）"
