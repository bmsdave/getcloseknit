"""Record the golden commute set: TfL Journey Planner door-to-door minutes at 08:30 on a weekday for about 20
(area, place) pairs from the round-2 persona runs, saved once to agents/golden_facts.json
(persona-runs/2026-10-30-r3/PLAN.md section 6). Unit tests read the file and never fetch.

    python3 agents/golden_commute.py             # prod find_areas + get_commute, then TfL JP; writes the file
    python3 agents/golden_commute.py --dry-run   # list the pairs; no traffic

Each pair's origin is the LSOA centre find_areas returns (public) and its destination is the pin the persona used.
Prod calls go through persona_checks.Client (X-Close-Knit-Team: 1, client ck-persona-checks). TfL calls are
keyless unless CLOSE_KNIT_TFL_APP_KEY is set, one at a time with a pause (TfL open data terms, DATA-LICENCES.md
row 60). The file also keeps what Close Knit said at record time (find_areas and get_commute minutes) and the
80th percentile of JP minus modelled minutes per route type, which WS-B uses to fit COMMUTE_MARGIN.
"""
import argparse, datetime, json, math, os, sys, time, urllib.parse, urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import persona_checks as checks  # noqa: E402

OUT = checks.GOLDEN
JP = "https://api.tfl.gov.uk/Journey/JourneyResults/{origin}/to/{destination}"
PLAN_URL = "https://tfl.gov.uk/plan-a-journey/results"
DEPART = "0830"
PAUSE = 1.5  # seconds between TfL calls: keyless JP allows a few hundred an hour
TIMEOUT = 30
WALKING = ("walking", "cycle")
RAIL_MODES = {"national-rail": "national-rail", "overground": "overground-elizabeth",
              "elizabeth-line": "overground-elizabeth"}


def must(label, at, minutes):
    return checks.pin(label, at, "transit", minutes, must=True)


# The persona searches (round 2) whose shortlists the pairs come from.
QUERIES = {
    "kx-25": {"market": "rent", "max_budget": 2800, "bedrooms": 1, "top_n": 20, "priorities": [checks.CRIME_3],
              "places": [must("King's Cross", checks.KINGS_CROSS, 25)]},
    "cw-45": {"market": "rent", "max_budget": 2300, "bedrooms": 1, "top_n": 20, "priorities": [checks.CRIME_3],
              "places": [must("Canary Wharf", checks.CANARY_WHARF, 45)]},
    "ls-40": {"max_budget": 750000, "bedrooms": 3, "property_type": "house", "top_n": 20,
              "priorities": [checks.CRIME_3], "places": [must("Liverpool St", checks.LIVERPOOL_ST, 40)]},
    "lac-30": checks.LAC_30,
}
PAIRS = {
    "kx-25": ["uk:lsoa:E01035647", "uk:lsoa:E01000849", "uk:lsoa:E01002802", "uk:lsoa:E01002055",
              "uk:lsoa:E01035688", "uk:lsoa:E01003936", "uk:lsoa:E01002064", "uk:lsoa:E01004737"],
    "cw-45": ["uk:lsoa:E01000419", "uk:lsoa:E01000464", "uk:lsoa:E01003779", "uk:lsoa:E01003718",
              "uk:lsoa:E01000741", "uk:lsoa:E01003340"],
    "ls-40": ["uk:lsoa:E01001710", "uk:lsoa:E01001572", "uk:lsoa:E01003629", "uk:lsoa:E01004368",
              "uk:lsoa:E01003585", "uk:lsoa:E01004338"],
    "lac-30": [checks.LEA_BRIDGE],
}


def journey_day(today):
    """The next Tuesday, Wednesday or Thursday at least 2 days after today: an ordinary weekday timetable."""
    day = today + datetime.timedelta(days=2)
    while day.weekday() not in (1, 2, 3):
        day += datetime.timedelta(days=1)
    return day


def point(at):
    return f"{at[0]:.6f},{at[1]:.6f}"


def jp_url(origin, destination, day, app_key=None):
    """The JP request: the two points, the day and 08:30 departing; nothing else about the user."""
    query = {"date": day.strftime("%Y%m%d"), "time": DEPART, "timeIs": "Departing", "journeyPreference": "leasttime"}
    if app_key:
        query["app_key"] = app_key
    return JP.format(origin=point(origin), destination=point(destination)) + "?" + urllib.parse.urlencode(query)


def verify_url(origin, destination, day):
    """TfL's own plan-a-journey page for the same points and time, for a person to check."""
    return PLAN_URL + "?" + urllib.parse.urlencode({
        "InputFrom": point(origin), "InputTo": point(destination), "Date": day.strftime("%Y%m%d"), "Time": DEPART,
        "TimeIs": "Departing", "JourneyPreference": "leasttime"})


