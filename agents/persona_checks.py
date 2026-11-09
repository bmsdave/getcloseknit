"""Prod acceptance for the 2026-10-30 persona fix plans: one check per WS1-WS3 acceptance line of
persona-runs/2026-10-30/PLAN.md, the R2-* checks of persona-runs/2026-10-30-r2/PLAN.md (WS4) and the R3-* checks
of persona-runs/2026-10-30-r3/PLAN.md section 2 (WS-D) and the R4-* checks of persona-runs/2026-10-30-r4/PLAN.md
(WS4 step 1), and the DA-* checks of the data API (docs/architecture/mcp-data-api.md §13: describe_data, get,
query, get_places, errors, size budgets, the coverage guard, an alias; DA-p95 in the golden layer), and the F-*
freshness checks of persona-runs/2026-10-31-x1 (deploy/tools/freshness.py reads the publisher's newest period), over MCP
(Streamable HTTP), cloned from smoke_mcp_http.py.

    python3 agents/persona_checks.py --cold --golden   # right after an MCP deploy, before any warm-up call
    python3 agents/persona_checks.py --only M2-route-adds-up B1-priya-canary-wharf
    python3 agents/persona_checks.py --dry-run         # list the checks; no traffic
    python3 agents/persona_checks.py --base http://localhost:8080
    python3 agents/persona_checks.py --only L-live-musts --live   # CLOSE_KNIT_LIVE_TFL on: a skip becomes a FAIL
    python3 agents/persona_checks.py --only REACH-any-pin --reach # CLOSE_KNIT_REACH_MAP on: a skip becomes a FAIL

Every call sends X-Close-Knit-Team: 1 and names its MCP client ck-persona-checks, so it counts as our own
traffic (docs/product-analytics.md "Traffic"). Each check prints PASS, FAIL or SKIP with its elapsed seconds; the
run writes persona-runs/2026-10-30-r4/acceptance.json and exits 1 on any FAIL. V-verify-urls also opens each
verifyUrl once on its own host (TfL, Land Registry, police.uk, Ofsted), with no team header. --cold runs the timed B2/A4 checks
first, so they meet a cold process. --golden adds the golden layer: the TfL Journey Planner minutes recorded in
agents/golden_facts.json (agents/golden_commute.py) against what the tools say, and a burst of ten calls.
"""
import argparse, json, math, os, re, sys, time, urllib.error, urllib.parse, urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "persona-runs" / "2026-10-30-r4" / "acceptance.json"
SKILL = ROOT / "agents" / "claude" / "plugin" / "skills" / "find-a-home"
GOLDEN = ROOT / "agents" / "golden_facts.json"  # TfL JP at 08:30 for ~20 pairs (agents/golden_commute.py)
BASE = os.environ.get("CLOSE_KNIT_PUBLIC_URL", "https://getcloseknit.com")
CLIENT = "ck-persona-checks"
# X-Close-Knit-Team marks these calls as ours, so the dashboards leave them out of live use (usage.traffic).
HDR = {"content-type": "application/json", "accept": "application/json, text/event-stream", "x-close-knit-team": "1"}
# With CLOSE_KNIT_TEAM_KEY (deploy/.env.example) the checks get one person's budget of their own, not a share of
# this address's with whatever else runs from it.
if os.environ.get("CLOSE_KNIT_TEAM_KEY"):
    HDR |= {"x-close-knit-team-key": os.environ["CLOSE_KNIT_TEAM_KEY"], "x-close-knit-team-user": "ck-persona-checks"}
TIMEOUT = 180
# /mcp allows 120 tokens a minute per address and find_areas costs 10 (ratelimit.py), so a run's ~18 expensive
# calls can meet a 429: wait out its Retry-After (not counted in a check's seconds) and send again.
RETRIES_429, MAX_WAIT_429 = 4, 65

# Station centres as search_places answered on 2026-10-30 (lat, lng), so no check depends on another.
CANARY_WHARF = (51.5051073, -0.0209849)
LIVERPOOL_ST = (51.5176474, -0.0864414)
CLAPHAM_JN = (51.4644589, -0.1705184)
KINGS_CROSS = (51.5306, -0.1239)
AQUATICS_CENTRE = (51.5406, -0.0106)
CRYSTAL_PALACE_NSC = (51.4199, -0.0705)
WALTHAMSTOW = "uk:lsoa:E01004394"   # E17, the family-mover run
LLOYD_PARK = "uk:lsoa:E01004462"    # E17, the article-reader run
EASTBOURNE = "uk:lsoa:E01020948"    # Upperton, BN21
BECKENHAM = "uk:lsoa:E01000712"     # Beckenham East & Kelsey Park, BR3: was Beckenham Cricket Club
PECKHAM = "uk:lsoa:E01004063"       # Peckham Rye, SE15: was Warwick Gardens
FLOOD_AREA = "uk:lsoa:E01035295"    # the landlord run: 0.82% high, reported very-low
GREENWICH = "uk:lsoa:E01034193"     # Greenwich Peninsula East, SE10
LONDON, SOUTH_EAST = "E12000007", "E12000008"
LAMBETH = "uk:lad:E09000022"
# docs/reach-map.md section 6: the relocator's pin, 1.64 km from Paddington, the nearest hub, and one origin. Pilot of
# 2026-11-07: p50 33, spread 30-36, TfL's Journey Planner 38, the straight line 20.7.
REACH_PIN, REACH_AREA, REACH_TFL_MINUTES = (51.51487, -0.20091), "uk:lsoa:E01001884", 38
LEA_BRIDGE = "uk:lsoa:E01004427"         # E10, tech-family-swim: ~19 min (rail estimate) in find_areas, 48 in get_commute
BARKINGSIDE_WEST = "uk:lsoa:E01003649"   # IG5, article-reader: ranked 1 on a £118,750 typical flat (n=12)
# Station ids as search_places answered on 2026-10-30, for find_areas.near_stations.
WINCHMORE_HILL_STATION, WANSTEAD_STATION = "osm:n7147315248", "osm:n6486933492"  # the family-mover's leafy picks
WALTHAMSTOW_CENTRAL, ANGEL_STATION = "osm:n6391246144", "osm:n1670707904"
ANGEL_AT = (51.5322, -0.1058)  # Angel station: m11 judges the shortlisted area whose centre is nearest it
# The tech-dev run read 17.5 min to M&S at 3-7 Liverpool Rd from Angel N1; the unified place table's nearest M&S
# from the same area point read 8.6 min on 2026-10-30: find_areas must agree with it.
MS_NEAREST = {"id": "ms-nearest", "label": "Nearest M&S", "formula": "nearest", "radiusMetres": 800,
              "sets": {"a": {"label": "M&S", "any": [{"brand": "M&S"}, {"brand": "Marks & Spencer"},
                                                     {"brand": "M&S Food"}]}}}
BRAND_MAX_MINUTES = 10
LLOYD_PARK_POSTCODE = "E17 6RP"      # a postcode inside LLOYD_PARK (postcodes.io)
# api/area_api/personal_places.PARK_KINDS, and places.SIZE_CLASSES from PARK_MIN_HECTARES (2 ha) up.
PARK_KINDS = ("park", "common", "nature-reserve")
BIG_PARK_CLASSES = ("local", "district", "metropolitan", "regional")
CRIME_3 = {"factor": "crime", "importance": 3}  # find_areas needs one criterion besides the budget
# tech-family-swim: a £1m 3-bed house, the London Aquatics Centre by transit within 30 min (not a must).
LAC_30 = {"max_budget": 1000000, "bedrooms": 3, "property_type": "house", "top_n": 20, "regions": ["london"],
          "priorities": [CRIME_3], "places": [{"label": "London Aquatics Centre", "latitude": AQUATICS_CENTRE[0],
                                               "longitude": AQUATICS_CENTRE[1], "mode": "transit", "max_minutes": 30}]}
STALE_PHRASES = ("find_areas does not compute commute times", "no rental evidence")
SKILL_PHRASES = ("Close Knit searches every area", "a house with a garden")  # round 4 playbook (WS4 step 2)


class Fail(Exception):
    """A check's expectation did not hold."""


class Skip(Exception):
    """A check that cannot judge this prod (a flag it needs is off)."""


def expect(ok, message):
    if not ok:
        raise Fail(message)


CHECKS = []


def check(check_id, ws, line, cold=False, limit=None, golden=False):
    """Register a check: its id, workstream, the PLAN.md acceptance line, the cold time limit in seconds, and
    whether it is in the golden layer (run with --golden)."""
    def add(fn):
        CHECKS.append({"id": check_id, "ws": ws, "line": line, "cold": cold, "limit": limit, "golden": golden,
                       "run": fn})
        return fn
    return add


# --- MCP client -------------------------------------------------------------------------------------------------

def parse_body(raw, content_type=""):
    """One JSON-RPC message from a response body: plain JSON, or the last data line of an SSE stream."""
    text = raw.decode() if isinstance(raw, bytes) else raw
    if not text.strip():
        return None
    if "text/event-stream" in content_type or text.lstrip().startswith(("event:", "data:")):
        data = [line[5:].strip() for line in text.splitlines() if line.startswith("data:")]
        return json.loads(data[-1]) if data else None
    return json.loads(text)


def retry_after(header):
    """Seconds to wait from a 429's Retry-After (whole seconds): 5 when absent or unreadable, at most MAX_WAIT_429."""
    try:
        return min(MAX_WAIT_429, max(1.0, float(header)))
    except (TypeError, ValueError):
        return 5.0


class Client:
    def __init__(self, base):
        self.base = base.rstrip("/")
        self.session = None
        self.instructions = ""
        self.ids = 0
        self.cache = {}
        self.waited = 0.0  # seconds slept on 429s; run() takes them off the check's elapsed time
        self.limited = 0  # 429s met
        self.no_retry_after = 0  # 429s that carried no Retry-After (R-burst)
        self.live = False  # --live: CLOSE_KNIT_LIVE_TFL is on, so L-live-musts never skips
        self.reach = False  # --reach: CLOSE_KNIT_REACH_MAP is on, so REACH-any-pin never skips

    def rpc(self, method, params=None, notify=False):
        body = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        if not notify:
            self.ids += 1
            body["id"] = self.ids
        headers = dict(HDR, **({"mcp-session-id": self.session} if self.session else {}))
        request = urllib.request.Request(f"{self.base}/mcp", json.dumps(body).encode(), headers)
        for attempt in range(RETRIES_429 + 1):
            try:
                with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                    self.session = response.headers.get("mcp-session-id", self.session)
                    message = parse_body(response.read(), response.headers.get("content-type", ""))
                break
            except urllib.error.HTTPError as error:  # a 429 takes no tokens and runs nothing: safe to send again
                if error.code != 429 or attempt == RETRIES_429:
                    raise
                self.limited += 1
                self.no_retry_after += error.headers.get("retry-after") is None
                wait = retry_after(error.headers.get("retry-after"))
                print(f"  429 on {method}: waiting {wait:.0f} s", flush=True)
                time.sleep(wait)
                self.waited += wait
        if message and "error" in message:
            raise Fail(f"{method}: {message['error']}")
        return (message or {}).get("result")

    def initialize(self):
        result = self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                         "clientInfo": {"name": CLIENT, "version": "2026-10-30"}})
        self.instructions = result.get("instructions") or ""
        self.rpc("notifications/initialized", notify=True)
        return result

    def call(self, name, arguments):
        """(structuredContent, error text, raw result) of a tool call; repeated calls in one run are answered once."""
        key = (name, json.dumps(arguments, sort_keys=True))
        if key not in self.cache:
            result = self.rpc("tools/call", {"name": name, "arguments": arguments})
            error = (result["content"][0]["text"] if result.get("content") else "error") if result.get("isError") else None
            self.cache[key] = (result.get("structuredContent"), error, result)
        return self.cache[key]

    def tool(self, name, arguments):
        structured, error, _ = self.call(name, arguments)
        expect(error is None, f"{name} failed: {(error or '')[:300]}")
        return structured


# --- helpers ----------------------------------------------------------------------------------------------------

def find(obj, key):
    """The first value under `key` anywhere in obj (depth first), or None."""
    if isinstance(obj, dict):
        if key in obj:
            return obj[key]
        values = obj.values()
    elif isinstance(obj, list):
        values = obj
    else:
        return None
    for value in values:
        found = find(value, key)
        if found is not None:
            return found
    return None


