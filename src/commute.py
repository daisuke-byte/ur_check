"""団地から指定した駅（神谷町・大森など）までの所要時間と乗換回数を調べる。

- 団地の位置: 団地の住所を国土地理院の住所検索で緯度経度にする（結果は state に保存して使い回す）
- 経路: NAVITIME Route(totalnavi) API（RapidAPI 経由）。利用規約で経路の結果の保存が禁じられているため、
  通知を送るときに毎回調べ、state には保存しない
"""

from __future__ import annotations

import re
import sys
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Callable

import requests

GSI_URL = "https://msearch.gsi.go.jp/address-search/AddressSearch"
NAVITIME_HOST = "navitime-route-totalnavi.p.rapidapi.com"
NAVITIME_URL = f"https://{NAVITIME_HOST}/route_transit"
JST = timezone(timedelta(hours=9))

# 都道府県コード → 都道府県名（UR の住所には都道府県が付いていないため）
PREFECTURES = {"11": "埼玉県", "12": "千葉県", "13": "東京都", "14": "神奈川県"}


class CommuteError(Exception):
    pass


def clean_place(place: str | None) -> str | None:
    """'浦安市明海4-2望海の街' → '浦安市明海4-2'、'墨田区立花1-26ほか' → '墨田区立花1-26'"""
    if not place:
        return None
    text = unicodedata.normalize("NFKC", place).strip()
    m = re.match(r"^\D*?\d+(?:(?:[-－‐]|丁目)\d+)*(?:丁目)?", text)
    return m.group(0) if m else text


def next_weekday_morning(depart: str, now: datetime | None = None) -> str:
    """次の平日の depart（'08:00'）を NAVITIME の start_time 形式で返す。"""
    now = (now or datetime.now(JST)).astimezone(JST)
    hour, minute = (int(x) for x in depart.split(":"))
    day = now + timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day.strftime(f"%Y-%m-%dT{hour:02d}:{minute:02d}:00")


def geocode(session: requests.Session, address: str, *, timeout: float = 20) -> tuple[float, float]:
    """住所 → (緯度, 経度)。国土地理院の住所検索を使う。"""
    try:
        resp = session.get(GSI_URL, params={"q": address}, timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
        lon, lat = data[0]["geometry"]["coordinates"]
        return float(lat), float(lon)
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as e:
        raise CommuteError(f"住所 {address!r} の位置が取得できませんでした: {e}")


def route(
    session: requests.Session,
    api_key: str,
    *,
    start: str,
    goal: str,
    start_time: str,
    timeout: float = 20,
) -> dict:
    """start（'緯度,経度'）から goal（駅のノードID か '緯度,経度'）までの最短の経路を返す。

    返り値: {"minutes": 所要時間（分）, "transfers": 乗換回数}
    """
    try:
        resp = session.get(
            NAVITIME_URL,
            params={"start": start, "goal": goal, "start_time": start_time, "order": "time", "limit": 3},
            headers={"x-rapidapi-key": api_key, "x-rapidapi-host": NAVITIME_HOST},
            timeout=timeout,
        )
        resp.raise_for_status()
        items = resp.json()["items"]
        moves = [it["summary"]["move"] for it in items]
        best = min(moves, key=lambda m: int(m["time"]))
        return {"minutes": int(best["time"]), "transfers": int(best.get("transit_count") or 0)}
    except requests.HTTPError as e:
        raise CommuteError(f"経路検索に失敗しました: HTTP {e.response.status_code if e.response is not None else '?'}")
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as e:
        raise CommuteError(f"経路検索に失敗しました: {e}")


class Commuter:
    """通知する部屋に「〇〇駅まで △分（乗換□回）」を付ける。"""

    def __init__(
        self,
        config: dict,
        *,
        api_key: str | None,
        geocode_cache: dict | None = None,
        session: requests.Session | None = None,
        sleep: Callable[[float], None] = time.sleep,
        now: datetime | None = None,
    ):
        self.destinations = list(config.get("destinations") or [])
        self.depart_time = str(config.get("depart_time") or "08:00")
        self.max_danchi = int(config.get("max_danchi_per_run") or 20)
        self.interval = float(config.get("interval_seconds") or 1.0)
        self.api_key = api_key
        self.geocode_cache: dict = dict(geocode_cache or {})
        self.session = session or requests.Session()
        self.sleep = sleep
        self.now = now
        self._routes: dict[str, list[dict]] = {}  # この実行の中だけで使い回す（保存はしない）
        self._first = True

    @property
    def enabled(self) -> bool:
        return bool(self.api_key and self.destinations)

    def _pause(self) -> None:
        if not self._first:
            self.sleep(self.interval)
        self._first = False

    def _position(self, room: dict) -> str | None:
        danchi_id = room["danchi_id"]
        place = room.get("place")
        cached = self.geocode_cache.get(danchi_id)
        if cached and cached.get("place") == place:
            return f"{cached['lat']},{cached['lon']}"
        if not place:
            return None
        self._pause()
        lat, lon = geocode(self.session, place)
        self.geocode_cache[danchi_id] = {"place": place, "lat": lat, "lon": lon}
        return f"{lat},{lon}"

    def _lookup(self, room: dict) -> list[dict]:
        start = self._position(room)
        if start is None:
            raise CommuteError("団地の住所がわかりません")
        start_time = next_weekday_morning(self.depart_time, self.now)
        results = []
        for dest in self.destinations:
            self._pause()
            try:
                r = route(self.session, self.api_key, start=start, goal=str(dest["goal"]), start_time=start_time)
                results.append({"name": dest["name"], **r})
            except CommuteError as e:
                print(f"[warn] {room['danchi_name']} → {dest['name']}: {e}", file=sys.stderr)
                results.append({"name": dest["name"], "minutes": None, "transfers": None})
        return results

    def annotate(self, rooms: list[dict]) -> list[dict]:
        """rooms のコピーに "commute" を付けて返す（元の部屋データは変えない）。"""
        if not self.enabled:
            return rooms
        out = []
        for room in rooms:
            danchi_id = room["danchi_id"]
            if danchi_id not in self._routes and len(self._routes) < self.max_danchi:
                try:
                    self._routes[danchi_id] = self._lookup(room)
                except CommuteError as e:
                    print(f"[warn] {room['danchi_name']}: {e}", file=sys.stderr)
                    self._routes[danchi_id] = []
            commute = self._routes.get(danchi_id)
            out.append({**room, "commute": commute} if commute else room)
        return out