def parse(answer):
    """The fastest journey: its minutes, the lines and modes it rides, and its changes (rides less one)."""
    journeys = [j for j in (answer or {}).get("journeys") or [] if j.get("duration") is not None]
    if not journeys:
        raise ValueError("no journey in the TfL answer")
    best = min(journeys, key=lambda j: j["duration"])
    rides = [leg for leg in best.get("legs") or [] if (leg.get("mode") or {}).get("id") not in WALKING]
    return {"minutes": int(best["duration"]),
            "lines": [((leg.get("routeOptions") or [{}])[0].get("name") or leg["mode"]["id"]) for leg in rides],
            "modes": [leg["mode"]["id"] for leg in rides], "changes": max(0, len(rides) - 1)}


def route_type(modes):
    """tube (tube, DLR, bus, tram), overground-elizabeth, or national-rail: the margin classes of PLAN.md row 1."""
    kinds = {RAIL_MODES[mode] for mode in modes if mode in RAIL_MODES}
    return "national-rail" if "national-rail" in kinds else kinds.pop() if kinds else "tube"


def margins(pairs):
    """Per route type: how many pairs and the 80th percentile (nearest rank) of JP minus modelled minutes."""
    gaps = {}
    for pair in pairs:
        if pair.get("modelledMinutes") is not None:
            gaps.setdefault(pair["routeType"], []).append(pair["jpMinutes"] - pair["modelledMinutes"])
    return {kind: {"pairs": len(values), "p80": round(sorted(values)[math.ceil(0.8 * len(values)) - 1], 1)}
            for kind, values in sorted(gaps.items())}


def fetch_json(url):
    request = urllib.request.Request(url, headers={"accept": "application/json", "user-agent": "ck-golden-commute"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return json.loads(response.read())


def record(client, pairs=PAIRS, queries=QUERIES, fetch=fetch_json, today=None, pause=PAUSE):
    """Run each query on prod, then ask TfL for every listed area in its shortlist."""
    day = journey_day(today or datetime.date.today())
    key = os.environ.get("CLOSE_KNIT_TFL_APP_KEY")
    out = []
    for query_id, area_ids in pairs.items():
        arguments = queries[query_id]
        place = arguments["places"][0]
        destination = (place["latitude"], place["longitude"])
        rows = {row["geographyId"]: row for row in checks.areas_of(client.tool("find_areas", arguments))}
        for area_id in area_ids:
            row = rows.get(area_id)
            if row is None:
                raise SystemExit(f"{query_id}: {area_id} is not in the shortlist; pick the pairs again")
            origin = (row["center"][1], row["center"][0])
            factor = next(iter(checks.place_factors(row)), {})
            spot = {"label": place["label"], "latitude": place["latitude"], "longitude": place["longitude"]}
            commute = checks.commute_places(client.tool("get_commute", {"area_id": area_id, "places": [spot]}))[0]
            transit = (commute.get("modes") or {}).get("transit") or {}
            journey = parse(fetch(jp_url(origin, destination, day, key)))
            out.append({"query": query_id, "areaId": area_id, "name": row.get("name"), "title": row.get("title"),
                        "origin": list(origin), "place": spot,
                        "targetMinutes": place.get("max_minutes"), "must": bool(place.get("must")),
                        "modelledMinutes": factor.get("rawValue"), "verified": factor.get("verified"),
                        "commuteMinutes": checks.number(transit.get("minutes")), "commuteRange": transit.get("range"),
                        "jpMinutes": journey["minutes"], "jpLines": journey["lines"], "jpModes": journey["modes"],
                        "jpChanges": journey["changes"], "routeType": route_type(journey["modes"]),
                        "verifyUrl": verify_url(origin, destination, day)})
            print(f"{query_id} {row.get('title') or area_id}: JP {journey['minutes']} min "
                  f"({', '.join(journey['lines'])}), Close Knit {factor.get('rawValue')}", flush=True)
            time.sleep(pause)
    return {"recordedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "departure": f"{day.isoformat()} {DEPART[:2]}:{DEPART[2:]}",
            "source": "TfL Journey Planner API (/Journey/JourneyResults, journeyPreference leasttime)",
            "attribution": "Powered by TfL Open Data.", "queries": queries, "pairs": out, "margins": margins(out)}


def main(argv=None, client_factory=checks.Client):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", default=checks.BASE, help="site root; /mcp is appended")
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--dry-run", action="store_true", help="list the pairs and exit; no traffic")
    args = parser.parse_args(argv)
    if args.dry_run:
        for query_id, area_ids in PAIRS.items():
            print(f"{query_id}: {', '.join(area_ids)}")
        print(f"{sum(map(len, PAIRS.values()))} pairs, departing {journey_day(datetime.date.today())} {DEPART}")
        return 0
    client = client_factory(args.base)
    client.initialize()
    payload = record(client)
    args.out.write_text(json.dumps(payload, indent=1) + "\n")
    print(f"{len(payload['pairs'])} pairs -> {args.out}; margins {payload['margins']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
