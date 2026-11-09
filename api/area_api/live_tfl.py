"""Live TfL Journey Planner check for a short list (round 3; CLOSE_KNIT_LIVE_TFL, default off: FLAGS.md).

Stage 1 is our own: every area's modelled or estimated minutes (commute.commute_fact). Stage 2 asks TfL's Journey
Planner (`/Journey/JourneyResults`) about the few areas a person reads: from the area's public point (its LSOA's point
on surface) to the station hub the place snaps to, leaving at 08:30 on the next Tuesday to Thursday at least two days
ahead. The walk on from the hub to the place stays our own leg, so the pin never leaves us. A measured answer is
`quality: measured`; a timeout, a 429 or 5xx, a malformed reply or a spent token keeps the stage-1 fact with
FALLBACK_CAVEAT.

Budget: PARALLEL calls at once, CALL_TIMEOUT_S each and STAGE_TIMEOUT_S for the stage; a token bucket every worker
shares (ratelimit.SharedBuckets) and a 7-day answer cache, in one SQLite file (CLOSE_KNIT_LIVE_CACHE). app_key is sent
only when CLOSE_KNIT_TFL_APP_KEY is set. Stdlib urllib only. TfL open data terms (DATA-LICENCES.md row 60).
"""
from __future__ import annotations

import contextlib
import contextvars
import datetime
import json
import logging
import os
import sqlite3
import tempfile
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, wait
from typing import Any, Callable, Iterator, Mapping
from urllib.parse import urlencode

from . import feature_flags, ratelimit

logger = logging.getLogger(__name__)

API_URL = "https://api.tfl.gov.uk/Journey/JourneyResults/{origin}/to/{destination}"
PLANNER_URL = "https://tfl.gov.uk/plan-a-journey/results"
DEPART = "0830"
PARALLEL = 8
CALL_TIMEOUT_S = 3.0  # TfL answers in about 1 s or stalls past 15, and a second try often answers at once
STAGE_TIMEOUT_S = 12.0  # find_areas measures its whole list (up to three candidates per row) before it answers
KEYLESS_PER_MINUTE = 20  # conservative for anonymous use
KEYED_PER_MINUTE = 300  # TfL allows 500 a minute with a free key
CACHE_TTL_S = 7 * 86400
SWEEP_EVERY = 200  # every this many stored answers, older ones are deleted
FALLBACK_CAVEAT = "TfL check unavailable; minutes are modelled"
# TfL's transport data terms ask for both statements with the Information (DATA-LICENCES.md, TfL Journey Planner row).
OS_GEOMNI = ("Contains OS data © Crown copyright and database rights 2016 and Geomni UK Map data © and database "
             "rights [2019]")
SOURCE = "TfL Journey Planner (Powered by TfL Open Data). " + OS_GEOMNI

Point = tuple[float, float]  # (latitude, longitude)


# True inside offline(): the start-up warm-up runs find_areas on the model's minutes, asking TfL nothing.
_offline: contextvars.ContextVar[bool] = contextvars.ContextVar("close_knit_live_tfl_offline", default=False)


def enabled() -> bool:
    """CLOSE_KNIT_LIVE_TFL is on and this call is not offline()."""
    return feature_flags.live_tfl() and not offline_now()


def offline_now() -> bool:
    return _offline.get()


@contextlib.contextmanager
def offline() -> Iterator[None]:
    """No TfL request inside this block (this thread or task only): stage 1's facts stand."""
    token = _offline.set(True)
    try:
        yield
    finally:
        _offline.reset(token)


def journey_date(today: datetime.date | None = None) -> datetime.date:
    """The next Tuesday, Wednesday or Thursday at least two days after `today`: an ordinary weekday morning."""
    day = (today or datetime.date.today()) + datetime.timedelta(days=2)
    while day.isoweekday() not in (2, 3, 4):
        day += datetime.timedelta(days=1)
    return day


def _point(point: Point) -> str:
    return f"{point[0]:.5f},{point[1]:.5f}"


def _when(day: datetime.date) -> dict[str, str]:
    return {"date": day.strftime("%Y%m%d"), "time": DEPART, "timeIs": "Departing", "journeyPreference": "leasttime"}