def strings(obj):
    """Every string inside obj."""
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for value in obj.values():
            yield from strings(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from strings(value)


def number(value):
    return value.get("value") if isinstance(value, dict) else value


def areas_of(answer):
    rows = (answer.get("value") or {}).get("areas") or []
    expect(rows, "no areas")
    return rows


def place_factors(area):
    return [f for f in area.get("factors") or [] if str(f.get("factorId", "")).startswith("place:")]


def area_text(area):
    return " ".join(str(area.get(key) or "") for key in ("name", "title", "borough"))


def commute_places(answer):
    value = answer.get("value")
    rows = value if isinstance(value, list) else (value or {}).get("places") or []
    expect(rows, "no places in the answer")
    return rows


def has_source_name(answer):
    return any(source.get("sourceName") for source in answer.get("sources") or [])


def lat_lng(row):
    """(lat, lng) of a search_places hit: latitude/longitude, or center [lng, lat]."""
    if row.get("latitude") is not None and row.get("longitude") is not None:
        return row["latitude"], row["longitude"]
    center = row.get("center") or []
    return (center[1], center[0]) if len(center) == 2 else None


def pin(label, at, mode=None, minutes=None, must=False):
    place = {"label": label, "latitude": at[0], "longitude": at[1]}
    if mode:
        place.update(mode=mode, max_minutes=minutes, must=must)
    return place


def region_of(client, area_id):
    return (find(client.tool("get_area_overview", {"area_id": area_id}), "rankScope") or {}).get("code")


def must_breaks(rows, limit):
    """Areas whose place factor is outside the must: fit out or minutes over the limit."""
    return [(a["name"], f.get("fitKind"), f.get("rawValue")) for a in rows for f in place_factors(a)
            if f.get("fitKind") == "out" or (f.get("rawValue") is not None and f["rawValue"] > limit)]


def none_named(client, arguments, banned):
    rows = areas_of(client.tool("find_areas", arguments))
    hits = [area_text(a) for a in rows if any(word.lower() in area_text(a).lower() for word in banned)]
    expect(not hits, f"kept {hits[:3]}")
    return f"{len(rows)} areas, none in {', '.join(banned)}"


def quick_match(client, place):
    """A cold find_areas with one nearest-of-a-kind place: some area, none timed out, the place scored."""
    rows = areas_of(client.tool("find_areas", {"max_budget": 650000, "bedrooms": 2, "places": [place]}))
    timed_out = [a["name"] for a in rows if "timeout" in json.dumps(a.get("notScored") or [])]
    expect(not timed_out, f"place timed out in {timed_out[:3]}")
    expect(any(f.get("rawValue") is not None for a in rows for f in place_factors(a)), "the place scored nowhere")
    return f"{len(rows)} areas, first {rows[0]['name']}"


# --- WS1: places engine -----------------------------------------------------------------------------------------

@check("B1-priya-canary-wharf", "WS1", "find_areas rent 2300 1-bed, Canary Wharf transit 35 must, crime 4: no place "
       "factor out or over 35, no Bexley area verified")
def b1_priya(c):
    rows = areas_of(c.tool("find_areas", {
        "market": "rent", "max_budget": 2300, "bedrooms": 1, "priorities": [{"factor": "crime", "importance": 4}],
        "places": [pin("Canary Wharf", CANARY_WHARF, "transit", 35, must=True)]}))
    broken = must_breaks(rows, 35)
    expect(not broken, f"must broken: {broken[:3]}")
    bexley = [a["name"] for a in rows if a.get("borough") == "Bexley"
              and any(f.get("verified") is True for f in place_factors(a))]
    expect(not bexley, f"Bexley areas verified: {bexley[:3]}")
    return f"{len(rows)} areas in {sorted({a.get('borough') or '?' for a in rows})}"


@check("B1-aisha-dan-liverpool-st", "WS1", "find_areas buy 750000 3-bed, Liverpool St transit 40 must: no Coulsdon")
def b1_aisha_dan(c):
    return none_named(c, {"max_budget": 750000, "bedrooms": 3,
                          "places": [pin("Liverpool St", LIVERPOOL_ST, "transit", 40, must=True)]}, ["Coulsdon"])


@check("B1-marco-kings-cross", "WS1", "find_areas rent 2800 1-bed, KX transit 25 must: no Crayford, Sutton, Orpington")
def b1_marco(c):
    return none_named(c, {"market": "rent", "max_budget": 2800, "bedrooms": 1,
                          "places": [pin("King's Cross", KINGS_CROSS, "transit", 25, must=True)]},
                      ["Crayford", "Sutton", "Orpington"])


def must_tier(area):
    """0: every must met; 1: unverified (a must resting on an estimate or a modelled minute, neither met nor failed;
    round 2 called it unknown); 2: a must failed. A stated mustStatus wins over fitKind: an estimate brought back by
    relax() is out of band but unverified."""
    musts = [f for f in place_factors(area) if f.get("must")]
    status = [f.get("mustStatus") or area.get("mustStatus") for f in musts]
    if any(s == "failed" or (s is None and f.get("fitKind") == "out") for f, s in zip(musts, status)):
        return 2
    return 1 if any(f.get("verified") is False or s in ("unknown", "unverified") for f, s in zip(musts, status)) else 0


@check("B2-brand-waitrose-or-ms", "WS1", "cold find_areas buy 650000 2-bed, supermarket 'Waitrose or M&S' walk 15: "
       ">=1 area < 15 s", cold=True, limit=15)
def b2_brand(c):
    return quick_match(c, {"label": "Waitrose or M&S", "category": "supermarket", "brand": "Waitrose or M&S",
                           "mode": "walk", "max_minutes": 15})


@check("B2-sport-swimming", "WS1", "cold find_areas, sports_club sport swimming car 20: >=1 area < 15 s",
       cold=True, limit=15)
def b2_swimming(c):
    return quick_match(c, {"label": "Swimming", "category": "sports_club", "sport": "swimming",
                           "mode": "car", "max_minutes": 20})


@check("B2-pool-no-boroughs", "WS1", "cold find_areas, nearest pool, no boroughs: >=1 area < 15 s",
       cold=True, limit=15)
def b2_pool(c):
    return quick_match(c, {"label": "Pool", "category": "pool"})


@check("A4-top-school-cold", "WS1", "cold find_areas, top_school 100 primary walk 15: < 10 s", cold=True, limit=10)
def a4_top_school(c):
    return quick_match(c, {"label": "Top 100 primary", "top_school": 100, "school_phase": "primary",
                           "mode": "walk", "max_minutes": 15})


def claimed_changes(place):
    """(mode, changes) for each estimate whose breakdown does not say changes: null (R3 row 3: a rail or
    straight-line estimate cannot know them; 'change: 0.0' read as 'no changes')."""
    return [(mode, (entry.get("breakdown") or {}).get("changes", "missing"))
            for mode, entry in (place.get("modes") or {}).items()
            if (entry.get("estimate") or place.get("estimate")) and isinstance(entry.get("breakdown"), dict)
            and (entry["breakdown"].get("changes", "missing") is not None)]


@check("M5-eastbourne-estimate", "R2-WS2", "get_commute(Eastbourne LSOA, Clapham Jn): car and transit minutes, "
       "estimate true, transit range reaches the real 85-105 min, breakdown {walkToStation, wait, onBoard, change}; "
       "R3: every estimate breakdown (also Lea Bridge's rail to the Aquatics Centre) says changes null")
def m5_eastbourne(c):
    place = commute_places(c.tool("get_commute", {"area_id": EASTBOURNE,
                                                  "places": [pin("Clapham Junction", CLAPHAM_JN)]}))[0]
    modes = place.get("modes") or {}
    car, transit = (number((modes.get(mode) or {}).get("minutes")) for mode in ("car", "transit"))
    expect(car is not None and transit is not None, f"car {car}, transit {transit}")
    estimate = place.get("estimate") or (modes.get("transit") or {}).get("estimate")
    expect(estimate is True, f"estimate {estimate}")
    # The door-to-door train is 85-105 min; one figure (116, range [116, 116]) claims an exact time it can't know.
    low, high = ((modes.get("transit") or {}).get("range") or find(place, "range") or [None, None])[:2]
    expect(None not in (low, high) and low <= 105 and high >= 85, f"transit range [{low}, {high}] misses 85-105")
    breakdown = find(place, "breakdown")
    expect(isinstance(breakdown, dict), "no breakdown")
    missing = [key for key in ("walkToStation", "wait", "onBoard", "change") if key not in breakdown]
    expect(not missing, f"breakdown lacks {missing}")
    expect(not claimed_changes(place), f"Eastbourne changes {claimed_changes(place)}, not null")
    lea = commute_places(c.tool("get_commute", {"area_id": LEA_BRIDGE, "places": [pin("London Aquatics Centre",
                                                                                      AQUATICS_CENTRE)]}))[0]
    expect(not claimed_changes(lea), f"Lea Bridge {' '.join(m for m, _ in claimed_changes(lea))} changes "
                                     f"{[v for _, v in claimed_changes(lea)]}, not null")
    return f"car {car}, transit {transit} min, range {low}-{high} (estimate, {place.get('reason')})"


def _walthamstow_to_liverpool_st(c):
    return c.tool("get_commute", {"area_id": WALTHAMSTOW, "places": [pin("Liverpool St", LIVERPOOL_ST)]})


ROUTE_GAP_MINUTES = 8  # commute.ROUTE_GAP_MINUTES: further from the minutes shown, a route is not their journey


@check("M2-route-adds-up", "WS1", "get_commute(E01004394, Liverpool St): each route representative false or legs + "
       "waitMinutes == totalMinutes; every route has origin.kind; R3: a representative route's totalMinutes plus "
       f"the hub's last leg is within {ROUTE_GAP_MINUTES} min of the transit minutes shown")
def m2_route(c):
    places = commute_places(_walthamstow_to_liverpool_st(c))
    routes = [r for p in places for r in p.get("routes") or []]
    expect(routes, "no routes")
    for place in places:
        shown = number(((place.get("modes") or {}).get("transit") or {}).get("minutes"))
        hub_walk = (place.get("hub") or {}).get("walkFromHubMinutes") or 0
        for route in place.get("routes") or []:
            expect((route.get("origin") or {}).get("kind"), f"route without origin.kind: {sorted(route)}")
            if route.get("representative") is False:
                continue
            total = route.get("totalMinutes")
            legs = sum(leg.get("minutes") or 0 for leg in route.get("legs") or [])
            wait = route.get("waitMinutes") or 0
            expect(legs + wait == total, f"legs {legs} + wait {wait} != {total}")
            # A route that ends at the hub leaves out the walk on to the place; one whose last leg is that walk
            # (R3 row 17, commute.example_route) already counts it.
            ends_at_place = place.get("label") is not None and any(
                leg.get("mode") == "walk" and leg.get("to") == place["label"] for leg in route.get("legs") or [])
            last_leg = 0 if ends_at_place else hub_walk
            expect(shown is None or total is None or abs(total + last_leg - shown) <= ROUTE_GAP_MINUTES,
                   f"representative route {total} + {last_leg} last leg vs {shown} min shown")
    return f"{len(routes)} routes, {sum(r.get('representative') is False for r in routes)} not representative"


def _nearest_park(c, area_id, expected):
    """nearestPark is a real park (PARK_KINDS, 2 ha or more, no sports club) and the one expected."""
    park = find(c.tool("get_area_overview", {"area_id": area_id}), "nearestPark")
    expect(isinstance(park, dict) and park.get("name"), f"nearestPark {park!r}")
    name = park["name"]
    expect(not any(word in name.lower() for word in ("cricket", "club")), f"nearestPark {name!r} is a cricket or sports club")
    expect(park.get("kind", "park") in PARK_KINDS, f"nearestPark {name!r} kind {park.get('kind')}")
    expect(park.get("sizeClass") in BIG_PARK_CLASSES, f"nearestPark {name!r} sizeClass {park.get('sizeClass')}")
    expect(expected.lower() in name.lower(), f"nearestPark {name!r}, expected {expected}")
    return name


@check("m6-park-beckenham", "WS1", "get_area_overview(Beckenham LSOA): nearestPark in PARK_KINDS, 2 ha or more, "
       "not a cricket club: Beckenham Place Park")
def m6_beckenham(c):
    return _nearest_park(c, BECKENHAM, "Beckenham Place Park")


@check("m6-park-peckham", "WS1", "get_area_overview(Peckham LSOA): nearestPark Peckham Rye Park")
def m6_peckham(c):
    return _nearest_park(c, PECKHAM, "Peckham Rye")


# --- WS2: shortlist, prices and tool surface --------------------------------------------------------------------

@check("M1-shortlist-ranks", "WS2", "find_areas buy 450000 2-bed, crime 5, station-access 4: no LAD > 2, "
       "criteria[0] not budget, standing (>=4 distinct) and aheadBecause on every area")
def m1_shortlist(c):
    answer = c.tool("find_areas", {"max_budget": 450000, "bedrooms": 2, "priorities": [
        {"factor": "crime", "importance": 5}, {"factor": "station-access", "importance": 4}]})
    rows = areas_of(answer)
    crowded = [lad for lad, n in Counter(a.get("borough") for a in rows).items() if n > 2]
    expect(not crowded, f"more than 2 areas in {crowded}")
    criteria = answer["value"].get("criteria") or []
    expect(criteria and criteria[0].get("kind") != "budget", f"criteria[0] {criteria[:1]}")
    missing = [a["name"] for a in rows if a.get("standing") is None or "aheadBecause" not in a]
    expect(not missing, f"no standing/aheadBecause: {missing[:3]}")
    standings = {a["standing"] for a in rows}
    expect(len(standings) >= min(4, len(rows)), f"standing values {sorted(standings)}")
    return f"{len(rows)} areas over {len({a.get('borough') for a in rows})} LADs, criteria[0] {criteria[0].get('kind')}"


def _in_region(c, regions, code):
    rows = areas_of(c.tool("find_areas", {"max_budget": 350000, "bedrooms": 2, "regions": regions, "top_n": 6,
                                          "priorities": [CRIME_3]}))
    outside = [(a["name"], region) for a in rows if (region := region_of(c, a["geographyId"])) != code]
    expect(not outside, f"outside {code}: {outside[:3]}")
    return f"{len(rows)} areas, all in {code}"


@check("M8-regions-london", "WS2", "find_areas buy 350000 2-bed, regions [london]: every area in London")
def m8_london(c):
    return _in_region(c, ["london"], LONDON)


@check("M8-regions-south-east", "WS2", "find_areas, regions [E12000008]: every area in the South East (rankScope)")
def m8_south_east(c):
    return _in_region(c, [SOUTH_EAST], SOUTH_EAST)


@check("A3-schools-range", "WS2", "find_areas ranges [{schools, min 70}]: invalid-query error naming top_school")
def a3_schools_range(c):
    _, error, _ = c.call("find_areas", {"max_budget": 450000, "bedrooms": 2,
                                        "ranges": [{"layer": "schools", "min": 70}]})
    expect(error is not None, "answered without an error")
    expect("top_school" in error, f"error does not name top_school: {error[:200]}")
    return error[:120]


@check("M9-any-of-pool", "WS2", "find_areas places [{Pool, any_of [Aquatics Centre, Crystal Palace NSC], transit 25, "
       "must}]: every area rawValue <= 25 or verified false")
def m9_any_of(c):
    rows = areas_of(c.tool("find_areas", {"max_budget": 600000, "bedrooms": 2, "places": [{
        "label": "Pool", "mode": "transit", "max_minutes": 25, "must": True, "any_of": [
            {"label": "London Aquatics Centre", "latitude": AQUATICS_CENTRE[0], "longitude": AQUATICS_CENTRE[1]},
            {"label": "Crystal Palace NSC", "latitude": CRYSTAL_PALACE_NSC[0], "longitude": CRYSTAL_PALACE_NSC[1]}]}]}))
    broken = [(a["name"], f.get("rawValue")) for a in rows for f in place_factors(a)
              if f.get("verified") is not False and (f.get("rawValue") is None or f["rawValue"] > 25)]
    expect(not broken, f"over 25 min and verified: {broken[:3]}")
    return f"{len(rows)} areas"


@check("M11-venues-and-stations", "WS2", "search_places: Aquatics Centre and Crystal Palace NSC best with lat/lng; "
       "'Liverpool St' best is a station; R4 WS1 1d: get_commute(E01031453, category gp) nearest is a GP, never a "
       "podiatry, dental, physio, osteopath, optician or aesthetics clinic")
def m11_search_places(c):
    for query, word in (("London Aquatics Centre", "aquatics"), ("Crystal Palace National Sports Centre", "sports")):
        best = c.tool("search_places", {"q": query})["value"].get("best") or {}
        expect(word in str(best.get("name", "")).lower() and lat_lng(best), f"{query}: best {best}")
    best = c.tool("search_places", {"q": "Liverpool St"})["value"].get("best") or {}
    expect(best.get("kind") == "station", f"Liverpool St: best {best}")
    gp = (commute_places(c.tool("get_commute", {"area_id": BOGNOR_CENTRAL,
                                                "places": [{"label": "GP", "category": "gp"}]}))[0]
          .get("nearest") or {}).get("name")
    expect(gp and not NOT_A_GP.search(gp), f"{BOGNOR_CENTRAL} nearest GP {gp!r}")
    return f"Liverpool St -> {best.get('name')}; Bognor Regis Central GP {gp}"


@check("m4-street-name", "R3-WS-C", "search_places('Broadview Close, Eastbourne'): never a TN25 street with "
       "confidence other than low; search_places('Chester Road E11'): best is a Chester Road (whole words, so never "
       "Chichester Road), or match none with candidates")
def m4_street_name(c):
    answer = c.tool("search_places", {"q": "Broadview Close, Eastbourne"})
    value = answer.get("value") or {}
    best = value.get("best")
    confidence = value.get("confidence") or answer.get("confidence")
    row = next((a for a in value.get("areas") or [] if best and a.get("geographyId") == best.get("id")), {})
    in_tn25 = bool(best) and "TN25" in json.dumps([best, row])
    expect(not (in_tn25 and confidence != "low"), f"Broadview Close: best {best.get('id') if best else None} in "
                                                  f"TN25, confidence {confidence}")
    value = c.tool("search_places", {"q": "Chester Road E11"}).get("value") or {}
    best = value.get("best")
    if best is None or value.get("match") == "none":
        return f"Chester Road E11: match none, {len(value.get('candidates') or [])} candidates"
    name = str(best.get("name") or "")
    expect(re.search(r"(^|[\s,\d])chester road\b", name, re.IGNORECASE), f"'Chester Road E11' best {name!r}")
    return f"Chester Road E11 -> {name}; Broadview Close confidence {confidence}"


def metres(a, b):
    """Rough metres between two (lat, lng) points (equirectangular; fine inside a city)."""
    x = math.radians(b[1] - a[1]) * math.cos(math.radians((a[0] + b[0]) / 2))
    return 6371000 * math.hypot(x, math.radians(b[0] - a[0]))


def nearest_area(rows, at):
    """The row whose centre [lng, lat] is nearest a (lat, lng) point."""
    centred = [a for a in rows if len(a.get("center") or []) == 2]
    expect(centred, "no area has a center")
    return min(centred, key=lambda a: metres((a["center"][1], a["center"][0]), at))


@check("m11-brand-angel", "R3-WS-D", "find_areas near Angel, place M&S (supermarket, walk 15): the shortlisted area "
       f"nearest Angel station reaches M&S in <= {BRAND_MAX_MINUTES} min, within 1 min of the unified place table's "
       "nearest M&S (evaluate_custom_criterion nearest)")
def m11_brand_angel(c):
    rows = areas_of(c.tool("find_areas", {
        "market": "rent", "max_budget": 2800, "bedrooms": 1, "top_n": 20, "include_over_budget": True,
        "near_stations": [{"station_id": ANGEL_STATION, "max_walk_minutes": 10}],
        "places": [{"label": "M&S", "category": "supermarket", "brand": "M&S", "mode": "walk", "max_minutes": 15}]}))
    angel = nearest_area(rows, ANGEL_AT)
    minutes = next((f.get("rawValue") for f in place_factors(angel)), None)
    unified = next((a.get("value") for a in areas_of(c.tool("evaluate_custom_criterion", {
        "criterion": MS_NEAREST, "area_ids": [angel["geographyId"]]})) if a.get("geographyId") == angel["geographyId"]),
        None)
    expect(minutes is not None and minutes <= BRAND_MAX_MINUTES, f"{angel['name']}: M&S {minutes} min")
    expect(unified is None or abs(minutes - unified) <= 1, f"{angel['name']}: M&S {minutes} min, place table {unified}")
    return f"{angel['name']}: M&S {minutes} min (place table {unified}), nearest Angel of {len(rows)}"


@check("venue-unverified", "R2-WS2", "search_places('Crystal Palace National Sports Centre'): the venue carries "
       "facilitiesVerified false, or is dropped")
def venue_unverified(c):
    venues = [v for v in (c.tool("search_places", {"q": "Crystal Palace National Sports Centre"})["value"]
                          .get("venues") or []) if "crystal palace" in str(v.get("name", "")).lower()]
    if not venues:
        return "dropped"
    unflagged = [(v.get("id"), v.get("facilitiesVerified")) for v in venues if v.get("facilitiesVerified") is not False]
    expect(not unflagged, f"facilitiesVerified not false: {unflagged[:3]}")
    return f"{len(venues)} venue(s), facilitiesVerified false"


@check("M4-like-for-like-listing", "WS2", "assess_listing(SE15 4QY, 525000, flat, 2-bed, 64 m2): compared with flats, "
       "not below-local, |difference| <= 10%")
def m4_listing(c):
    value = c.tool("assess_listing", {"postcode": "SE15 4QY", "asking_price": 525000, "bedrooms": 2,
                                      "floor_area_sqm": 64, "property_type": "flat"})["value"]
    compared = find(value, "comparedWith") or {}
    expect(compared.get("propertyType") == "flat", f"comparedWith {compared}")
    price = value.get("price") or {}
    verdict, difference = price.get("verdict"), price.get("differencePercent")
    expect(verdict != "below-local", f"verdict {verdict}")
    expect(difference is not None and abs(difference) <= 10, f"differencePercent {difference}")
    return f"{verdict}, {difference}% vs {compared.get('basis') or compared}"


@check("M3-one-typical-price", "WS2", "E17 LSOA: get_area_overview, assess_listing and get_home_prices give the same "
       "typicalPrice.value")
def m3_typical(c):
    listing = c.tool("assess_listing", {"postcode": "E17 7DE", "asking_price": 690000, "bedrooms": 3})["value"]
    area_id = listing["area"]["geographyId"]
    prices = {"assess_listing": number(find(listing, "typicalPrice")),
              "get_area_overview": number(find(c.tool("get_area_overview", {"area_id": area_id}), "typicalPrice")),
              "get_home_prices": number(find(c.tool("get_home_prices", {"property_ref": "E17 7DE"}), "typicalPrice"))}
    expect(None not in prices.values() and len(set(prices.values())) == 1, f"{area_id}: {prices}")
    # R2: the same home type gives one price too (flats in Lloyd Park, E17).
    listing = c.tool("assess_listing", {"postcode": LLOYD_PARK_POSTCODE, "asking_price": 450000, "bedrooms": 2,
                                        "property_type": "flat"})["value"]
    expect(listing["area"]["geographyId"] == LLOYD_PARK, f"{LLOYD_PARK_POSTCODE} is in {listing['area']}")
    rows = areas_of(c.tool("find_areas", {
        "max_budget": 450000, "bedrooms": 2, "property_type": "flat", "top_n": 20, "include_over_budget": True,
        "near_stations": [{"station_id": WALTHAMSTOW_CENTRAL, "max_walk_minutes": 15}], "priorities": [CRIME_3]}))
    row = next((a for a in rows if a.get("geographyId") == LLOYD_PARK), None)
    expect(row is not None, f"{LLOYD_PARK} not in find_areas near Walthamstow Central")
    typed = {"find_areas": number(row.get("typicalPrice")), "assess_listing": number(find(listing, "typicalPrice")),
             "get_area_overview": number(find(c.tool("get_area_overview", {
                 "area_id": LLOYD_PARK, "bedrooms": 2, "property_type": "flat"}), "typicalPrice"))}
    expect(None not in typed.values() and len(set(typed.values())) == 1, f"flat {LLOYD_PARK}: {typed}")
    return f"{area_id}: {prices['get_area_overview']}; flat {typed['find_areas']}"


@check("M4-no-floor-area", "R2-WS1", "assess_listing(E18 2NS, 740000, 3-bed terraced, no floor area): "
       "|differencePercent| <= 5 (about +2% vs the terraced median, not +21.7%), verdictBasis set")
def m4_no_floor_area(c):
    value = c.tool("assess_listing", {"postcode": "E18 2NS", "asking_price": 740000, "bedrooms": 3,
                                      "property_type": "terraced", "tenure": "freehold"})["value"]
    price = value.get("price") or {}
    difference = price.get("differencePercent")
    expect(difference is not None and abs(difference) <= 5, f"differencePercent {difference}")
    basis = find(value, "verdictBasis")
    expect(basis, "no verdictBasis")
    return f"{price.get('verdict')}, {difference}% ({basis})"


@check("M3-house-over-flat", "WS2", "find_areas buy 1000000 3-bed Lambeth: house estimatedPrice >= flat estimate")
def m3_house(c):
    def estimates(kind):
        rows = areas_of(c.tool("find_areas", {"max_budget": 1000000, "bedrooms": 3, "property_type": kind,
                                              "boroughs": [LAMBETH], "priorities": [CRIME_3],
                                              "include_over_budget": True}))
        return {a["geographyId"]: (a["name"], a.get("estimatedPrice")) for a in rows}
    house, flat = estimates("house"), estimates("flat")
    both = [area for area in house if area in flat and None not in (house[area][1], flat[area][1])]
    expect(both, "no area priced as both a house and a flat")
    cheaper = [house[area][0] for area in both if house[area][1] < flat[area][1]]
    expect(not cheaper, f"house below flat in {cheaper[:3]}")
    return f"{len(both)} areas compared"


@check("M7-similar-cheaper", "WS2", "find_similar_areas(E01004462, cheaper, 2-bed, max 450000): every estimate <= "
       "450000, every title set, crime no more than 10 percentile points worse")
def m7_similar(c):
    rows = areas_of(c.tool("find_similar_areas", {"area_id": LLOYD_PARK, "cheaper": True, "bedrooms": 2,
                                                  "max_budget": 450000}))
    over = [(a["name"], a.get("estimatedPrice")) for a in rows
            if a.get("estimatedPrice") is None or a["estimatedPrice"] > 450000]
    expect(not over, f"over budget: {over[:3]}")
    untitled = [a["name"] for a in rows if not a.get("title")]
    expect(not untitled, f"no title: {untitled[:3]}")

    def crime(area_id):
        return find(c.tool("get_area_overview", {"area_id": area_id})["value"].get("crime"), "regionPercentile")
    origin = crime(LLOYD_PARK)
    expect(origin is not None, f"no crime regionPercentile for {LLOYD_PARK}")
    worse = [(a["name"], p) for a in rows if (p := crime(a["geographyId"])) is None or p > origin + 10]
    expect(not worse, f"crime percentile > {origin} + 10: {worse[:3]}")
    return f"{len(rows)} areas, origin crime percentile {origin}"


@check("M10-flood-mapped-band", "WS2", "get_flood_risk(E01035295): riversSea.highestMappedBand high, no schemaVersion "
       "in value, a sourceName")
def m10_flood(c):
    answer = c.tool("get_flood_risk", {"area_id": FLOOD_AREA})
    value = answer.get("value") or {}
    band = (find(value, "riversSea") or {}).get("highestMappedBand")
    expect(band == "high", f"highestMappedBand {band}")
    expect("schemaVersion" not in value, "schemaVersion inside value")
    expect(has_source_name(answer), "no source with a sourceName")
    return f"highestMappedBand {band}, atRiskShare {find(value, 'atRiskShare')}"


@check("m2-rent-honesty", "WS2", "get_rent_levels(1-bed, LSOA): averageMonthlyRent, confidence medium, titled source")
def m2_rent(c):
    answer = c.tool("get_rent_levels", {"area_ids": [WALTHAMSTOW], "bedrooms": 1})
    rent = find(answer.get("value"), "averageMonthlyRent")
    expect(rent is not None, "no averageMonthlyRent")
    expect(answer.get("confidence") == "medium", f"confidence {answer.get('confidence')}")
    expect(has_source_name(answer), "no source with a sourceName")
    return f"averageMonthlyRent {number(rent)}"


@check("M2-commute-no-coordinates", "WS2", "get_commute(E01004394, Liverpool St): no coordinates key")
def m2_no_coordinates(c):
    expect('"coordinates"' not in json.dumps(_walthamstow_to_liverpool_st(c)), "coordinates in the MCP answer")
    return "no coordinates"


@check("m1-watch-slug-and-wording", "WS2", "build_watch_spec('Greenwich - Deptford', 1 bedroom): slug without --, "
       "text says 1 bedroom")
def m1_watch(c):
    value = c.tool("build_watch_spec", {"name": "Greenwich - Deptford", "area_ids": [GREENWICH],
                                        "max_price": 450000, "min_bedrooms": 1})["value"]
    slug, prompt = value["spec"]["slug"], value.get("schedulePrompt") or ""
    expect("--" not in slug, f"slug {slug}")
    expect("1 bedroom" in prompt and "1 bedrooms" not in prompt, "schedulePrompt does not say '1 bedroom'")
    return f"slug {slug}"


@check("#4-portal-house-filter", "WS2", "get_listing_search_links(property_type house): Rightmove "
       "propertyTypes=detached,semi-detached,terraced")
def portal_house(c):
    value = c.tool("get_listing_search_links", {"area_ids": [WALTHAMSTOW], "max_price": 700000, "min_bedrooms": 3,
                                                "property_type": "house"})["value"]
    rightmove = [urllib.parse.unquote(s) for s in strings(value) if "rightmove.co.uk" in s]
    expect(rightmove, "no Rightmove link")
    expect(any("propertyTypes=detached,semi-detached,terraced" in url for url in rightmove), f"{rightmove[0][:160]}")
    return f"{len(rightmove)} Rightmove links"


@check("m13-street-area-prices", "WS2", "get_home_prices('Bellenden Road SE15 4QY'): areaPrices not null")
def m13_street(c):
    expect(find(c.tool("get_home_prices", {"property_ref": "Bellenden Road SE15 4QY"}), "areaPrices") is not None,
           "areaPrices null")
    return "areaPrices set"


@check("m5-commute-center", "WS2", "get_commute(places [{label, center [lng, lat]}]) succeeds")
def m5_center(c):
    rows = commute_places(c.tool("get_commute", {"area_id": WALTHAMSTOW, "places": [
        {"label": "Liverpool St", "center": [LIVERPOOL_ST[1], LIVERPOOL_ST[0]]}]}))
    return f"{len(rows)} place(s)"


@check("P1-13-overview-size", "WS2", "get_area_overview answer < 20 KB")
def p1_13_size(c):
    size = len(json.dumps(c.tool("get_area_overview", {"area_id": WALTHAMSTOW})).encode())
    expect(size < 20_000, f"{size} bytes")
    return f"{size} bytes"


# --- R3: confident wrong signals (persona-runs/2026-10-30-r3/PLAN.md section 2) ---------------------------------

KX_25 = {"market": "rent", "max_budget": 2800, "bedrooms": 1, "top_n": 20, "priorities": [CRIME_3],
         "places": [pin("King's Cross", KINGS_CROSS, "transit", 25, must=True)]}       # tech-dev and the r2 #3 call
ST_ALBANS_POOL = {"max_budget": 900000, "bedrooms": 3, "property_type": "house", "top_n": 20,
                  "boroughs": ["uk:lad:E07000240"], "priorities": [CRIME_3],
                  "places": [{"label": "Public pool", "category": "pool", "mode": "walk", "max_minutes": 20}]}
ST_ALBANS_POOL_MUST = {**ST_ALBANS_POOL, "places": [{**ST_ALBANS_POOL["places"][0], "must": True}]}
LS_40_HOUSE = {"max_budget": 750000, "bedrooms": 3, "property_type": "house", "top_n": 20, "priorities": [CRIME_3],
               "places": [pin("Liverpool St", LIVERPOOL_ST, "transit", 40, must=True)]}  # family-mover
INDIE_RENT = {"market": "rent", "max_budget": 2300, "bedrooms": 1, "top_n": 10, "regions": ["london"],
              "custom": [{"preset_id": "indie-cafes", "importance": 4}], "priorities": [CRIME_3]}  # relocator
FLAT_450 = {"max_budget": 450000, "bedrooms": 2, "property_type": "flat", "top_n": 10, "regions": ["london"],
            "priorities": [CRIME_3]}                                                       # article-reader
TIER = {"met": 0, "unverified": 1, "unknown": 1, "failed": 2}
# Row 6 orders within, stretch, unknown; over (only with include_over_budget) shares unknown's place, so either order
# of the two passes (the decision layer puts over first).
BAND = {"within": 0, "stretch": 1, "unknown": 2, "over": 2}
COVERAGE_GAP_WALK = 45   # minutes: a longer walk to the nearest of a kind is a gap in the map, not a distance
NR_MIXED_SAMPLE = 6      # met areas whose get_commute B1-nr-mixed reads
ONE_COMMUTE_SAMPLE, ONE_COMMUTE_SLACK = 6, 1.0
GOLDEN_SLACK, GOLDEN_SHARE = 2, 0.9
IMPLAUSIBLE_SHARE, IMPLAUSIBLE_FLOOR = 0.5, 150000


def load_golden():
    return json.loads(GOLDEN.read_text())


def budget_band(area):
    """The band the MCP orders by (R3 row 6: budgetBand, judged on the same-type figure), else budgetFit."""
    return area.get("budgetBand") or area.get("budgetFit")


def is_typed(arguments):
    """A typed search with a budget (R4 WS2 2d): a house or flat at a max_budget."""
    return arguments.get("property_type") not in (None, "any") and arguments.get("max_budget") is not None


def sort_key(area, typed=False):
    """The one MCP order (R3 row 8): must tier, then budget band (within, stretch, then unknown or over), then
    standing (none last). A typed search puts every within row first (R4 WS2 2d), then the same key."""
    standing = area.get("standing")
    key = (TIER.get(area.get("mustStatus"), 0), BAND.get(budget_band(area), 2),
           -(standing if standing is not None else -1))
    return (budget_band(area) != "within",) + key if typed else key


def order_breaks(rows, depth=3, typed=False):
    """Neighbours out of order on the first `depth` parts of sort_key (plus the within part when typed)."""
    depth += typed
    return [(rows[i - 1]["name"], rows[i]["name"]) for i in range(1, len(rows))
            if sort_key(rows[i], typed)[:depth] < sort_key(rows[i - 1], typed)[:depth]]


def must_factor(area):
    return next((f for f in place_factors(area) if f.get("must")), {})


def quality(factor):
    """A factor's fact.quality (R3 section 3: the Fact dict), else a quality on the factor itself."""
    return (factor.get("fact") or {}).get("quality") or factor.get("quality")


def commute_answer(place):
    """get_commute's one answer for a place as (minutes, range): its fact (R3 row 4, commute.commute_fact, the figure
    find_areas scores), else the transit minutes, else the rail estimate's."""
    fact = place.get("fact")
    if isinstance(fact, dict) and fact.get("value") is not None:
        minutes = number(fact["value"])
        return minutes, fact.get("range") or [minutes, minutes]
    modes = place.get("modes") or {}
    entry = modes.get("transit") or modes.get("rail") or {}
    minutes = number(entry.get("minutes"))
    return minutes, entry.get("range") or [minutes, minutes]


def headline_minutes(place):
    """get_commute's headline minutes (commute_answer)."""
    return commute_answer(place)[0]


FAMILY_SEARCH = {"market": "buy", "max_budget": 1200000, "bedrooms": 4, "property_type": "house", "top_n": 10,
                 "regions": ["london"], "priorities": [{"factor": "crime", "importance": 3},
                                                       {"factor": "good-primaries", "importance": 5}],
                 "places": [{"label": "Office", "latitude": 51.5365, "longitude": -0.1255, "mode": "transit",
                             "max_minutes": 60, "must": True},
                            {"label": "Top school", "top_school": 20, "school_phase": "secondary", "mode": "walk",
                             "max_minutes": 20},
                            {"label": "Park", "category": "park", "mode": "walk", "max_minutes": 10}]}
ANSWER_BYTES = 60_000


@check("A-answer-size", "L1", f"a family find_areas of 10 rows: the answer is under {ANSWER_BYTES} bytes "
       "(115 KB before; some clients refuse long tool results)")
def a_answer_size(c):
    answer = c.tool("find_areas", FAMILY_SEARCH)
    size = len(json.dumps(answer, separators=(",", ":"), ensure_ascii=False).encode())
    expect(size <= ANSWER_BYTES, f"{size} bytes")
    return f"{size} bytes"


@check("G-guided-questions", "L1", "the guided questions over MCP: describe_data lists the site's, the instructions "
       "offer them, and their answers run in find_areas")
def g_guided_questions(c):
    questions = c.tool("describe_data", {"kind": "questions"})["value"]["questions"]
    ids = [question["id"] for question in questions]
    expect("street-trees" in ids and "green" in ids and "park" in ids, f"missing questions: {ids}")
    expect('describe_data(kind: "questions")' in c.instructions, "the server instructions do not offer the questions")
    answer = c.tool("find_areas", {"max_budget": 700000, "bedrooms": 2, "top_n": 3, "answers": {
        "where": ["london"], "green": ["leafy"], "street-trees": ["trees"], "park": ["park-nice"]}})
    named = [item["id"] for item in answer["value"]["criteria"]]
    expect("range:green-streets" in named and "range:green-share" in named, f"criteria: {named}")
    expect(areas_of(answer), "no areas")
    return f"{len(ids)} questions, {len(named)} criteria"


@check("B1-commute-golden", "R3-WS-A+B", "find_areas for each golden query (KX 25, Canary Wharf 45, Liverpool St 40 "
       "musts): no golden area whose must is met while TfL Journey Planner at 08:30 is over the target "
       "(replaces B1-unverified-must-tier)", golden=True)
def b1_commute_golden(c):
    facts = load_golden()
    judged, wrong = 0, []
    for query_id, arguments in facts["queries"].items():
        pairs = {pair["areaId"]: pair for pair in facts["pairs"] if pair["query"] == query_id}
        for row in areas_of(c.tool("find_areas", arguments)):
            pair = pairs.get(row.get("geographyId"))
            if pair is None or not must_factor(row):
                continue
            judged += 1
            if must_tier(row) == 0 and pair["jpMinutes"] > pair["targetMinutes"]:
                wrong.append(f"{row['name']} {must_factor(row).get('rawValue')} met, TfL {pair['jpMinutes']} > "
                             f"{pair['targetMinutes']}")
    expect(judged, "no golden pair in any shortlist")
    expect(not wrong, f"{len(wrong)} musts met against TfL at 08:30: {wrong[:4]}")
    return f"{judged} pairs judged, none met over TfL"


@check("golden-range", "R3-WS-B", f"get_commute for every golden pair: for >= {GOLDEN_SHARE:.0%} the transit range "
       f"contains TfL Journey Planner's 08:30 minutes +- {GOLDEN_SLACK}", golden=True)
def golden_range(c):
    pairs = load_golden()["pairs"]
    misses = []
    for pair in pairs:
        place = commute_places(c.tool("get_commute", {"area_id": pair["areaId"], "places": [pair["place"]]}))[0]
        low, high = commute_answer(place)[1][:2]
        if None in (low, high) or not low - GOLDEN_SLACK <= pair["jpMinutes"] <= high + GOLDEN_SLACK:
            misses.append(f"{pair.get('name') or pair['areaId']} [{low}, {high}] vs TfL {pair['jpMinutes']}")
    inside = len(pairs) - len(misses)
    expect(inside >= GOLDEN_SHARE * len(pairs), f"{inside} of {len(pairs)} inside: {misses[:4]}")
    return f"{inside} of {len(pairs)} inside"


@check("B1-golden-no-false-fail", "R4-WS2", "get_commute for every golden pair TfL Journey Planner meets at 08:30: "
       "a modelled or estimate range never starts over the target (R4 WS2 2e fails a must whose low end is over it)",
       golden=True)
def b1_golden_no_false_fail(c):
    pairs = [pair for pair in load_golden()["pairs"] if pair["jpMinutes"] <= pair["targetMinutes"]]
    expect(pairs, "no golden pair that TfL meets")
    judged, wrong = 0, []
    for pair in pairs:
        place = commute_places(c.tool("get_commute", {"area_id": pair["areaId"], "places": [pair["place"]]}))[0]
        if quality(place) == "measured":  # TfL's own answer, not the rule
            continue
        judged += 1
        low = commute_answer(place)[1][0]
        if low is not None and low > pair["targetMinutes"]:
            wrong.append(f"{pair.get('name') or pair['areaId']} from {low} > {pair['targetMinutes']}, "
                         f"TfL {pair['jpMinutes']}")
    expect(not wrong, f"{len(wrong)} areas TfL meets would fail: {wrong[:4]}")
    return f"{judged} of {len(pairs)} met pairs judged, none would fail"


@check("R-burst", "R3-WS-D", "10 find_areas back to back (a batch of ten): every one answers, and each 429 carries "
       "Retry-After", golden=True)
def r_burst(c):
    limited, missing = getattr(c, "limited", 0), getattr(c, "no_retry_after", 0)
    for n in range(1, 11):
        areas_of(c.tool("find_areas", {"max_budget": 350000, "bedrooms": 2, "regions": ["london"], "top_n": n,
                                       "priorities": [CRIME_3]}))
    missing = getattr(c, "no_retry_after", 0) - missing
    expect(not missing, f"{missing} 429s without Retry-After")
    return f"10 answered, {getattr(c, 'limited', 0) - limited} 429s waited out"


@check("B1-nr-mixed", "R3-WS-A+B", f"find_areas rent 2800 1-bed, KX transit 25 must: no met area (first "
       f"{NR_MIXED_SAMPLE}) whose factor has nationalRailMixed or whose get_commute says nationalRailNotModelled, "
       "unless its quality is measured")
def b1_nr_mixed(c):
    met = [a for a in areas_of(c.tool("find_areas", KX_25)) if must_tier(a) == 0][:NR_MIXED_SAMPLE]
    wrong = []
    for row in met:
        factor = must_factor(row)
        if quality(factor) == "measured":
            continue
        if factor.get("nationalRailMixed"):
            wrong.append(f"{row['name']}: nationalRailMixed")
            continue
        place = commute_places(c.tool("get_commute", {"area_id": row["geographyId"],
                                                      "places": [pin("King's Cross", KINGS_CROSS)]}))[0]
        if place.get("nationalRailNotModelled"):
            wrong.append(f"{row['name']}: get_commute nationalRailNotModelled")
    expect(not wrong, f"met though National Rail is not modelled: {wrong[:4]}")
    return f"{len(met)} met areas checked"


@check("M2-one-commute", "R3-WS-B", "find_areas £1m 3-bed house, Aquatics Centre transit 30: each area's minutes "
       f"(Lea Bridge and the first {ONE_COMMUTE_SAMPLE}) within {ONE_COMMUTE_SLACK:g} of get_commute's headline; R4 "
       "WS3 3d: Lea Bridge's get_commute shows one headline (a transit mode that differs says 'National Rail not "
       "modelled')")
def m2_one_commute(c):
    rows = areas_of(c.tool("find_areas", LAC_30))
    sample = [a for a in rows if a.get("geographyId") == LEA_BRIDGE] + [a for a in rows[:ONE_COMMUTE_SAMPLE]
                                                                         if a.get("geographyId") != LEA_BRIDGE]
    differ = []
    for row in sample:
        found = next((f.get("rawValue") for f in place_factors(row)), None)
        place = commute_places(c.tool("get_commute", {"area_id": row["geographyId"],
                                                      "places": [pin("London Aquatics Centre", AQUATICS_CENTRE)]}))[0]
        shown = headline_minutes(place)
        if found is None or shown is None or abs(found - shown) > ONE_COMMUTE_SLACK:
            differ.append(f"{row['name']}: find_areas {found}, get_commute {shown}")
    expect(not differ, f"two answers to one question: {differ[:4]}")
    lea = commute_places(c.tool("get_commute", {"area_id": LEA_BRIDGE,
                                                "places": [pin("London Aquatics Centre", AQUATICS_CENTRE)]}))[0]
    shown, transit = headline_minutes(lea), (lea.get("modes") or {}).get("transit") or {}
    other = number(transit.get("minutes"))
    expect(None in (shown, other) or abs(shown - other) <= ONE_COMMUTE_SLACK
           or "national rail not modelled" in str(transit.get("label") or "").lower(),
           f"Lea Bridge: headline {shown} and transit {other} with no 'National Rail not modelled' label")
    return f"{len(sample)} areas agree; Lea Bridge headline {shown}"


@check("M3-budget-must", "R3-WS-A", "find_areas £1m 3-bed house, budget_must, Aquatics Centre transit 30: every area "
       "within on its same-type typicalPrice; an unknown budget is never met (replaces M3-budget-truth)")
def m3_budget_must(c):
    budget = LAC_30["max_budget"]
    rows = areas_of(c.tool("find_areas", {**LAC_30, "budget_must": True}))
    broken = []
    for row in rows:
        fit, typical = budget_band(row), number(row.get("typicalPrice"))
        if fit in ("stretch", "over") or (typical is not None and typical > budget):
            broken.append(f"{row['name']} {fit} {typical}")
        elif fit in (None, "unknown") and row.get("mustStatus") == "met":
            broken.append(f"{row['name']} unknown budget but met")
    expect(not broken, f"budget must let through: {broken[:4]}")
    return f"{len(rows)} areas, all within or unverified"


@check("M3-stretch-not-top", "R3-WS-A", "find_areas £750k 3-bed house, Liverpool St transit 40 must: within before "
       "stretch before unknown in each tier, and no within area whose same-type typicalPrice is over the budget")
def m3_stretch_not_top(c):
    budget = LS_40_HOUSE["max_budget"]
    rows = areas_of(c.tool("find_areas", LS_40_HOUSE))
    over = [(a["name"], typical) for a in rows if budget_band(a) == "within"
            and (typical := number(a.get("typicalPrice"))) is not None and typical > budget]
    expect(not over, f"within but the type sells over {budget}: {over[:3]}")
    breaks = order_breaks(rows, depth=2, typed=is_typed(LS_40_HOUSE))
    expect(not breaks, f"{breaks[0][0]} above {breaks[0][1]} on budget band ({len(breaks)} breaks)" if breaks else "")
    fits = Counter(budget_band(a) for a in rows)
    return f"{fits['within']} within, {fits['stretch']} stretch"


@check("M6-indie-find-areas", "R3-WS-C", "find_areas rent 2300 1-bed London, custom indie-cafes: each area's share "
       "equals evaluate_custom_criterion's (null where too few cafés), never 1.0 from none (replaces M6-indie-cafes)")
def m6_indie_find_areas(c):
    rows = areas_of(c.tool("find_areas", INDIE_RENT))
    shares = {a["geographyId"]: (a["name"], next((f.get("rawValue") for f in a.get("factors") or []
                                                  if f.get("factorId") == "custom:indie-cafes"), None)) for a in rows}
    table = {a.get("geographyId"): a.get("value") for a in areas_of(c.tool("evaluate_custom_criterion", {
        "preset_id": "indie-cafes", "area_ids": list(shares)[:10]}))}
    differ = [f"{name} {share} vs {table.get(area_id)}" for area_id, (name, share) in shares.items()
              if area_id in table and ((share is None) != (table[area_id] is None)
                                       or (share is not None and abs(share - table[area_id]) > 0.01))]
    expect(not differ, f"find_areas share vs the strict table: {differ[:4]}")
    return f"{len(shares)} areas agree"


@check("M1-rank-monotonic", "R3-WS-A", "find_areas rent 2800 1-bed, KX transit 25 must: rankBasis standing, an "
       "orderedBy sentence, and the order never breaks (tier, budget band, -standing)")
def m1_rank_monotonic(c):
    value = c.tool("find_areas", KX_25)["value"]
    rows = areas_of({"value": value})
    expect(value.get("rankBasis") == "standing", f"rankBasis {value.get('rankBasis')}")
    breaks = order_breaks(rows)
    expect(not breaks, f"{breaks[0][0]} above {breaks[0][1]} ({len(breaks)} breaks)" if breaks else "")
    expect(value.get("orderedBy"), "no orderedBy sentence")
    return f"{len(rows)} areas in order"


@check("M1-no-zeroing", "R3-WS-A", "find_areas £900k 3-bed house in St Albans, nearest pool walk 20: an area a zero "
       "fit zeroes (score or mapScore 0) keeps its standing place in the order")
def m1_no_zeroing(c):
    rows = areas_of(c.tool("find_areas", ST_ALBANS_POOL))
    breaks = order_breaks(rows, typed=is_typed(ST_ALBANS_POOL))
    expect(not breaks, f"{breaks[0][0]} above {breaks[0][1]} ({len(breaks)} breaks)" if breaks else "")
    zeroed = sum((a.get("mapScore") if "mapScore" in a else a.get("score")) == 0 for a in rows)
    return f"{len(rows)} areas in order, {zeroed} zeroed"


@check("B2-coverage-gap", "R4-WS2", f"find_areas St Albans, nearest pool walk 20: a walk over {COVERAGE_GAP_WALK} "
       "min (Harpenden 125-147) is quality unknown with coverageGap, and never a met must; R4 WS2 2e (rewritten): with "
       "the pool a must, no listed area's must has coverageGap and a caveat names the areas left out")
def b2_coverage_gap(c):
    rows = areas_of(c.tool("find_areas", ST_ALBANS_POOL))
    long = [(a, f) for a in rows for f in place_factors(a) if (f.get("rawValue") or 0) > COVERAGE_GAP_WALK]
    wrong = [f"{a['name']} {f.get('rawValue')} min" for a, f in long
             if not (f.get("coverageGap") is True and quality(f) == "unknown")
             or (f.get("must") and (f.get("mustStatus") or a.get("mustStatus")) == "met")]
    expect(not wrong, f"long walks scored as distances: {wrong[:4]}")
    answer = c.tool("find_areas", ST_ALBANS_POOL_MUST)
    listed = [f"{a['name']} {f.get('rawValue')} min" for a in areas_of(answer) for f in place_factors(a)
              if f.get("must") and f.get("coverageGap")]
    expect(not listed, f"a must on a coverage gap stays listed: {listed[:4]}")
    said = next((text for text in map(str, answer.get("caveats") or [])
                 if "left out" in text and f"{COVERAGE_GAP_WALK}-min" in text), None)
    expect(said, f"no caveat naming the areas left out on a coverage gap (over a {COVERAGE_GAP_WALK}-min walk)")
    return f"{len(long)} gaps flagged; {said[:100]}"


@check("M10-flood-postcode", "R3-WS-A+C", "assess_listing(SE15 4QY flat; E17 4PP terraced): the flood answer leads "
       "with homes per band at level postcode")
def m10_flood_postcode(c):
    for postcode, price, kind in (("SE15 4QY", 525000, "flat"), ("E17 4PP", 600000, "terraced")):
        flood = c.tool("assess_listing", {"postcode": postcode, "asking_price": price, "bedrooms": 2,
                                          "property_type": kind})["value"].get("flood") or {}
        level = find(flood, "level")
        expect(level == "postcode", f"{postcode}: flood level {level}, read from the area's land")
    return "SE15 4QY, E17 4PP at postcode level"


@check("m2-rent-basis", "R3-WS-A", "assess_listing(E17 7DE, rent 2000, 1-bed): verdict against the borough average "
       "(never above-local or below-local), verdictBasis borough-all-tenancies, confidence low")
def m2_rent_basis(c):
    answer = c.tool("assess_listing", {"postcode": "E17 7DE", "asking_price": 2000, "market": "rent", "bedrooms": 1})
    price = (answer.get("value") or {}).get("price") or {}
    verdict, basis = price.get("verdict"), price.get("verdictBasis")
    expect(verdict and "local" not in verdict, f"verdict {verdict}")
    expect(basis == "borough-all-tenancies", f"verdictBasis {basis}")
    confidence = price.get("confidence") or answer.get("confidence")
    expect(confidence == "low", f"confidence {confidence}")
    return f"{verdict} ({basis}, {price.get('differencePercent')}%)"


@check("M3-implausible", "R3-WS-C", "find_areas £450k 2-bed flat London: a typicalPrice under half the shortlist's "
       f"median (or Barkingside West under £{IMPLAUSIBLE_FLOOR:,}) has plausibility low, and a low one is never within")
def m3_implausible(c):
    rows = areas_of(c.tool("find_areas", FLAT_450))
    typicals = sorted(t for a in rows if (t := number(a.get("typicalPrice"))) is not None)
    expect(typicals, "no typicalPrice")
    median = typicals[len(typicals) // 2]
    flagged, wrong = 0, []
    for row in rows:
        typical, plausibility = number(row.get("typicalPrice")), find(row, "plausibility")
        if plausibility == "low":
            flagged += 1
            if budget_band(row) == "within":
                wrong.append(f"{row['name']} plausibility low but within")
        elif typical is not None and (typical < IMPLAUSIBLE_SHARE * median or (
                row.get("geographyId") == BARKINGSIDE_WEST and typical < IMPLAUSIBLE_FLOOR)):
            wrong.append(f"{row['name']} {typical} (median {median})")
    expect(not wrong, f"implausible typical prices: {wrong[:3]}")
    return f"{len(rows)} areas, {flagged} flagged"


@check("B1-england-commute-caveat", "R3-WS-A", "find_areas buy 750000 3-bed, Liverpool St transit 40 must, no "
       "regions: 'Searched all of England' comes with a caveat counting the areas with no routed minutes")
def b1_england_commute_caveat(c):
    answer = c.tool("find_areas", {"max_budget": 750000, "bedrooms": 3,
                                   "places": [pin("Liverpool St", LIVERPOOL_ST, "transit", 40, must=True)]})
    caveats = [str(text) for text in answer.get("caveats") or []]
    if not any("all of England" in text for text in caveats):
        return "not an England-wide search"
    said = next((text for text in caveats if "no routed minutes" in text), None)
    expect(said, "says 'Searched all of England' but not that areas outside London had no routed minutes")
    return said[:120]


# --- R4: right first shortlist, honest numbers (persona-runs/2026-10-30-r4/PLAN.md WS4 step 1) -----------------

WALTHAMSTOW_CENTRAL_AREA = "uk:lsoa:E01004406"  # Waltham Forest 016A, E17: the article-reader's similar-areas origin
HIGHAMS_PARK_EAST = "uk:lsoa:E01004379"         # E4, by the Weaver line: 38-45 min to Liverpool St at 08:30
TOTTENHAM_GREEN_WEST = "uk:lsoa:E01002070"      # N15: PureGym Seven Sisters (N15 5JT) is a short walk; prod read 43 min
SEVEN_SISTERS_STATION = "osm:n3803245041"
BOGNOR_CENTRAL = "uk:lsoa:E01031453"            # Bognor Regis Central, PO21: its nearest "GP" was a podiatry clinic
GREENLEAF_URN = "103054"                        # Greenleaf Primary School, E17
NOT_A_GP = re.compile(r"podiat|chiropod|dental|physio|osteo|optic|aesthetic", re.IGNORECASE)  # personal_places 1d
HOUSE_MARKET_MIN_SHARE = 1 / 3   # home_search.HOUSE_MARKET_MIN_SHARE: houses' share of MSOA sales over 36 months
RENT_FRESH_MONTH = "2026-09"     # the 22 Oct 2026 ONS PIPR edition
CLEAR_FAIL_RATIO = 1.5           # a must this far over its target is a clear fail, never listed (WS2 2e)
HIGHAMS_PARK_JP = (38, 45)       # TfL Journey Planner to Liverpool St at 08:30, the range the answer must reach
TFL_API, PPD_API, POLICE_API = "https://api.tfl.gov.uk/", "https://landregistry.data.gov.uk/", "https://data.police.uk/api/"
OFSTED_HOST = "reports.ofsted.gov.uk"
TFL_OS_LINE = "Contains OS data © Crown copyright and database rights 2016 and Geomni UK Map data © and database rights [2019]"
PARK_10 = {"label": "Park", "category": "park", "mode": "walk", "max_minutes": 10}
TOP_PRIMARY_15 = {"label": "Top 100 primary", "top_school": 100, "school_phase": "primary", "mode": "walk",
                  "max_minutes": 15}
CRIME_5 = {"factor": "crime", "importance": 5}
# family-mover turn 1 (persona-runs/2026-10-30-r3/family-mover-ck.md): £750k 3-bed house, Liverpool St 40 must.
FAMILY_1 = {"max_budget": 750000, "bedrooms": 3, "property_type": "house", "top_n": 20, "regions": ["london"],
            "priorities": [CRIME_5], "places": [pin("Liverpool St", LIVERPOOL_ST, "transit", 40, must=True), PARK_10,
                                                TOP_PRIMARY_15]}
# tech-family-swim turn 1: £1m 3-bed house, the Aquatics Centre within 25 min by transit (a must), a swimming club.
SWIM_1 = {"max_budget": 1000000, "bedrooms": 3, "property_type": "house", "top_n": 20, "regions": ["london"],
          "priorities": [CRIME_5], "places": [
              pin("London Aquatics Centre", AQUATICS_CENTRE, "transit", 25, must=True), TOP_PRIMARY_15, PARK_10,
              {"label": "Swimming club", "category": "sports_club", "sport": "swimming", "mode": "transit",
               "max_minutes": 20}]}
# tech-dev turn 1: KX 25 and a PureGym within a 12-minute walk, both musts.
TECH_DEV_1 = {**KX_25, "places": KX_25["places"] + [{"label": "PureGym", "category": "gym", "brand": "PureGym",
                                                      "mode": "walk", "max_minutes": 12, "must": True}]}
# downsizer turn 1: the South East, a 2-bed up to £350k, a GP and a pharmacy within a 15-minute walk (musts).
DOWNSIZER_1 = {"max_budget": 350000, "bedrooms": 2, "top_n": 10, "regions": [SOUTH_EAST], "priorities": [CRIME_3],
               "places": [{"label": "GP", "category": "gp", "mode": "walk", "max_minutes": 15, "must": True},
                          {"label": "Pharmacy", "category": "pharmacy", "mode": "walk", "max_minutes": 15,
                           "must": True}]}
LAC_30_MUST = {**LAC_30, "places": [{**LAC_30["places"][0], "must": True}]}
RANGE_LABEL = re.compile(r"\d+\s*[-–]\s*\d+")


def place_slug(label):
    """The place factor's id after 'place:' (home_search: lower case, dashes, 18 characters)."""
    return re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")[:18].strip("-") or "place"


def titled(rows, words):
    """Rows whose name, title or borough holds one of the words."""
    return [area_text(a) for a in rows if any(word.lower() in area_text(a).lower() for word in words)]


def crime_factor(area):
    return next((f for f in area.get("factors") or [] if f.get("factorId") in ("crime", "range:crime")), None)


def verify_url(item):
    """An item's verifyUrl, on itself or its fact."""
    return (item or {}).get("verifyUrl") or ((item or {}).get("fact") or {}).get("verifyUrl")


def fetch_page(url):
    """(HTTP status, text) of one GET on a third-party host: no team header (it is not our prod)."""
    request = urllib.request.Request(url, headers={"user-agent": CLIENT, "accept": "application/json, text/html"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        return error.code, ""
    except (urllib.error.URLError, TimeoutError) as error:  # DNS, refused, timeout: name the URL, not a bare error
        return f"unreachable ({error})", ""


def verify_page(url, urn=None):
    """None when a verifyUrl opens (HTTP 200) and reads as its source should, else what is wrong: TfL journeys,
    Land Registry PPD rows, a police.uk JSON array, an Ofsted page naming the URN."""
    if not url.startswith((TFL_API, PPD_API, POLICE_API)) and OFSTED_HOST not in url:
        return "not a primary-source page an assistant can read"
    status, text = fetch_page(url)
    if status != 200:
        return f"HTTP {status}" if isinstance(status, int) else status
    try:
        if url.startswith(TFL_API):
            ok = bool(json.loads(text).get("journeys"))
        elif url.startswith(PPD_API):
            ok = bool((json.loads(text).get("result") or {}).get("items"))
        elif url.startswith(POLICE_API):
            ok = isinstance(json.loads(text), list)
        else:
            ok = bool(urn) and urn in text
    except (ValueError, AttributeError):
        ok = False
    return None if ok else "unreadable"


@check("M3-one-price", "R4-WS2", "find_areas £450k 2-bed flat London: each row's budget factor rawValue = "
       "estimatedPrice = typicalPrice (unless ballpark-ppm) and its budgetLabel never says '2-bed'; "
       "get_area_overview(2-bed flat) for the top 3 gives the same typicalPrice")
def m3_one_price(c):
    rows = areas_of(c.tool("find_areas", FLAT_450))
    wrong = []
    for row in rows:
        if row.get("priceBasis") == "ballpark-ppm":
            continue
        budget = next((f.get("rawValue") for f in row.get("factors") or [] if f.get("factorId") == "affordability"),
                      None)
        prices = (budget, row.get("estimatedPrice"), number(row.get("typicalPrice")))
        if None in prices or len(set(prices)) != 1:
            wrong.append(f"{row['name']} budget factor {budget}, estimatedPrice {prices[1]}, typicalPrice {prices[2]}")
        if re.search(r"\d-bed", str(row.get("budgetLabel") or "")):
            wrong.append(f"{row['name']} budgetLabel {row['budgetLabel']!r}")
    for row in rows[:3]:
        shown = number(find(c.tool("get_area_overview", {"area_id": row["geographyId"], "bedrooms": 2,
                                                         "property_type": "flat"}), "typicalPrice"))
        if shown != number(row.get("typicalPrice")):
            wrong.append(f"{row['name']} find_areas {number(row.get('typicalPrice'))}, get_area_overview {shown}")
    expect(not wrong, f"two prices for one area: {wrong[:4]}")
    return f"{len(rows)} areas, one price each"


@check("M3-similar-one-price", "R4-WS2", "find_similar_areas(Waltham Forest 016A, max 450000, 2-bed flat): every "
       "estimatedPrice = get_area_overview(2-bed flat) typicalPrice")
def m3_similar_one_price(c):
    rows = areas_of(c.tool("find_similar_areas", {"area_id": WALTHAMSTOW_CENTRAL_AREA, "max_budget": 450000,
                                                  "bedrooms": 2, "property_type": "flat"}))
    differ = []
    for row in rows:
        shown = number(find(c.tool("get_area_overview", {"area_id": row["geographyId"], "bedrooms": 2,
                                                         "property_type": "flat"}), "typicalPrice"))
        if row.get("estimatedPrice") is None or row["estimatedPrice"] != shown:
            differ.append(f"{row['name']} {row.get('estimatedPrice')} vs overview {shown}")
    expect(not differ, f"find_similar_areas prices differ: {differ[:4]}")
    return f"{len(rows)} areas, one price each"


@check("m2-rent-fresh", "R4-WS1", f"get_rent_levels(E17 LSOA, 1-bed): the ONS month is {RENT_FRESH_MONTH} or later")
def m2_rent_fresh(c):
    rows = c.tool("get_rent_levels", {"area_ids": [WALTHAMSTOW], "bedrooms": 1}).get("value") or []
    expect(rows, "no rent rows")
    stale = [(row.get("geographyId"), row.get("month")) for row in rows
             if str(row.get("month") or "") < RENT_FRESH_MONTH]
    expect(not stale, f"rent month before {RENT_FRESH_MONTH}: {stale[:3]}")
    return f"month {rows[0].get('month')}"


# --- R4b F2: one price, rents, crime level (persona-runs/2026-10-30-r4/COMPARISON.md sections 4 and 6) ---------

BD_HOUSE_400 = {"boroughs": ["uk:lad:E09000002"], "bedrooms": 3, "property_type": "house", "max_budget": 400000,
                "top_n": 8, "priorities": [CRIME_3]}           # the landlord: every row "out" on a £418-449k ballpark
WALTHAMSTOW_CENTRAL_MSOA = "uk:msoa:E02000910"  # the article reader: crime 77.5 beside its LSOA's 23.6, one title
RENT_STALE_CAVEAT = "ONS publishes monthly; a newer month may be out."  # api/area_api/area_rents.STALE_CAVEAT


@check("M3-budget-fit-typed", "R4b-F2", "find_areas B&D 3-bed house £400k: a within-budget row's budget factor "
       "never reads 'out' (its fit is on the same-type figure), and no caveat says the budget has no fit")
def m3_budget_fit_typed(c):
    out = c.tool("find_areas", BD_HOUSE_400)
    rows = areas_of(out)
    wrong = [f"{row['name']} {factor.get('fitKind')} on {factor.get('rawValue')}" for row in rows
             if budget_band(row) == "within" for factor in row.get("factors") or []
             if factor.get("factorId") == "affordability" and factor.get("fitKind") == "out"]
    expect(not wrong, f"within budget but the factor says out: {wrong[:3]}")
    blamed = [caveat for caveat in out.get("caveats") or [] if "'budget' has no fit" in caveat]
    expect(not blamed, f"caveat blames the budget: {blamed[0][:120]}" if blamed else "")
    return f"{sum(budget_band(row) == 'within' for row in rows)} within, none out"


@check("M8-crime-level", "R4b-F2", "get_area_overview(Walthamstow Central MSOA): crime.level msoa and a verifyNote "
       "for the MSOA (an LSOA's says LSOA); topTypes never list anti-social behaviour, which the rate leaves out")
def crime_level(c):
    msoa = find(c.tool("get_area_overview", {"area_id": WALTHAMSTOW_CENTRAL_MSOA}), "crime") or {}
    lsoa = find(c.tool("get_area_overview", {"area_id": WALTHAMSTOW}), "crime") or {}
    expect((msoa.get("level"), lsoa.get("level")) == ("msoa", "lsoa"),
           f"level {msoa.get('level')} (MSOA), {lsoa.get('level')} (LSOA)")
    expect(str(msoa.get("verifyNote") or "").endswith("MSOA"), f"MSOA verifyNote {msoa.get('verifyNote')!r}")
    asb = [row.get("category") for row in (msoa.get("topTypes") or []) + (lsoa.get("topTypes") or [])
           if "anti-social" in str(row.get("category"))]
    expect(not asb, f"topTypes list {asb[0]}" if asb else "")
    return f"msoa {msoa.get('value')}, lsoa {lsoa.get('value')}"


@check("m2-rent-stale-said", "R4b-F2", "while the ONS rent month is before "
       f"{RENT_FRESH_MONTH}, get_rent_levels, get_area_overview(rent) and find_areas(rent) each say a newer month "
       "may be out (find_areas on each row's priceFact too)")
def rent_stale_said(c):
    levels = c.tool("get_rent_levels", {"area_ids": [WALTHAMSTOW], "bedrooms": 1})
    month = str(((levels.get("value") or [{}])[0]).get("month") or "")
    if month >= RENT_FRESH_MONTH:
        return f"month {month}: fresh, nothing to say"
    answers = {"get_rent_levels": levels,
               "get_area_overview": c.tool("get_area_overview", {"area_id": WALTHAMSTOW, "market": "rent",
                                                                 "bedrooms": 1}),
               "find_areas": c.tool("find_areas", {**INDIE_RENT, "custom": [], "top_n": 3})}
    silent = [name for name, out in answers.items() if RENT_STALE_CAVEAT not in (out.get("caveats") or [])]
    silent += [f"find_areas {row['name']} priceFact" for row in areas_of(answers["find_areas"])
               if (row.get("priceFact") or {}).get("note") != RENT_STALE_CAVEAT]
    expect(not silent, f"month {month}, not said by {silent[:3]}")
    return f"month {month}, said by all three"


@check("m16-ofsted-dated", "R4-WS1", "rank_schools(Waltham Forest primaries): Greenleaf (URN 103054) has "
       "inspectionDate and an Ofsted verifyUrl, and either no overall grade or 'check the newest report'")
def m16_ofsted_dated(c):
    rows = find(c.tool("rank_schools", {"area_id": WALTHAMSTOW, "pool": "council", "council": "Waltham Forest",
                                        "phase": "primary", "criteria": [{"measure": "ks2-rwm-expected"}],
                                        "limit": 100}), "schools") or []
    school = next((row for row in rows if str(row.get("urn")) == GREENLEAF_URN), None)
    expect(school is not None, f"URN {GREENLEAF_URN} not ranked")
    expect(school.get("inspectionDate"), "Greenleaf has no inspectionDate")
    expect(OFSTED_HOST in str(verify_url(school) or ""), f"Greenleaf verifyUrl {verify_url(school)}")
    # The grade may sit on the row or under standingInspection (get_area_overview's shape): read it wherever it is.
    grade = school["grade"] if "grade" in school else school.get("overallGrade", find(school, "grade"))
    expect(grade in (None, "report card") or "check the newest report" in json.dumps(school).lower(),
           f"Greenleaf grade {grade!r} ({school['inspectionDate']}) without 'check the newest report'")
    return f"Greenleaf inspected {school['inspectionDate']}, grade {grade}"


@check("m11-puregym-seven-sisters", "R4-WS1", "find_areas near Seven Sisters, place PureGym (gym, walk 10): "
       "Tottenham Green West reaches a PureGym in <= 10 min (PureGym Seven Sisters, N15 5JT)")
def m11_puregym(c):
    rows = areas_of(c.tool("find_areas", {
        "market": "rent", "max_budget": 2800, "bedrooms": 1, "top_n": 20, "include_over_budget": True,
        "near_stations": [{"station_id": SEVEN_SISTERS_STATION, "max_walk_minutes": 15}], "priorities": [CRIME_3],
        "places": [{"label": "PureGym", "category": "gym", "brand": "PureGym", "mode": "walk", "max_minutes": 10}]}))
    row = next((a for a in rows if a.get("geographyId") == TOTTENHAM_GREEN_WEST), None) or next(
        (a for a in rows if str(a.get("title") or "").startswith("Tottenham Green West")), None)
    expect(row is not None, "Tottenham Green West not listed near Seven Sisters")
    minutes = next((f.get("rawValue") for f in place_factors(row)), None)
    expect(minutes is not None and minutes <= 10, f"{row.get('title')}: PureGym {minutes} min")
    return f"{row.get('title')}: PureGym {minutes} min"


@check("B3-house-intent", "R4-WS2", "family turn 1 (£750k 3-bed house, Liverpool St 40 must): no Homerton South, "
       "Hackney Wick or Lea Bridge, every houseMarketShare >= 1/3, one of Highams Park, Woodford, Chingford, Wanstead "
       "or South Woodford in the top 20; swim turn 1: no Carpenters or Hackney Wick")
def b3_house_intent(c):
    family = areas_of(c.tool("find_areas", FAMILY_1))
    kept = titled(family, ("Homerton South", "Hackney Wick", "Lea Bridge"))
    expect(not kept, f"flat markets kept: {kept[:3]}")
    flats = [(a["name"], share) for a in family
             if (share := number(find(a, "houseMarketShare"))) is None or share < HOUSE_MARKET_MIN_SHARE]
    expect(not flats, f"houseMarketShare under a third or missing: {flats[:3]}")
    leafy = titled(family[:20], ("Highams Park", "Woodford", "Chingford", "Wanstead", "South Woodford"))
    expect(leafy, "none of Highams Park, Woodford, Chingford, Wanstead, South Woodford in the top 20")
    swim = titled(areas_of(c.tool("find_areas", SWIM_1)), ("Carpenters", "Hackney Wick"))
    expect(not swim, f"swim turn 1 kept {swim[:3]}")
    return f"{len(family)} areas, houses a third of sales or more; {leafy[0]}"


@check("M3-within-first", "R4-WS2", "family turn 1 (£750k 3-bed house, Liverpool St 40 must): no stretch row above "
       "a within row")
def m3_within_first(c):
    rows = areas_of(c.tool("find_areas", FAMILY_1))
    last_within = max((i for i, a in enumerate(rows) if budget_band(a) == "within"), default=-1)
    above = [a["name"] for a in rows[:last_within] if budget_band(a) == "stretch"]
    expect(not above, f"stretch above a within row: {above[:3]}")
    return f"{last_within + 1} within first"


@check("B1-clear-fails-out", "R4-WS2", f"tech-dev (KX 25, PureGym walk 12), downsizer (GP and pharmacy walk 15) and "
       f"swim (Aquatics Centre transit 25) musts: no top-10 area at >= {CLEAR_FAIL_RATIO:g}x a must's target; no "
       "Blackhorse Road, Goudhurst or West Chiltington")
def b1_clear_fails_out(c):
    searches = {"tech-dev": (TECH_DEV_1, ("Blackhorse Road",)),
                "downsizer": (DOWNSIZER_1, ("Goudhurst", "West Chiltington")), "swim": (SWIM_1, ())}
    wrong = []
    for persona, (arguments, banned) in searches.items():
        limits = {f"place:{place_slug(p['label'])}": p["max_minutes"] for p in arguments["places"] if p.get("must")}
        rows = areas_of(c.tool("find_areas", arguments))[:10]
        wrong += [f"{persona}: {a['name']} {f['factorId']} {f['rawValue']} min (target {limits[f['factorId']]})"
                  for a in rows for f in place_factors(a) if f.get("factorId") in limits
                  and f.get("rawValue") is not None and f["rawValue"] >= CLEAR_FAIL_RATIO * limits[f["factorId"]]]
        wrong += [f"{persona}: {name} listed" for name in titled(rows, banned)]
    expect(not wrong, f"clear fails listed: {wrong[:4]}")
    return f"{len(searches)} searches, no clear fail in the top 10"


@check("REACH-any-pin", "reach-map", "relocator: a workplace pin with no hub near it, transit 45 must: get_commute has "
       f"basis area-matrix, TfL's recorded {REACH_TFL_MINUTES} is inside its range, and find_areas's top area is "
       f"within {ONE_COMMUTE_SLACK:g} of its get_commute; skipped while the flag is off (--reach fails instead)")
def reach_any_pin(c):
    place = commute_places(c.tool("get_commute", {"area_id": REACH_AREA, "places": [pin("Office", REACH_PIN)]}))[0]
    fact = place.get("fact") or {}
    if fact.get("basis") != "area-matrix" and not getattr(c, "reach", False):
        raise Skip("no area-matrix minutes: CLOSE_KNIT_REACH_MAP looks off")
    expect(fact.get("basis") == "area-matrix", f"basis {fact.get('basis')}, not area-matrix")
    low, high = fact["range"]
    expect(low <= REACH_TFL_MINUTES <= high, f"TfL's {REACH_TFL_MINUTES} is outside the range {low}-{high}")
    borough = find(c.tool("get_area_overview", {"area_id": REACH_AREA}), "borough")
    rows = areas_of(c.tool("find_areas", {"market": "rent", "max_budget": 4000, "bedrooms": 1, "top_n": 20,
                                          "boroughs": [borough], "priorities": [CRIME_3],
                                          "places": [pin("Office", REACH_PIN, "transit", 45, must=True)]}))
    found = next((f.get("rawValue") for f in place_factors(rows[0])), None)  # the top row: REACH_AREA may rank below top_n
    same = commute_places(c.tool("get_commute", {"area_id": rows[0]["geographyId"], "places": [pin("Office", REACH_PIN)]}))[0]
    expect(found is not None and abs(found - same["fact"]["value"]) <= ONE_COMMUTE_SLACK,
           f"find_areas {found}, get_commute {same['fact']['value']}")
    return f"{fact['value']} min, range {low}-{high}, TfL {REACH_TFL_MINUTES}"


@check("L-live-musts", "R4-WS2", "CLOSE_KNIT_LIVE_TFL on: find_areas KX 25 must lists only measured musts at or "
       "under 25 and the answer carries TfL's OS/Geomni line; the Aquatics Centre 30 must list has no Lea Bridge "
       "(TfL 32); skipped while no must is measured (--live fails instead)")
def l_live_musts(c):
    answer = c.tool("find_areas", KX_25)
    rows = areas_of(answer)
    musts = [(a, must_factor(a)) for a in rows]
    measured = [a for a, f in musts if quality(f) == "measured"]
    if not measured and not getattr(c, "live", False):
        raise Skip("no measured must: CLOSE_KNIT_LIVE_TFL looks off")
    wrong = [f"{a['name']} {quality(f)} {f.get('rawValue')}" for a, f in musts
             if quality(f) != "measured" or (f.get("rawValue") or 0) > 25]
    expect(not wrong, f"KX 25 musts not measured or over: {wrong[:4]}")
    # TfL's terms ask for the OS and Geomni statements with the Information (DATA-LICENCES TfL Journey Planner row).
    expect("Geomni" in json.dumps(answer), f"measured minutes without TfL's OS/Geomni attribution ({TFL_OS_LINE!r})")
    lac = areas_of(c.tool("find_areas", LAC_30_MUST))
    lea = [a["name"] for a in lac if a.get("geographyId") == LEA_BRIDGE] + titled(lac, ("Lea Bridge",))
    expect(not lea, f"Lea Bridge listed for the Aquatics Centre within 30: {lea[:2]}")
    return f"{len(measured)} measured musts; {len(lac)} Aquatics Centre areas"


# relocator turn 1 (persona-runs/2026-10-31-r5/relocator-ck.md): rent £2,300, 1 bed, Canary Wharf transit 40 (ranked).
RELOCATOR_1 = {"market": "rent", "max_budget": 2300, "bedrooms": 1, "top_n": 10, "regions": ["london"],
               "priorities": [CRIME_3], "places": [pin("Canary Wharf", CANARY_WHARF, "transit", 40)]}


@check("L-live-soft", "R4-WS2", "CLOSE_KNIT_LIVE_TFL on: find_areas rent £2,300 1-bed, Canary Wharf transit 40 "
       "(ranked): a row's minutes are the TfL fact it shows (rawValue = fact.value when measured), no Sidcup or "
       "Welling in the top 5 (TfL 65 min against a 35-min rail estimate) and no top-5 row measured at 1.5x the 40 "
       "min or more; skipped while nothing is measured")
def l_live_soft(c):
    rows = areas_of(c.tool("find_areas", RELOCATOR_1))
    factors = [(a, next(iter(place_factors(a)), {})) for a in rows]
    measured = [(a, f) for a, f in factors if quality(f) == "measured"]
    if not measured and not getattr(c, "live", False):
        raise Skip("no measured minutes: CLOSE_KNIT_LIVE_TFL looks off")
    split = [f"{a['name']} rawValue {f.get('rawValue')} fact {(f.get('fact') or {}).get('value')}"
             for a, f in measured if number(f.get("rawValue")) != number((f.get("fact") or {}).get("value"))]
    expect(not split, f"scored on one figure, shown another: {split[:3]}")
    far = titled(rows[:5], ("Sidcup", "Welling"))
    expect(not far, f"top 5 holds {far[:2]}")
    slow = [f"{a['name']} {f.get('rawValue')}" for a, f in factors[:5] if quality(f) == "measured"
            and (number(f.get("rawValue")) or 0) >= CLEAR_FAIL_RATIO * 40]
    expect(not slow, f"top 5 measured at {CLEAR_FAIL_RATIO:g}x the 40 min or more: {slow[:3]}")
    return f"{len(measured)} of {len(rows)} measured"


@check("V-labels", "R4-WS2", "find_areas £750k 3-bed house, Liverpool St 40 must: every place factor label gives a "
       "range and 'estimate' (or 'TfL Journey Planner' when measured), every budgetLabel says '(n sales, m months)' "
       "(a ballpark 'about £X-£Y, estimate'), and the crime factor carries a police.uk verifyUrl")
def v_labels(c):
    rows = areas_of(c.tool("find_areas", LS_40_HOUSE))
    wrong = []
    for row in rows:
        for factor in place_factors(row):
            label = str(factor.get("label") or "")
            if quality(factor) == "measured":
                ok = "TfL Journey Planner" in label
            elif factor.get("rawValue") is None or quality(factor) == "unknown":
                continue
            else:
                ok = bool(RANGE_LABEL.search(label)) and "estimate" in label
            if not ok:
                wrong.append(f"{row['name']} {factor.get('factorId')} label {label!r}")
        budget_label = str(row.get("budgetLabel") or "")
        if row.get("estimatedPrice") is not None:
            pattern = (r"about £[\d,]+\s*[-–]\s*£[\d,]+, estimate" if row.get("priceBasis") == "ballpark-ppm"
                       else r"\(\d[\d,]* sales, \d+ months\)")
            if not re.search(pattern, budget_label):
                wrong.append(f"{row['name']} budgetLabel {budget_label!r}")
        crime = crime_factor(row)
        if crime is not None and not str(verify_url(crime) or "").startswith(POLICE_API):
            wrong.append(f"{row['name']} crime verifyUrl {verify_url(crime)}")
    expect(not wrong, f"labels: {wrong[:4]}")
    return f"{len(rows)} areas labelled"


@check("m8-borough-names", "R4-WS2", "find_areas(boroughs ['Waltham Forest']): accepted, every area in Waltham Forest")
def m8_borough_names(c):
    rows = areas_of(c.tool("find_areas", {"max_budget": 650000, "bedrooms": 2, "boroughs": ["Waltham Forest"],
                                          "priorities": [CRIME_3]}))
    outside = [(a["name"], a.get("borough")) for a in rows if a.get("borough") != "Waltham Forest"]
    expect(not outside, f"outside Waltham Forest: {outside[:3]}")
    return f"{len(rows)} areas in Waltham Forest"


@check("V-verify-urls", "R4-WS3", "find_areas £750k 3-bed house, Liverpool St 40 must, top 3: the commute (TfL API), "
       "price (Land Registry PPD) and crime (police.uk) verifyUrls, plus the first area's overview crime and nearest "
       "school (Ofsted), each answer HTTP 200 and read as their source (one GET each, no team header)")
def v_verify_urls(c):
    rows = areas_of(c.tool("find_areas", LS_40_HOUSE))[:3]
    links = []  # (what, url, wanted host, URN)
    for row in rows:
        links += [(f"{row['name']} commute", verify_url(must_factor(row)), TFL_API, None),
                  (f"{row['name']} price", verify_url(row.get("priceFact")), PPD_API, None),
                  (f"{row['name']} crime", verify_url(crime_factor(row)), POLICE_API, None)]
    overview = c.tool("get_area_overview", {"area_id": rows[0]["geographyId"]}).get("value") or {}
    school = next(iter((overview.get("schools") or {}).get("nearest") or []), {})
    links += [(f"{rows[0]['name']} overview crime", verify_url(overview.get("crime")), POLICE_API, None),
              (f"{rows[0]['name']} school {school.get('urn')}", verify_url(school), "https://" + OFSTED_HOST,
               str(school.get("urn") or ""))]
    wrong = [f"{what}: {url}" for what, url, host, _ in links if not str(url or "").startswith(host)]
    expect(not wrong, f"verifyUrl not on its primary source: {wrong[:4]}")
    broken = [f"{what}: {problem} ({url[:90]})" for what, url, _, urn in links
              if (problem := verify_page(url, urn))]
    expect(not broken, f"verifyUrls that do not open: {broken[:4]}")
    return f"{len(links)} links open"


@check("M2-highams-park", "R4-WS3", f"get_commute(Highams Park East, Liverpool St): a modelled range reaches "
       f"{HIGHAMS_PARK_JP[0]}-{HIGHAMS_PARK_JP[1]} on both sides (TfL at 08:30), or a measured minute inside it +- 2")
def m2_highams_park(c):
    place = commute_places(c.tool("get_commute", {"area_id": HIGHAMS_PARK_EAST,
                                                  "places": [pin("Liverpool St", LIVERPOOL_ST)]}))[0]
    minutes, span = commute_answer(place)
    low, high = HIGHAMS_PARK_JP
    if quality(place) == "measured":
        expect(minutes is not None and low - 2 <= minutes <= high + 2, f"measured {minutes} min, TfL {low}-{high}")
        return f"measured {minutes} min"
    expect(None not in span[:2] and span[0] <= low and span[1] >= high, f"range {span} misses TfL {low}-{high}")
    return f"range {span}"


# --- WS3: guidance and small tools ------------------------------------------------------------------------------

@check("m9-rate-previous", "WS3", "rate_previous with callId 'abc': ratePrevious not-stored")
def m9_rate(c):
    _, error, raw = c.call("search_places", {"q": "Walthamstow", "rate_previous": {"call_id": "abc", "rating": 3}})
    expect(error is None, f"search_places failed: {(error or '')[:200]}")
    stored = find(raw, "ratePrevious")
    expect(stored == "not-stored", f"ratePrevious {stored}")
    return f"ratePrevious {stored}"


@check("m15-rank-schools-metres", "WS3", "rank_schools(area_id=LSOA): every row has metres")
def m15_rank_schools(c):
    rows = find(c.tool("rank_schools", {"area_id": WALTHAMSTOW, "pool": "council", "council": "Waltham Forest",
                                        "phase": "primary", "criteria": [{"measure": "ks2-rwm-expected"}],
                                        "limit": 10}), "schools") or []
    expect(rows, "no schools")
    missing = [row.get("name") for row in rows if row.get("metres") is None]
    expect(not missing, f"no metres: {missing[:3]}")
    return f"{len(rows)} schools"


@check("guidance-instructions", "WS3", "MCP initialize instructions mention regions and rank")
def guidance_instructions(c):
    missing = [word for word in ("regions", "rank") if word not in c.instructions]
    expect(not missing, f"instructions lack {missing}")
    return f"{len(c.instructions)} chars"


@check("guidance-skill-stale-phrases", "WS3", "find-a-home skill has neither stale phrase, and carries round 4's "
       "division of labour and house-with-a-garden line")
def guidance_skill(_c):
    files = sorted(SKILL.rglob("*.md"))
    expect(files, f"no skill files under {SKILL}")
    hits = [(path.name, phrase) for path in files for phrase in STALE_PHRASES if phrase in path.read_text().lower()]
    expect(not hits, f"stale: {hits}")
    text = "\n".join(path.read_text() for path in files)
    missing = [phrase for phrase in SKILL_PHRASES if phrase not in text]
    expect(not missing, f"skill lacks {missing}")
    return f"{len(files)} files clean"


# --- the data API (docs/architecture/mcp-data-api.md §13, W3): describe_data, get, query, get_places -------------

DA_LIMIT = 15  # seconds: a cold call (§13); a warm burst's p95 is DA_WARM_P95
DA_WARM_P95 = 3.0
WALTHAMSTOW_LAD = "uk:lad:E09000031"


def nbytes(value):
    """An answer's size as the §10 budgets measure it: compact JSON."""
    return len(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode())


def data_error(c, name, arguments):
    """A data tool's error answer: its text is the compact JSON {"error", ...} (mcp-data-api.md §2)."""
    structured, error, _ = c.call(name, arguments)
    expect(error is not None, f"{name} answered instead of the error: {json.dumps(structured)[:200]}")
    try:
        return json.loads(error)
    except ValueError as failed:
        raise Fail(f"{name} error is not compact JSON: {error[:200]}") from failed


def items_of(answer):
    return (answer or {}).get("value", {}).get("items") or []


def rest_get(c, path):
    """A site API read with the team header (our traffic); a login wall is a SKIP, not a FAIL."""
    request = urllib.request.Request(f"{c.base}{path}", headers={"accept": "application/json",
                                                                 "x-close-knit-team": "1"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        if error.code in (401, 403):
            raise Skip(f"{path} needs a login here ({error.code})") from error
        raise


@check("DA-describe", "DA-W3", "describe_data() is the one-screen map: themes with counts, Census and places in one "
       "line each, the tools; at most 4 KB", limit=DA_LIMIT)
def da_describe(c):
    answer = c.tool("describe_data", {})
    value = answer.get("value") or {}
    expect(answer.get("schemaVersion") == "tool-describe-data.v1", f"schemaVersion {answer.get('schemaVersion')}")
    expect(value.get("themes") and value.get("census") and value.get("places"), f"value keys {sorted(value)}")
    expect({"get", "query", "get_places"} <= set(value.get("tools") or {}), f"tools {value.get('tools')}")
    expect(nbytes(answer) <= 4096, f"{nbytes(answer)} bytes > 4096")
    return f"{len(value['themes'])} themes, {nbytes(answer)} B"


@check("DA-get-parity", "DA-W3", "get safety.rate equals /api/v1/areas/{id}/safety's rate (one number)",
       limit=DA_LIMIT)
def da_get_parity(c):
    item = items_of(c.tool("get", {"ids": [WALTHAMSTOW], "select": ["safety.rate"]}))[0]
    site = rest_get(c, f"/api/v1/areas/{WALTHAMSTOW}/safety")
    expect((item.get("safety") or {}).get("rate") == site.get("rate"),
           f"get {item.get('safety')} vs site rate {site.get('rate')}")
    return f"rate {site.get('rate')}"


@check("DA-get-select", "DA-W3", "get with select answers those paths only, ids with names, nav ≤ 3 each; summary "
       "≤ 8 KB", limit=DA_LIMIT)
def da_get_select(c):
    item = items_of(c.tool("get", {"ids": [WALTHAMSTOW], "select": ["safety.rate", "layers.crime"]}))[0]
    expect(item.get("id") == WALTHAMSTOW and item.get("name"), f"item {item.get('id')} {item.get('name')}")
    expect("safety" in item and "layers" in item and "summary" not in item, f"keys {sorted(item)}")
    expect(all(len(rows) <= 3 for rows in (item.get("nav") or {}).values()), f"nav {item.get('nav')}")
    summary = c.tool("get", {"ids": [WALTHAMSTOW]})
    expect(nbytes(summary) <= 8192, f"summary {nbytes(summary)} bytes > 8192")
    return f"summary {nbytes(summary)} B"


@check("DA-compare", "DA-W3", "get with 2 ids adds the compare view (rows with each id's value and a leader); "
       "≤ 30 KB; related ≤ 3 facts, never commands", limit=DA_LIMIT)
def da_compare(c):
    answer = c.tool("get", {"ids": [WALTHAMSTOW, LLOYD_PARK], "select": ["layers.crime", "safety.rate"]})
    expect(answer.get("value", {}).get("compare"), "no compare view")
    expect(nbytes(answer) <= 30720, f"{nbytes(answer)} bytes > 30720")
    related = answer.get("related") or []
    expect(len(related) <= 3 and all(set(row) == {"key", "id", "fact"} for row in related), f"related {related}")
    return f"{len(related)} related, {nbytes(answer)} B"


@check("DA-unknown-path", "DA-W3", "an unknown select path, a bad id and an unknown school are errors that teach the "
       "next call (didYouMean, hint)", limit=DA_LIMIT)
def da_unknown_path(c):
    unknown = data_error(c, "get", {"ids": [WALTHAMSTOW], "select": ["safety.rates"]})
    expect(unknown.get("error") == "unknown-field" and unknown.get("didYouMean"), f"unknown path {unknown}")
    bad = data_error(c, "get", {"ids": ["nonsense"]})
    expect(bad.get("error") == "bad-id" and "uk:lsoa:" in (bad.get("hint") or ""), f"bad id {bad}")
    missing = data_error(c, "get", {"ids": ["school:999999"]})
    expect(missing.get("error") == "not-found" and "search_places" in (missing.get("hint") or ""), f"{missing}")
    return f"didYouMean {unknown['didYouMean'][:2]}"


@check("DA-wrong-call", "DA-W3", "a wrong call answers the wrong name, the tool's fields, where to find values and a "
       "valid example, as JSON", limit=DA_LIMIT)
def da_wrong_call(c):
    body = data_error(c, "get_rent_levels", {"area_id": "nonsense"})
    expect(body.get("error") == "invalid-arguments", f"not the teaching shape: {body}")
    expect(body["problems"][0].get("didYouMean") == "area_ids", f"no pointer to area_ids: {body['problems']}")
    expect(body["fields"]["area_ids"].get("findWith") and body.get("example"), f"nothing to go on: {body}")
    return f"{nbytes(body)} B"


@check("DA-coverage", "DA-W3", "query with a London-only metric (air-no2) at England scope is the coverage error "
       "with a hint", limit=DA_LIMIT)
def da_coverage(c):
    error = data_error(c, "query", {"level": "lad", "scope": "england", "filters": [{"metric": "air-no2", "min": 0}]})
    expect(error.get("error") == "coverage" and error.get("hint"), f"{error}")
    return error.get("coverage") or ""


@check("DA-query-lad", "DA-W3", "query England LADs with gigabit ≥ 90%, by price: rows with names, a page, a CSV "
       "link; ≤ 12 KB", limit=DA_LIMIT)
def da_query_lad(c):
    answer = c.tool("query", {"level": "lad", "scope": "england",
                              "filters": [{"metric": "broadband-gigabit", "min": 90}],
                              "sort": {"metric": "price-per-square-metre", "dir": "asc"}})
    rows = items_of(answer)
    expect(rows and all(row.get("id", "").startswith("uk:lad:") and row.get("name") for row in rows), f"{rows[:2]}")
    expect(answer.get("page") and answer.get("download"), f"page {answer.get('page')} download {answer.get('download')}")
    expect(nbytes(answer) <= 12288, f"{nbytes(answer)} bytes > 12288")
    return f"{answer.get('total')} councils, first {rows[0]['name']}"


NORTHUMBERLAND = "uk:lad:E06000057"
OFCOM_NORTHUMBERLAND_RESIDENTIAL = 83.9  # Ofcom Connected Nations spring 2026, local authority residential file


@check("AG-council-gigabit", "ACC-aggregates", "x1 green-explorer: query(level lad, Northumberland, gigabit) is "
       "Ofcom's local-authority figure (83.9 % of residential premises, ±0.3), not the median of LSOAs (94.8 %); "
       "the row and defs say the method", limit=DA_LIMIT)
def ag_council_gigabit(c):
    answer = c.tool("query", {"level": "lad", "scope": NORTHUMBERLAND, "fields": ["broadband-gigabit"]})
    rows = items_of(answer)
    expect(rows, "no row")
    value = number(rows[0].get("f", {}).get("broadband-gigabit", [None])[0])
    expect(value is not None and abs(value - OFCOM_NORTHUMBERLAND_RESIDENTIAL) <= 0.3,
           f"gigabit {value}, Ofcom {OFCOM_NORTHUMBERLAND_RESIDENTIAL}")
    method = (rows[0].get("method") or {}).get("broadband-gigabit") or ""
    expect(method.startswith(("official", "weighted mean of")), f"row method {method!r}")
    expect("premises" in ((answer.get("defs") or {}).get("broadband-gigabit") or {}).get("method", ""),
           f"defs {answer.get('defs')}")
    return f"{value} % ({method})"


@check("AG-region-hpi", "ACC-aggregates", "x1 price-analyst: query(level rgn, London, hpi-change-5y) is the official "
       "regional UK HPI, the same number get gives as hpi regionChange 5y (not the median of boroughs), method "
       "official", limit=DA_LIMIT)
def ag_region_hpi(c):
    answer = c.tool("query", {"level": "rgn", "scope": "uk:rgn:E12000007", "fields": ["hpi-change-5y"]})
    rows = items_of(answer)
    expect(rows, "no row")
    value = number(rows[0].get("f", {}).get("hpi-change-5y", [None])[0])
    method = (rows[0].get("method") or {}).get("hpi-change-5y") or ""
    expect(method.startswith("official"), f"method {method!r}")
    hpi = (items_of(c.tool("get", {"ids": ["uk:lad:E09000012"],
                                   "select": ["hpi.types.regionChange.5y", "hpi.types.type"]})) or [{}])[0].get("hpi", {})
    official = {kind["type"]: change["regionChange.5y"]
                for kind, change in zip(hpi.get("types.type") or [], hpi.get("types.regionChange.5y") or [])}.get("all")
    expect(official is not None and value is not None and abs(value - official) < 0.05,
           f"query {value}, get regionChange.5y {official}")
    return f"London {value} % ({method})"


WESTMINSTER_LAD = "uk:lad:E09000033"
WESTMINSTER_CRIME = 346.1  # police.uk street crimes over the latest 12 months (72,687) per 1,000 of its ~210,000 residents


@check("AG-council-crime", "ACC-aggregates", "review of ACC-aggregates: query(level lad, Westminster, crime) is the "
       "council's crimes per 1,000 residents (346.1, ±10 % as months roll), not its LSOAs weighted by dwellings (460.6) "
       "nor their median (107.5); the method (or, for the LAD's own stored row, defs.measures) says residents",
       limit=DA_LIMIT)
def ag_council_crime(c):
    answer = c.tool("query", {"level": "lad", "scope": WESTMINSTER_LAD, "fields": ["crime"]})
    rows = items_of(answer)
    expect(rows, "no row")
    value = number(rows[0].get("f", {}).get("crime", [None])[0])
    expect(value is not None and abs(value - WESTMINSTER_CRIME) <= 0.1 * WESTMINSTER_CRIME,
           f"crime {value}, Westminster's own {WESTMINSTER_CRIME}")
    # A group row says how it was made in items[].method; crime holds its own LAD rows (X1-leeds-own-rate), which
    # are not a group, so their basis is in defs.measures.
    defs = (answer.get("defs") or {}).get("crime") or {}
    method = ((rows[0].get("method") or {}).get("crime")
              or (defs.get("measures") if defs.get("level") == "lad" else None) or "")
    expect("residents" in method, f"method {method!r}")
    return f"{value} per 1,000 ({method})"


@check("DA-query-school", "DA-W3", "query kind school ranks schools with names and urls", limit=DA_LIMIT)
def da_query_school(c):
    rows = items_of(c.tool("query", {"kind": "school", "scope": WALTHAMSTOW_LAD,
                                     "filters": [{"phase": "primary"}]}))
    expect(rows and all(str(row.get("id", "")).startswith("school:") and row.get("name") for row in rows), f"{rows[:2]}")
    return f"{len(rows)} schools"


@check("DA-places", "DA-W3", "get_places PureGym near E17: brand rows with metres and walk minutes, ODbL; ≤ 6 KB",
       limit=DA_LIMIT)
def da_places(c):
    answer = c.tool("get_places", {"near": WALTHAMSTOW, "category": "gym", "brand": "PureGym", "radius_m": 3000})
    rows = items_of(answer)
    expect(rows and all("puregym" in (row.get("brand") or row.get("name") or "").lower() for row in rows), f"{rows[:2]}")
    expect("ODbL" in json.dumps(answer), "no ODbL attribution")
    expect(nbytes(answer) <= 6144, f"{nbytes(answer)} bytes > 6144")
    return f"{len(rows)} PureGyms, nearest {rows[0].get('line_m')} m straight, {rows[0].get('walk_min')} min walk"


EUSTON_NW1 = {"lat": 51.52723, "lon": -0.14309}  # tech-dev r5's point
BANBURY_DOWNSIZER = "uk:lsoa:E01028444"


@check("PL-walk-streets", "R5-PL", "get_places PureGym near Euston NW1: no bare m; every row says how its walk was made; "
       "the nearest (145 Tottenham Court Road) walked along streets, longer than its straight line", limit=DA_LIMIT)
def pl_walk_streets(c):
    rows = items_of(c.tool("get_places", {"near": EUSTON_NW1, "brand": "PureGym", "radius_m": 1500}))
    expect(rows, "no PureGym near Euston")
    bare = [row for row in rows if "m" in row or row.get("walk") not in ("streets", "straight-line")]
    expect(not bare, f"a distance without its basis: {bare[:2]}")
    first = rows[0]
    expect(first["walk"] == "streets" and first["walk_m"] > first["line_m"],
           f"nearest {first.get('name')}: {first.get('walk')} {first.get('walk_m')} m vs {first.get('line_m')} m")
    return f"{first['name']}: {first['line_m']} m straight, {first['walk_m']} m / {first['walk_min']} min on streets"


@check("PL-gp-closed", "R5-PL", "get_places doctors near Banbury (downsizer E01028444): Hardwick Surgery, closed (NHS ODS "
       "branch K84028001 inactive), is never listed", limit=DA_LIMIT)
def pl_gp_closed(c):
    rows = items_of(c.tool("get_places", {"near": BANBURY_DOWNSIZER, "category": "doctors", "radius_m": 3000,
                                          "page_size": 50}))
    closed = [row for row in rows if "hardwick surgery" in (row.get("name") or "").lower()]
    expect(not closed, f"closed surgery listed: {closed[:1]}")
    return f"{len(rows)} doctors, nearest {rows[0]['name'] if rows else None}"


@check("DA-alias", "DA-W3", "an old tool (get_area_metric) still answers, with moved pointing to get", limit=DA_LIMIT)
def da_alias(c):
    answer = c.tool("get_area_metric", {"area_id": WALTHAMSTOW, "metric_id": "crime"})
    moved = answer.get("moved") or {}
    expect((moved.get("to") or {}).get("tool") == "get" and moved.get("until"), f"moved {moved}")
    expect(answer.get("value") is not None, "no data before the sunset")
    return f"until {moved['until']}"


DA_BURSTS = {"describe_data": {}, "get": {"ids": [WALTHAMSTOW], "select": ["safety.rate"]},
             "query": {"level": "lad", "scope": "london", "sort": {"metric": "crime"}},
             "get_places": {"near": WALTHAMSTOW, "category": "cafe"}}


@check("DA-p95", "DA-W3", f"a burst of 10 uncached calls per data tool: p95 under {DA_WARM_P95:.0f} s warm",
       golden=True)
def da_p95(c):
    slow = []
    for name, arguments in DA_BURSTS.items():
        seconds = []
        for n in range(10):  # page varies the call, so no cache in front of the tool answers it
            started, waited = time.monotonic(), getattr(c, "waited", 0.0)
            c.rpc("tools/call", {"name": name, "arguments": dict(arguments, **({"page": n + 1} if name in (
                "query", "get_places", "describe_data") else {}))})
            seconds.append(time.monotonic() - started - (getattr(c, "waited", 0.0) - waited))
        p95 = sorted(seconds)[math.ceil(0.95 * len(seconds)) - 1]
        if p95 >= DA_WARM_P95:
            slow.append(f"{name} {p95:.1f} s")
    expect(not slow, f"p95 over {DA_WARM_P95} s: {slow}")
    return "every tool under the warm p95"


# --- L1: find_areas big to small (docs/architecture/find-areas-levels.md section 11) ------------------------------

# The worked example's family (section 14): a 3-bed house in London, Liverpool St within 40 min by transit (must).
LV_FAMILY = {"max_budget": 750000, "bedrooms": 3, "property_type": "house", "regions": ["london"],
             "places": [pin("Liverpool St", LIVERPOOL_ST, "transit", 40, must=True)], "priorities": [CRIME_3]}
# Safety and a station, the top 20: standouts come from the first 2 × top_n areas of the one order.
LV_STANDOUT = {"max_budget": 600000, "bedrooms": 2, "top_n": 20, "regions": ["london"],
               "priorities": [{"factor": "crime", "importance": 4}, {"factor": "station-access", "importance": 3}]}
LV_ADDED_KEYS = ("segment", "detail", "factScope", "factOrder", "defs", "levels", "standouts", "nearby", "levelsBasis")
LV_ADDED_LIMIT = 12000  # bytes the levels add, compact JSON (section 6)


def level_lists(value):
    lists = [level for level in value.get("levels") or [] if level.get("items") is not None]
    expect(lists, "no levels")
    return lists


@check("LV-levels-london", "L1", "find_areas family in London: levels[0] is boroughs (lad), <= 5 items per list, "
       "fits <= total, every f key in defs")
def lv_levels_london(c):
    value = c.tool("find_areas", LV_FAMILY)["value"]
    lists = level_lists(value)
    expect(lists[0]["level"] == "lad", f"levels[0] is {lists[0]['level']}, not lad")
    defs = value.get("defs") or {}
    items = [item for level in lists for item in level["items"]] + list(value.get("standouts") or [])
    for level in lists:
        expect(len(level["items"]) <= 5, f"{level['level']} lists {len(level['items'])} items")
    over = [item["name"] for item in items if item.get("fits") is not None and item["fits"] > item["total"]]
    expect(not over, f"fits > total in {over[:3]}")
    undefined = sorted({key for item in items + list(value.get("areas") or []) for key in item.get("f") or {}
                        if key not in defs})
    expect(not undefined, f"f keys not in defs: {undefined[:5]}")
    return f"{[level['level'] for level in lists]}; first {lists[0]['items'][0]['name'] if lists[0]['items'] else '-'}"


@check("LV-standout", "L1", "find_areas crime + station, top 20 in London: a standout outside the listed boroughs "
       "(its lad not in levels[0]) with areaRank <= 2 x top_n")
def lv_standout(c):
    value = c.tool("find_areas", LV_STANDOUT)["value"]
    listed = {item["name"] for item in level_lists(value)[0]["items"]}
    standouts = value.get("standouts") or []
    expect(standouts, "no standout")
    inside = [item["name"] for item in standouts if item.get("lad") in listed]
    expect(not inside, f"standouts inside a listed group: {inside}")
    late = [item["name"] for item in standouts if item.get("areaRank", 0) > 2 * LV_STANDOUT["top_n"]]
    expect(not late, f"standouts past 2 x top_n: {late}")
    return f"{standouts[0]['name']} in {standouts[0]['lad']} (group {standouts[0].get('groupRank')})"


@check("LV-size", "L1", f"find_areas family: the levels add <= {LV_ADDED_LIMIT} bytes as compact JSON; the text "
       "block and structuredContent sizes are reported")
def lv_size(c):
    structured, error, raw = c.call("find_areas", LV_FAMILY)
    expect(error is None, f"find_areas failed: {(error or '')[:300]}")
    value = structured["value"]
    added = len(json.dumps([{key: value.get(key) for key in LV_ADDED_KEYS},
                            [area.get("f") for area in value.get("areas") or []]],
                           separators=(",", ":"), ensure_ascii=False).encode())
    text = sum(len(block.get("text", "").encode()) for block in (raw or {}).get("content") or [])
    whole = len(json.dumps(structured).encode())
    expect(added <= LV_ADDED_LIMIT, f"the levels add {added} bytes, over {LV_ADDED_LIMIT}")
    return f"added {added} B; text block {text} B; structuredContent {whole} B (json.dumps)"


@check("LV-time", "L1", "cold find_areas family with levels < 15 s", cold=True, limit=15)
def lv_time(c):
    value = c.tool("find_areas", {**LV_FAMILY, "max_budget": 760000})["value"]
    return f"{len(level_lists(value))} lists, {len(value.get('areas') or [])} areas"


@check("LV-near-names", "L1", "find_areas family: >= 3 of 5 neighbourhoods carry near (a station name)")
def lv_near_names(c):
    value = c.tool("find_areas", LV_FAMILY)["value"]
    hoods = next((level["items"] for level in level_lists(value) if level["level"] == "msoa"), [])
    named = sum(1 for item in hoods if item.get("near"))
    expect(named >= min(3, len(hoods)) and hoods, f"{named} of {len(hoods)} neighbourhoods carry near")
    return f"{named} of {len(hoods)} carry near"


# --- R5 verify: the three confidently wrong figures get gave listing-check (persona-runs/2026-10-31-r5) ---------

E17_4PP_LSOA = "uk:lsoa:E01004460"   # Lloyd Park, E17 4PP's LSOA: under Article 4 directions A4D768-770
PECKHAM_RYE = "uk:lsoa:E01004063"    # SE15 4QY's LSOA
SE15_4QY = "pc:SE15 4QY"
PLANNING_ENTITY = "https://www.planning.data.gov.uk/entity/"
# Ofsted's newest inspections (ungraded visits) after the standing grade: The Winns and The Belham.
LATEST_VISITS = {"The Winns Primary School": "2023-01-25", "The Belham Primary School": "2024-06-11"}


@check("R5-article4-other", "R5-verify", "get(E17 4PP's LSOA, sections home): the Article 4 directions on change of "
       "use (A4D768-770, 100% of the area) are there with planning.data verifyUrls, never read as no Article 4")
def r5_article4_other(c):
    home = (items_of(c.tool("get", {"ids": [E17_4PP_LSOA], "sections": ["home"]})) or [{}])[0].get("home") or {}
    count = home.get("extend.otherArticle4.count")
    expect(count is not None and count >= 3, f"other Article 4 directions {count!r} (planning.data has A4D768-770)")
    links = [row.get("verifyUrl") for row in home.get("extend.otherArticle4.directions") or []]
    expect(links and all(str(url).startswith(PLANNING_ENTITY) for url in links), f"direction links {links[:3]}")
    return f"{count} other directions on {home.get('extend.otherArticle4.share')}"


@check("R5-homes-total", "R5-verify", "get(pc:SE15 4QY, sections homes): the cut list of homes says its total, the "
       "same as the summary's homes (31), never 3 homes")
def r5_homes_total(c):
    summary = (items_of(c.tool("get", {"ids": [SE15_4QY]})) or [{}])[0].get("summary", {}).get("facts", {})
    homes = (items_of(c.tool("get", {"ids": [SE15_4QY], "sections": ["homes"]})) or [{}])[0].get("homes") or {}
    shown, total = len(homes.get("homes") or []), homes.get("homes.total", len(homes.get("homes") or []))
    expect(total == summary.get("homes"), f"{shown} homes shown, total {total}, summary {summary.get('homes')}")
    return f"{shown} shown of {total}"


@check("R5-ofsted-latest-visit", "R5-verify", "get(E17 4PP and SE15 4QY LSOAs, sections schools, full): The Winns and "
       "The Belham carry their newest Ofsted visit (2023-01-25, 2024-06-11) and an Ofsted verifyUrl")
def r5_ofsted_latest_visit(c):
    answer = c.tool("get", {"ids": [E17_4PP_LSOA, PECKHAM_RYE], "sections": ["schools"], "detail": "full"})
    rows = {row.get("name"): row for item in items_of(answer)
            for row in (item.get("schools") or {}).get("schools") or []}
    wrong = [f"{name}: {(rows.get(name) or {}).get('standingInspection.latestVisitDate')} "
             f"{(rows.get(name) or {}).get('verifyUrl')}" for name, visit in LATEST_VISITS.items()
             if (rows.get(name) or {}).get("standingInspection.latestVisitDate") != visit
             or OFSTED_HOST not in str((rows.get(name) or {}).get("verifyUrl"))]
    expect(not wrong, f"latest visits: {wrong}")
    return ", ".join(f"{name} {visit}" for name, visit in LATEST_VISITS.items())


# --- metrics: the metric asked, not a nearby one (persona-runs/2026-10-31-x1 and r5) ------------------------------
# x1 crime-explorer: no per-type metric, Leeds read as the median of its LSOAs (83.5; its own rate 113.4), no
# England figure, "BTP is not on police.uk". green-explorer: a city park as countryside. city-ranker: "best value"
# for renters as £/m². Migration 148 and deploy/tools/etl_green_rural.py load the fixes (PR prodSteps).
LEEDS = "uk:lad:E08000035"
YORKSHIRE = "uk:rgn:E12000003"


def fact(row, key):
    value = ((row or {}).get("f") or {}).get(key)
    return value[0] if isinstance(value, list) and value else None


@check("X1-crime-type-lad", "X1-metrics", "query Leeds at level lad for crime-theft-from-the-person: Leeds's own rate, "
       "level lad, England in defs.refs, defs.not names British Transport Police", limit=DA_LIMIT)
def x1_crime_type_lad(c):
    answer = c.tool("query", {"level": "lad", "scope": LEEDS, "fields": ["crime-theft-from-the-person"]})
    rows, defs = items_of(answer), (answer.get("defs") or {}).get("crime-theft-from-the-person") or {}
    expect(rows and number(fact(rows[0], "crime-theft-from-the-person")) is not None, f"rows {rows[:1]}")
    expect(defs.get("level") == "lad", f"level {defs.get('level')} (a median of LSOAs, not Leeds's own rate)")
    expect(number((defs.get("refs") or {}).get("England")) is not None, f"refs {defs.get('refs')}")
    expect("British Transport Police" in (defs.get("not") or ""), f"not {defs.get('not')}")
    return f"Leeds {fact(rows[0], 'crime-theft-from-the-person')}, England {defs['refs']['England']}"


@check("X1-leeds-own-rate", "X1-metrics", "query(level lad, Leeds, crime) reads the LAD's own row, equal to "
       "get(Leeds, layers.crime), not the median of its LSOAs", limit=DA_LIMIT)
def x1_leeds_own_rate(c):
    answer = c.tool("query", {"level": "lad", "scope": LEEDS, "fields": ["crime"]})
    rows = items_of(answer)
    expect((answer.get("defs") or {}).get("crime", {}).get("level") == "lad", f"defs {answer.get('defs')}")
    item = items_of(c.tool("get", {"ids": [LEEDS], "select": ["layers.crime"]}))[0]
    stored = number(fact({"f": item.get("layers")}, "crime"))
    value = number(fact(rows[0], "crime")) if rows else None
    expect(value is not None and stored is not None and abs(value - stored) <= 1, f"query {value} vs get {stored}")
    return f"Leeds crime {value} (get {stored})"


@check("X1-crime-types-listed", "X1-metrics", "describe_data(theme crime) lists every police.uk category as "
       "crime-<category>, each with measures and not", limit=DA_LIMIT)
def x1_crime_types(c):
    metrics = (c.tool("describe_data", {"theme": "crime"}).get("value") or {}).get("metrics") or []
    types = [row for row in metrics if row.get("id", "").startswith("crime-")]
    expect(len(types) >= 13, f"{len(types)} crime-<category> metrics: {[row.get('id') for row in types]}")
    bare = [row["id"] for row in metrics if not (row.get("measures") and row.get("not"))]
    expect(not bare, f"no measures/not: {bare}")
    return f"{len(types)} categories"


@check("X1-green-countryside", "X1-metrics", "describe_data finds green-share and rural-share; Yorkshire's 3 most "
       "rural LADs by rural-share are above England's share (defs.refs), none a metropolitan district, each with a "
       "green-share", limit=DA_LIMIT)
def x1_green(c):
    found = {row.get("id") for row in (c.tool("describe_data", {"query": "green rural countryside"})
                                       .get("value") or {}).get("metrics") or []}
    expect({"green-share", "rural-share"} <= found, f"describe_data(query) found {sorted(found)}")
    answer = c.tool("query", {"level": "lad", "scope": YORKSHIRE, "fields": ["rural-share", "green-share"],
                              "sort": {"metric": "rural-share", "dir": "desc"}})
    rows, england = items_of(answer), number(((answer.get("defs") or {}).get("rural-share", {}).get("refs") or {})
                                             .get("England"))
    expect(len(rows) >= 3 and england is not None, f"{len(rows)} rows, England {england}")
    weak = [row.get("name") for row in rows[:3] if (number(fact(row, "rural-share")) or 0) <= england
            or row.get("id", "").startswith("uk:lad:E08") or number(fact(row, "green-share")) is None]
    expect(not weak, f"top rows not rural or without green-share: {weak}")
    return ", ".join(f"{row.get('name')} {fact(row, 'rural-share')}%" for row in rows[:3])


@check("X1-renter-value", "X1-metrics", "gross-yield per LAD answers at level lad with values 2-15 %; its defs.not "
       "points renters to typical-rent; price-per-square-metre's not says it is not rent", limit=DA_LIMIT)
def x1_yield(c):
    answer = c.tool("query", {"level": "lad", "scope": YORKSHIRE, "fields": ["gross-yield"],
                              "sort": {"metric": "gross-yield", "dir": "desc"}})
    values = [number(fact(row, "gross-yield")) for row in items_of(answer)]
    expect(values and all(v is not None and 2 <= v <= 15 for v in values), f"yields {values}")
    defs = (answer.get("defs") or {}).get("gross-yield") or {}
    expect(defs.get("level") == "lad" and "typical-rent" in (defs.get("not") or ""), f"defs {defs}")
    ppm = [row for row in (c.tool("describe_data", {"query": "price per square metre"}).get("value") or {})
           .get("metrics") or [] if row.get("id") == "price-per-square-metre"]
    expect(ppm and "not rent" in (ppm[0].get("not") or ""), f"price-per-square-metre {ppm[:1]}")
    return f"{len(values)} LADs, top {values[0]} %"


# --- F: freshness (persona-runs/2026-10-31-x1 COMPARISON.md: HPI July answered with August out, KS4 2024/25
# called the latest with 2025/26 published). The publisher's newest period comes from deploy/tools/freshness.py.

def publisher_latest(key):
    sys.path.insert(0, str(ROOT / "deploy" / "tools"))
    import freshness

    try:
        return freshness.BY_KEY[key].publisher(freshness.fetch, None).label
    except Exception as error:  # noqa: BLE001 - an unreadable publisher is not our failure
        raise Skip(f"{key} publisher not read: {type(error).__name__}: {error}")


@check("F-hpi-latest", "X1-fresh", "x1 price-analyst: get(Kensington and Chelsea, select hpi) answers the publisher's "
       "newest UK HPI month (HM Land Registry full file)")
def f_hpi_latest(c):
    latest = publisher_latest("hpi")
    items = c.tool("get", {"ids": ["uk:lad:E09000020"], "select": ["hpi"]})["value"]["items"]
    ours = (items[0].get("hpi") or {}).get("latest") if items else None
    expect(ours == latest, f"HPI {ours} in the tools, {latest} published")
    return f"HPI {ours}"


@check("F-ks4-latest", "X1-fresh", "x1 school-explorer: rank_schools(Leeds secondaries, ks4-attainment8) ranks on DfE's "
       "newest school-level KS4 year")
def f_ks4_latest(c):
    latest = publisher_latest("ks4")
    value = c.tool("rank_schools", {"council": "Leeds", "phase": "secondary",
                                    "criteria": [{"measure": "ks4-attainment8"}], "limit": 5})["value"]
    years = {part.get("year") for school in value.get("schools") or [] for part in school.get("parts") or []
             if part.get("measure") == "ks4-attainment8"}
    ours = max(years - {None}, default=None)
    expect(ours == latest, f"KS4 {ours} in the tools, {latest} published")
    return f"KS4 {ours}"


# --- runner -----------------------------------------------------------------------------------------------------

def run(client, checks, cold=False):
    """Run the checks (cold ones first with --cold); one result row per check, printed as it finishes."""
    order = sorted(checks, key=lambda item: not item["cold"]) if cold else list(checks)
    results = []
    for item in order:
        started, waited = time.monotonic(), getattr(client, "waited", 0.0)
        try:
            status, detail = "PASS", item["run"](client) or ""
        except Fail as error:
            status, detail = "FAIL", str(error)
        except Skip as error:
            status, detail = "SKIP", str(error)
        except Exception as error:  # noqa: BLE001 - a broken call is a failed check, the run goes on
            status, detail = "FAIL", f"{type(error).__name__}: {error}"
        seconds = round(time.monotonic() - started - (getattr(client, "waited", 0.0) - waited), 2)
        if status == "PASS" and item["limit"] and seconds >= item["limit"]:
            status, detail = "FAIL", f"took {seconds} s, limit {item['limit']} s; {detail}"
        print(f"{status} {seconds:7.2f}s  {item['ws']} {item['id']}: {detail}", flush=True)
        results.append({"id": item["id"], "ws": item["ws"], "line": item["line"], "status": status,
                        "seconds": seconds, "limitSeconds": item["limit"], "detail": detail})
    return results


def report(results, base, cold):
    failed = [row["id"] for row in results if row["status"] == "FAIL"]
    skipped = [row["id"] for row in results if row["status"] == "SKIP"]
    return {"plan": "persona-runs/2026-10-30-r4/PLAN.md", "base": base, "client": CLIENT, "cold": cold,
            "finishedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "passed": len(results) - len(failed) - len(skipped), "failed": failed, "skipped": skipped,
            "results": results}


def select(only, golden=False):
    """The checks --only names (golden ones included), else every check, the golden layer only with --golden."""
    if not only:
        return [item for item in CHECKS if golden or not item["golden"]]
    unknown = sorted(set(only) - {item["id"] for item in CHECKS})
    if unknown:
        raise SystemExit(f"unknown check ids: {unknown}")
    return [item for item in CHECKS if item["id"] in only]


def main(argv=None, client_factory=Client):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", default=BASE, help="site root; /mcp is appended (default CLOSE_KNIT_PUBLIC_URL)")
    parser.add_argument("--cold", action="store_true", help="run the timed B2/A4 checks first")
    parser.add_argument("--golden", action="store_true", help="add the golden layer (agents/golden_facts.json, R-burst)")
    parser.add_argument("--live", action="store_true", help="CLOSE_KNIT_LIVE_TFL is on: L-live-musts fails "
                        "instead of skipping when no must is measured")
    parser.add_argument("--reach", action="store_true", help="CLOSE_KNIT_REACH_MAP is on: REACH-any-pin fails "
                        "instead of skipping when a pin has no area-matrix minutes")
    parser.add_argument("--dry-run", action="store_true", help="list the checks and exit; no traffic")
    parser.add_argument("--only", nargs="+", default=[], help="check ids to run")
    parser.add_argument("--out", type=Path, default=OUT, help="where to write the results JSON")
    args = parser.parse_args(argv)
    checks = select(args.only, args.golden)
    if args.dry_run:
        for item in sorted(checks, key=lambda i: not i["cold"]) if args.cold else checks:
            timing = f" [cold < {item['limit']} s]" if item["limit"] else ""
            print(f"{item['ws']} {item['id']}{timing}: {item['line']}")
        print(f"{len(checks)} checks against {args.base}/mcp (dry run, nothing sent)")
        return 0
    client = client_factory(args.base)
    client.live = args.live
    client.reach = args.reach
    client.initialize()
    payload = report(run(client, checks, args.cold), args.base, args.cold)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2) + "\n")
    print(f"{payload['passed']} PASS, {len(payload['failed'])} FAIL, {len(payload['skipped'])} SKIP -> {args.out}")
    return 1 if payload["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