def request_url(origin: Point, destination: Point, day: datetime.date, app_key: str | None = None) -> str:
    """The JourneyResults request: two coordinates and the time, nothing else (plus app_key when one is set)."""
    query = {**_when(day), **({"app_key": app_key} if app_key else {})}
    return API_URL.format(origin=_point(origin), destination=_point(destination)) + "?" + urlencode(query)


# A walk or ride's check asks TfL for that mode (its own ids); transit and car ask for the default public transport.
VERIFY_MODES = {"walk": "walking", "cycle": "cycle"}


def verify_url(origin: Point, destination: Point, day: datetime.date, mode: str = "transit",
               depart: str = DEPART) -> str:
    """The keyless JourneyResults JSON for the same points and time (request_url without app_key): a page an
    assistant's fetch tool can read, where the planner (plan_url) needs JavaScript (round 4 3a). A walk or ride adds
    TfL's mode, so the check is the same kind of trip. Formatted by hand: place_rows builds one per area (England:
    ~33,000) and urlencode is the slow part."""
    tfl_mode = VERIFY_MODES.get(mode)
    return (API_URL.format(origin=f"{origin[0]:.5f},{origin[1]:.5f}",
                           destination=f"{destination[0]:.5f},{destination[1]:.5f}")
            + f"?date={day:%Y%m%d}&time={depart}&timeIs=Departing&journeyPreference=leasttime"
            + (f"&mode={tfl_mode}" if tfl_mode else ""))


def plan_url(origin: Point, destination: Point, day: datetime.date, depart: str = DEPART) -> str:
    """TfL's plan-a-journey page for the same points and time, for a person to check the minutes (formatted by hand,
    as verify_url)."""
    return (f"{PLANNER_URL}?InputFrom={origin[0]:.5f}%2C{origin[1]:.5f}&InputTo={destination[0]:.5f}%2C"
            f"{destination[1]:.5f}&Date={day:%Y%m%d}&Time={depart}&TimeIs=Departing&JourneyPreference=leasttime")


def cache_key(area_id: str, hub_id: str, day: datetime.date) -> str:
    year, week, _ = day.isocalendar()
    return f"{area_id}|{hub_id}|wkday-0830|{year}-W{week:02d}"


def parse(payload: Any) -> dict | None:
    """The quickest journey of a JourneyResults reply: minutes, legs, lines, modes and changes; None when the reply
    is not an itinerary (a disambiguation, an error body, a journey without its minutes)."""
    try:
        journeys = [journey for journey in payload["journeys"]
                    if isinstance(journey.get("duration"), (int, float)) and journey.get("legs")]
        if not journeys:
            return None
        best = min(journeys, key=lambda journey: journey["duration"])
        legs, modes = [], []
        for leg in best["legs"]:
            mode, minutes = leg["mode"]["id"], leg["duration"]
            if not isinstance(minutes, (int, float)):
                return None
            modes.append(mode)
            entry = {"mode": "walk" if mode == "walking" else mode, "minutes": minutes}
            line = next((option["name"] for option in leg.get("routeOptions") or () if option.get("name")), None)
            if line and mode != "walking":
                entry["line"] = line
            for key, point in (("from", "departurePoint"), ("to", "arrivalPoint")):
                name = (leg.get(point) or {}).get("commonName")
                if name:
                    entry[key] = name
            legs.append(entry)
    except (KeyError, TypeError, AttributeError):
        return None
    rides = [leg for leg in legs if leg["mode"] != "walk"]
    return {"minutes": best["duration"], "legs": legs, "modes": list(dict.fromkeys(modes)),
            "lines": list(dict.fromkeys(leg["line"] for leg in rides if "line" in leg)),
            "changes": max(0, len(rides) - 1)}


def _fetch(url: str, timeout: float) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "close-knit-live-tfl", "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - a fixed https TfL URL
        if response.status != 200:
            raise ValueError(f"status {response.status}")
        return response.read()


def _ask_once(fetch: Callable[[str, float], bytes], url: str, label: str) -> tuple[dict | None, bool]:
    """One call: (the parsed journey or None, whether another try may answer). Logged, never raised: the check must
    not break the answer."""
    try:
        journey = parse(json.loads(fetch(url, CALL_TIMEOUT_S)))
    except urllib.error.HTTPError as error:
        logger.info("live-tfl code=http-%s pair=%s", error.code, label)
        return None, error.code >= 500
    except (TimeoutError, urllib.error.URLError) as error:
        logger.info("live-tfl code=%s pair=%s", type(error).__name__, label)
        return None, True
    except Exception as error:  # noqa: BLE001 - garbage falls back, and asking again would bring the same
        logger.info("live-tfl code=%s pair=%s", type(error).__name__, label)
        return None, False
    if journey is None:
        logger.info("live-tfl code=malformed pair=%s", label)
    return journey, False


def _ask(fetch: Callable[[str, float], bytes], url: str, label: str) -> dict | None:
    """The journey, asked once more if TfL stalled or was busy. The second try takes no token: KEYED_PER_MINUTE
    leaves TfL's 500 a minute room for it, and the stage's deadline still bounds the wait."""
    journey, again = _ask_once(fetch, url, label)
    return _ask_once(fetch, url, label)[0] if again else journey


class _Store:
    """The answer cache and the shared token bucket, in one SQLite file every worker opens."""

    def __init__(self, path: str) -> None:
        self.buckets = ratelimit.SharedBuckets(path)
        self.path = path
        self._db: sqlite3.Connection | None = None
        self._puts = 0

    def _connection(self) -> sqlite3.Connection:
        if self._db is None:
            self._db = sqlite3.connect(self.path, timeout=1.0, isolation_level=None)
            self._db.execute("CREATE TABLE IF NOT EXISTS journey (key TEXT PRIMARY KEY, stored REAL NOT NULL, "
                             "journey TEXT NOT NULL) WITHOUT ROWID")
        return self._db

    def get(self, key: str) -> dict | None:
        try:
            row = self._connection().execute("SELECT stored, journey FROM journey WHERE key = ?", (key,)).fetchone()
        except sqlite3.Error as error:
            logger.warning("live-tfl cache %s failed (%s)", self.path, error)
            return None
        if row is None or time.time() - row[0] >= CACHE_TTL_S:
            return None
        return json.loads(row[1])

    def put(self, key: str, journey: dict) -> None:
        now = time.time()
        try:
            db = self._connection()
            db.execute("INSERT OR REPLACE INTO journey (key, stored, journey) VALUES (?, ?, ?)",
                       (key, now, json.dumps(journey)))
            self._puts += 1
            if self._puts % SWEEP_EVERY == 0:
                db.execute("DELETE FROM journey WHERE stored < ?", (now - CACHE_TTL_S,))
        except sqlite3.Error as error:
            logger.warning("live-tfl cache %s failed (%s)", self.path, error)

    def take(self, keyed: bool) -> bool:
        rate = ratelimit.Rate(KEYED_PER_MINUTE if keyed else KEYLESS_PER_MINUTE, 60)
        return self.buckets.charge([("tfl-journey", rate)]).allowed

    def close(self) -> None:
        if self._db is not None:
            self._db.close()


def _cache_path() -> str:
    return os.environ.get("CLOSE_KNIT_LIVE_CACHE", "").strip() or os.path.join(tempfile.gettempdir(),
                                                                                "close-knit-live-tfl.sqlite")


def _measured(pair: Mapping[str, Any], journey: Mapping[str, Any], day: datetime.date) -> dict:
    from .commute import whole_minutes

    hub = (pair["hub"]["latitude"], pair["hub"]["longitude"])
    value = whole_minutes(journey["minutes"] + pair["lastLegMinutes"])
    # TfL measures up to the hub; the walk on is our estimate, so the pin can be nearer than the top of the range.
    return {"value": value, "unit": "minutes", "range": [min(whole_minutes(journey["minutes"]), value), value],
            "walkOnMinutes": whole_minutes(pair["lastLegMinutes"]), "quality": "measured",
            "basis": "tfl-journey-planner", "source": SOURCE,
            "label": f"{value} min, TfL Journey Planner, {day:%a} 08:30",
            "verifyUrl": verify_url(pair["origin"], hub, day), "planUrl": plan_url(pair["origin"], hub, day),
            "departs": f"{day.isoformat()}T08:30", "lines": journey["lines"], "modes": journey["modes"],
            "changes": journey["changes"], "hubMinutes": journey["minutes"], "legs": journey["legs"],
            "modelledValue": pair["fact"]["value"]}


def measure(pairs: list[Mapping[str, Any]], *, fetch: Callable[[str, float], bytes] | None = None,
            today: datetime.date | None = None, stage_timeout: float = STAGE_TIMEOUT_S) -> list[dict]:
    """One fact per pair (commute.live_pair: areaId, origin, hub, lastLegMinutes, the stage-1 fact), in order: TfL's
    answer plus our walk on from the hub (measured), or the stage-1 fact with FALLBACK_CAVEAT. Flag off: the stage-1
    facts as they are, nothing sent."""
    if not enabled() or not pairs:
        return [pair["fact"] for pair in pairs]
    started = time.monotonic()
    fetch = fetch or _fetch
    day = journey_date(today)
    app_key = os.environ.get("CLOSE_KNIT_TFL_APP_KEY", "").strip() or None
    journeys: list[dict | None] = [None] * len(pairs)
    store = _Store(_cache_path())
    pool = ThreadPoolExecutor(max_workers=PARALLEL, thread_name_prefix="live-tfl")
    calls = {}
    try:
        for index, pair in enumerate(pairs):
            key = cache_key(pair["areaId"], pair["hub"]["id"], day)
            journeys[index] = store.get(key)
            if journeys[index] is not None:
                continue
            if not store.take(app_key is not None):
                logger.info("live-tfl code=rate-limited pair=%s", key)
                continue
            url = request_url(pair["origin"], (pair["hub"]["latitude"], pair["hub"]["longitude"]), day, app_key)
            calls[pool.submit(_ask, fetch, url, key)] = (index, key)
        done, late = wait(calls, timeout=max(0.0, stage_timeout - (time.monotonic() - started)))
        for future in done:
            index, key = calls[future]
            journeys[index] = future.result()
            if journeys[index] is not None:
                store.put(key, journeys[index])
        for future in late:
            logger.info("live-tfl code=stage-timeout pair=%s", calls[future][1])
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
        store.close()
    return [_measured(pair, journey, day) if journey is not None else {**pair["fact"], "caveat": FALLBACK_CAVEAT}
            for pair, journey in zip(pairs, journeys)]


def verify(connection: Any, network: Mapping[str, Any] | None, release_id: str | None, area_ids: list[str],
           places: list[Mapping[str, Any]], n: int, *, max_areas: int | None = None,
           count: Callable[[list[str]], int] | None = None, fetch: Callable[[str, float], bytes] | None = None,
           today: datetime.date | None = None) -> dict[str, dict[str, dict]]:
    """Stage 2 for find_areas' short list: {area id: {place id: fact}} for the areas checked, in their order. The
    candidates are asked about their pinned transit places in order until `n` pass (passes; `count` says how many
    of the passing ids the list can show, all by default), the candidates or `max_areas` run out, or STAGE_TIMEOUT_S
    is spent. An area with no hub to ask about is checked with no facts. Flag off: {} (a no-op)."""
    if not enabled() or network is None:
        return {}
    from . import commute

    points = [place for place in places if place["target"]["kind"] == "point" and place["mode"] == "transit"]
    deadline = time.monotonic() + STAGE_TIMEOUT_S
    queue = list(area_ids)[:max_areas] if max_areas is not None else list(area_ids)
    checked, passed, kept = {}, [], 0
    while points and queue and kept < n:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        batch, queue = queue[:n - kept], queue[n - kept:]
        asked = [(area_id, place, commute.live_pair(connection, network, release_id, area_id, place, today))
                 for area_id in batch for place in points]
        asked = [item for item in asked if item[2] is not None]
        facts = measure([pair for _, _, pair in asked], fetch=fetch, today=today, stage_timeout=remaining)
        for area_id in batch:
            checked[area_id] = {}
        for (area_id, place, _), fact in zip(asked, facts):
            checked[area_id][place["id"]] = fact
        passed += [area_id for area_id in batch if passes(checked[area_id], points)]
        kept = count(passed) if count is not None else len(passed)
    return checked


def passes(facts: Mapping[str, Mapping[str, Any]], places: list[Mapping[str, Any]]) -> bool:
    """An area the short list can show as checked: every must place measured within its targetMinutes, and no other
    place measured over its own (a slower one is demoted, so the next candidate is asked too)."""
    for place in places:
        fact = facts.get(place["id"]) or {}
        measured = fact.get("quality") == "measured" and fact.get("value") is not None
        target = place.get("targetMinutes")
        if place.get("must") and not measured:
            return False
        if measured and target is not None and fact["value"] > target:
            return False
    return True
