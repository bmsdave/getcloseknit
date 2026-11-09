# Reach map: the contract

A TravelTime-style map for London. Drop a pin, move a minutes slider, and every area that reaches the pin by public
transport stays clear while the rest fades. A second pin shows the areas that work for both. The MCP tools answer any
London pin from the same matrix.

This page is the one contract for the three builders. Names here are exact. If the code proves a rule wrong, change this
page in the same change.

**Direction.** Every number is minutes from an LSOA **to** the pin: "where can I live to reach this pin".

**Hard rules.** Production never runs a router; R5 runs offline only. The exact pin never leaves the browser for the map
feature, and exact coordinates are never logged. Restrictions are default-off flags. With the flag off, the API
withholds the data and existing commute behaviour is byte-for-byte unchanged.

## 1. Measured facts behind this contract

Pilot of 2026-11-07, 200 origins × 4,994 destinations, evidence in `~/data/aework/reach/pilot/`.

| Measure | Value | Source |
|---|---|---|
| Accuracy, weekday-am, 40 random pairs away from hubs | MAE 6.9 min, bias -0.1, 34 of 39 within tolerance | `accuracy/reach-crosscheck.json` |
| Today's straight line on the same pairs | MAE 26.5 min, 1 of 40 within tolerance | same |
| TfL-only pairs (24) | bias -5.0, 23 of 24 within tolerance | same |
| TfL inside plain `[p10, p90]` | **14 of 37** | `accuracy/reach-crosscheck.csv`, pairs with p10, p50 and p90 all under the cap |
| TfL inside `[p10 - 10, p90 + 10]` | **32 of 37**; TfL-only 23 of 24 | same |
| Pilot rows | 998,800 of 998,800 pairs present, largest value 119, `p10 <= p50 <= p90` everywhere, self-pairs all 0 | `matrix-am.csv.gz` |
| Reachable share at p50 | weekday-am 0.907 over 200 origins | same |
| Distance to the nearest LSOA point | median 342 m, p90 541 m, p99 991 m, largest 2,431 m | `origins-lsoa.csv` |

The tolerance is `tfl_crosscheck.tolerance`: the larger of 5 min and 20% of TfL's minutes. The bias of -0.1 hides two
errors that cancel: TfL-only pairs read 5 min quick, and National Rail pairs read slow. The 37 pairs are few, and the 10
was chosen on them.

### Where this page departs from the brief

1. **`range` is not plain p10-p90.** p10-p90 is the spread across departures in the hour (median width 7 min), not the
   model's error, and TfL falls outside it on 23 of 37 pairs. Used alone, it would be a confidently wrong range. So
   `spread` is `[p10, p90]`, and `range` is `[p10 - 10, p90 + 10]`. `golden-range` and the decision layer read `range`.
2. **A second flag, `CLOSE_KNIT_REACH_WEAK_BANDS`.** late-evening and saturday under-report (section 2). They must not
   reach the public on the same switch as the weekday bands, and AGENTS.md makes that a flag, not a cut.
3. **`matrix_version` on every row.** Fixing a band must not need a new network release, and immutable URLs must change
   when the data does. The primary key stays release, band and destination.
4. **A pin near a hub keeps today's answer in the morning band** (section 6). The pilot measured only pins away from
   hubs, and the golden set measures only pins at hubs.
5. **A pack step between R5 and the loader** (section 3), because the loader's Python has no pyarrow.

## 2. Bands

Each band is a one-hour departure window with p10, p50 and p90, capped at 120 minutes.

| `id` | Label | Service date, window | `verifyTime` | `confidence` | Weak |
|---|---|---|---|---|---|
| `weekday-am` | Weekday morning | Tue 2026-10-13, 08:00-09:00 | `0830` | `normal` | no |
| `weekday-day` | Weekday midday | Tue 2026-10-13, 12:00-13:00 | `1230` | `normal` | no |
| `weekday-pm` | Weekday evening peak | Tue 2026-10-13, 17:30-18:30 | `1800` | `normal` | no |
| `late-evening` | Late evening | Tue 2026-10-13, 23:00-24:00 | `2330` | `low` | yes |
| `saturday` | Saturday | Sat 2026-10-17, 11:00-12:00 | `1130` | `low` | yes |

`weekday-am` is the default and matches the current release's window.

Why two bands are weak (same 20 origins; share of pairs reachable at p50: 0.936, 0.949, 0.948, **0.627**, **0.848**):

- **late-evening** loses 31,078 of 93,483 pairs the morning reaches. `tfl-rail-approx` frequencies end at 23:30, and
  after-midnight trips are stored as 00:xx on their own day. TfL check at 23:30, 12 random pairs: 9 compared, 8 within
  tolerance, bias +5.2, plus 3 null in ours where TfL has a trip.
- **saturday** has no Overground or Elizabeth line at all: `tfl-rail-approx` runs Mon-Fri only. TfL check at 11:30, 12
  random pairs: 9 within tolerance, bias +9.5, MAE 11.3.

Six pairs chosen from those that lost most were null in ours for both bands, while TfL has trips of 56-89 min. So in a weak
band **255 means "no trip found", never "out of reach"**. Likely fixes, not part of this work: a Saturday service in
`tfl_rail_frequencies.py`; next-day 00:xx trips shifted to 24:xx. After a fix and a TfL check, the band's `Weak` becomes
no here and in `REACH_BANDS`.

## 3. Storage

### Pipeline

| Step | Where | Input | Output |
|---|---|---|---|
| 1. `commute_r5.py reach` | Docker, offline, about 1.9 h projected for all bands, not yet run | OSM, three GTFS zips, `origins-lsoa.csv` | `~/data/aework/reach/full/<band>/part-*.parquet` |
| 2. `reach_pack.py` | same R5 image (it has pyarrow) | shards, origins | `~/data/aework/reach/packed/order.txt`, `<band>.u8` |
| 3. `etl_reach.py load` | ETL machine, stdlib and psycopg | packed folder | `reach_matrix` rows |

Generated data stays under `~/data/aework/reach/` and under 10 GB. Each band packs to 74,820,108 bytes (4,994² × 3), so
374 MB for five.

`deploy/routing/r5/reach_pack.py`:

```
docker run --rm --entrypoint python -v ~/data/aework/reach:/reach -v ~/data/aework/commute:/work:ro \
  -v <worktree>/deploy/routing/r5:/app:ro area-explorer-r5:1.1.7 /app/reach_pack.py \
  --origins /work/origins-lsoa.csv --full /reach/full --out /reach/packed
```

- `order.txt`: one LSOA id per line, ascending by byte value. This is **the published LSOA order**. Origins and
  destinations share it.
- `<band>.u8`: raw bytes, N × 3 × N long. The byte for destination `d`, percentile `j` (0 p10, 1 p50, 2 p90) and origin
  `o` is at `d*3*N + j*N + o`.
- Packing fails on a duplicate pair or a missing pair, so a lost shard cannot pass as "unreachable".

### Byte encoding

One byte per origin. `0-120` is whole minutes. `255` is `REACH_UNREACHABLE`: over the cap or no trip found. `121-254` are
invalid.

### Migration `deploy/migrations/161-reach-matrix.sql`

Check the number again before merging: 160 is the newest today.

```sql
-- The reach map's LSOA x LSOA transit minutes (docs/reach-map.md): one row per destination, one byte per origin.
CREATE TABLE IF NOT EXISTS reach_matrix (
    network_release_id text NOT NULL REFERENCES route_network_release(id),
    band text NOT NULL CHECK (band IN ('weekday-am', 'weekday-day', 'weekday-pm', 'late-evening', 'saturday')),
    destination_geography_id text NOT NULL REFERENCES area_geography(id),
    matrix_version text NOT NULL,        -- first 12 hex of the band file's sha256; changes the row's URL
    p10 bytea NOT NULL,                  -- by origin, in the release's order; 0-120 minutes, 255 none
    p50 bytea NOT NULL,
    p90 bytea NOT NULL,
    PRIMARY KEY (network_release_id, band, destination_geography_id),
    CHECK (octet_length(p10) = octet_length(p50) AND octet_length(p50) = octet_length(p90))
);
```

The order is not stored twice: it is the destinations of a release and band, sorted by byte value
(`ORDER BY destination_geography_id COLLATE "C"`). That only holds because a band is loaded whole, or not at all.
`orderHash` is the first 12 hex of `sha256("\n".join(ids))`.

### Loader `deploy/tools/etl_reach.py`

```
python3 etl_reach.py load <database-url> <packed-folder> [--band <id>]
```

- It attaches to the **active** routing release (the `_active_network_load` query) and exits with
  `no active routing release` if there is none. It stages no product release.
- Each band is replaced in one transaction: `DELETE` its rows, then `COPY` them. Use `cur.copy(...)` with `write_row`:
  `etl_station_access.copy_rows` writes CSV text and cannot carry bytes.
- `--band` reloads one band after a fix. The order must match the bands already loaded.

Blocking checks, before anything is written:

| Check | Fails when |
|---|---|
| Order | Not ascending, has a duplicate, or an id is not `^uk:lsoa:E\d{8}$` |
| Coverage | The ids differ from London's LSOAs (`area_region.region_code = 'E12000007'`, `kind = 'lsoa'`), named with counts |
| File size | Not exactly N × 3 × N bytes |
| Values | Any byte in 121-254 |
| Monotonic | `p10 <= p50 <= p90` broken at any cell, 255 reading as largest |
| Self-pairs | p50 of a destination to itself is not 0 |
| Reachable share at p50 | Under the floor: 0.85 for the weekday bands, 0.55 late-evening, 0.75 saturday |
| Sanity pair (`weekday-am`) | p50 from `uk:lsoa:E01002723` to `uk:lsoa:E01000001` is outside 8-30 min (pilot: 15) |

It prints one JSON summary line per band: `band`, `destinations`, `matrixVersion`, `reachableShare`, `medianMinutes`.

After a load, restart the `api` and `mcp` services, which hold band lists and answers in memory. A new commute network
leaves `reach_matrix` on the old network: the map says `not-loaded` and the tools answer as they do today, until a new
reach run is loaded. Add both steps to `deploy/routing/README.md`.

Test: `deploy/tests/test_etl_reach.py`, every row of the table above from the shared fixture, one failing case each.

## 4. HTTP

New module `api/area_api/reach.py`. Routes in `app.py`, models and `operation(...)` as for `getMapCoverage`, reader
methods `reach_meta(cancel=)` and `reach_row(lsoa_id, band, cancel=)`. Regenerate the contract with
`deploy/tools/gen_openapi.py`. A row is a primary-key read, so there is no row cache in process.

`/api/v1/reach/*` is "the rest of `/api`" in docs/edge-cache.md: nginx keeps what the API marks public. Rows are public
and hold no personal data: an LSOA id is the only thing the request says. After changing either flag, run
`python3 tools/edge_versions.py bump all` on the server.

### `GET /api/v1/reach/meta`

The order and the bands, fetched once when reach opens. `cache-control: public, max-age=300`.

```json
{
  "schemaVersion": "reach-meta.v1",
  "available": true,
  "reason": null,
  "withheld": [],
  "networkReleaseId": "net-2026-10-05-r5py-1.1.7-abcd1234",
  "orderHash": "7f307e32e5db",
  "order": ["uk:lsoa:E01000001", "..."],
  "points": [[-0.0964, 51.5181], "..."],
  "nationalRailOnly": [2],
  "unreachable": 255,
  "capMinutes": 120,
  "rangeMarginMinutes": 10,
  "defaultBand": "weekday-am",
  "bands": [
    {"id": "weekday-am", "label": "Weekday morning", "departure": "Tuesday 08:00-09:00", "confidence": "normal",
     "status": "ready", "version": "0123456789ab", "caveat": null}
  ],
  "attribution": "Powered by TfL Open Data",
  "caveats": ["..."]
}
```

- `points`: each LSOA's `[lng, lat]` to 4 places, from `personal_places.area_points`, the public area point.
- `nationalRailOnly`: indexes into `order` of `commute.national_rail_only(connection, network_id=...)`.
- `status`: `ready`, `withheld` (a weak band with its flag off) or `not-loaded`. Every band is always listed.
- `reason`: null, `not-loaded` (flag on, nothing for the active network, table missing included) or `withheld`.

### `GET /api/v1/reach/rows/{lsoa_id}?band=<id>&v=<version>`

One destination's row. `band` defaults to `weekday-am`. `v` is the band's `version` from meta.

```json
{
  "schemaVersion": "reach-row.v1",
  "available": true,
  "reason": null,
  "withheld": [],
  "lsoaId": "uk:lsoa:E01000001",
  "band": "weekday-am",
  "matrixVersion": "0123456789ab",
  "orderHash": "7f307e32e5db",
  "encoding": "base64-u8",
  "length": 4994,
  "p10": "<base64>",
  "p50": "<base64>",
  "p90": "<base64>"
}
```

JSON with base64, not a binary body, so the flag-off shape keeps its keys. `cache-control` is `IMMUTABLE` when `v` equals
the row's `matrixVersion`, else `PACK_CACHE`. Each row is about 20 KB of JSON before gzip.

### Flag off

`feature_flags.reach_map()` off: no database read. Both routes answer 200 with every key kept, `available: false`,
`reason: "withheld"`, `withheld: ["reachMap"]`, `cache-control: public, max-age=300`, and null in `networkReleaseId`,
`orderHash`, `order`, `points`, `nationalRailOnly`, `defaultBand`, `bands`, `attribution`, `caveats`, `matrixVersion`,
`encoding`, `length`, `p10`, `p50`, `p90`. `unreachable`, `capMinutes` and `rangeMarginMinutes` stay: they are constants.
`lsoaId` and `band` echo the request.

A weak band with `reach_weak_bands()` off gets the same row shape with `withheld: ["reachWeakBands"]` and
`reason: "withheld"`. `reachMap` and `reachWeakBands` go into `_WITHHELD` in `feature_flags.py`.

### Errors

The `HTTPException(detail={"error": ..., "message": ...})` shape, as `preset-not-found`. Checks run in this order and the
first two run with the flag off too.

| Status | `error` | When |
|---|---|---|
| 400 | `invalid-area` | `lsoa_id` fails `^uk:lsoa:E\d{8}$` |
| 400 | `invalid-band` | `band` is not in section 2; adds `allowed: [...]` |
| 200 | (`available: false`, `reason: "not-loaded"`) | Flag on, band not loaded |
| 404 | `outside-reach` | A valid id with no row: "Reach covers London only" |

Tests: `api/tests/test_reach.py`, from the shared fixture. Flag off asserts that no SQL ran and that the routes' JSON keys
equal the flag-on keys.

## 5. Web

Before any UI: read `DESIGN.md`, `web/AGENTS.md`, and `web/node_modules/next/dist/docs/` for anything Next. Add a Reach
paragraph to DESIGN.md, in the map controls section.

| File | What |
|---|---|
| `web/src/lib/reach.ts` | Pure: decode, combine, within, deltas, range, address parse and serialize |
| `web/src/lib/map-reach-layer.ts` | The mask layer, pin resolution, state writes |
| `web/src/components/reach-panel.tsx` | The control |
| `web/tests/reach.test.ts` | The fixture's expected answers |
| `web/e2e/reach.spec.ts` | Slider requests, privacy, phone width |

### State

```ts
export type ReachBandId = "weekday-am" | "weekday-day" | "weekday-pm" | "late-evening" | "saturday";

export interface ReachPin {
  lsoaId: GeographyId;
  /** [lng, lat] of the tap. Memory only: never in a request, the address, storage, a log or analytics. Null after a reload. */
  at: [number, number] | null;
}

export interface ReachState {
  pins: ReachPin[];       // 0, 1 or 2
  band: ReachBandId;      // default meta.defaultBand
  minutes: number;        // 5..120, step 5, default 45
}
```

It lives beside the map page's state, not in `MapState`: like `uprn=`, it travels in the address only, never in the saved
view.

### A pin becomes an LSOA in the browser

1. Opening reach fetches meta, adds the `lsoa` tile source (`ensureAreaTileSource`) and mounts `reach-mask`. The layer
   loads the LSOA tiles at any zoom, whichever kind the fills paint.
2. `useTapToPlace` gives the tap. `map.queryRenderedFeatures(map.project(tap), { layers: ["reach-mask"] })` gives the
   feature, and `featureAreaId` its id. A fill at zero opacity still answers a query.
3. An id in `meta.order` is the pin. **Only that id is requested.**
4. No feature yet (tiles loading): wait for `map.once("idle")` and query once more, then "Tap again".

**Pins outside London.** An id not in `order`, or no feature after the retry: the panel says "Reach covers London only",
keeps any earlier pins and sends no request.

**Never move the camera to a pin.** The address carries the camera's `lat` and `lng`, so a fly-to on the pin would put
its exact position in the address and in every shared link. For the same reason a pin comes from a tap or from "Pin this
area" on a selected LSOA, whose id is already known. There is no new geocoding path in this version.

### Painting: a mask over the current layer

`reach-mask` is one extra `fill` layer on the `lsoa` source, directly above the topmost area fill and below outlines,
labels, stations and pins. The area fills are not touched, so budget, My match, any metric and Layers › None all combine
with it. It is not in `AREA_FILL_LAYERS`, so taps still pick areas as before. `minzoom` is `8`; below that the panel says
"Zoom in to see reach".

```ts
const REACH_VEIL = 0.72;      // over the limit or outside London
const REACH_VEIL_LOW = 0.36;  // over the limit in a National Rail-only area: it may still be in reach

paint: {
  "fill-color": noDataColour(theme),   // re-set on a theme change; a constant, so it does not relayout
  "fill-opacity": ["case",
    ["boolean", ["feature-state", "reachIn"], false], 0,
    ["boolean", ["feature-state", "reachLow"], false], REACH_VEIL_LOW,
    REACH_VEIL],
}
```

Absent state reads as out of reach, so areas outside the matrix are veiled by default.

### The slider: feature-state only

**Never call `setPaintProperty` with a feature-state expression on a move.** In MapLibre 6.7 a feature-state expression
counts as data-driven, so `StyleLayer.setPaintProperty` returns `requiresRelayout` and `Style` runs `_updateLayer`, which
rebuilds the layer's tiles. `setGlobalStateProperty` has the same cost. The expression above is set once.

- A move compares each area against the old and new limit and writes `reachIn` only where it changed
  (`reachDelta(combined, previous, next)`), once per animation frame at most, through `writeAreaState`.
- `reachIn: false` with no other state empties the area, which `writeAreaState` removes. That is why the key says "in".
- `reachLow: true` is written once per meta load for `nationalRailOnly`.
- A move makes **no request**. The address is written on release, as in `legend-range.tsx`.
- Rows are held in memory by `version:band:lsoaId`. Only a pin or band change fetches, through `mapFetch`.
- On a theme or style reload, write the states again.

### Two pins

`combined[i] = Math.max(a[i], b[i])`, so 255 wins and an area counts only if it is within the limit for **both**. The
legend line reads "Within 45 min of both pins". With one pin, `combined` is that pin's p50.

### Low confidence and hover

- An area in `nationalRailOnly` shows the lighter veil when over the limit, and on hover "National Rail not modelled: may
  be quicker".
- Hover on a London area: `38 min, range 21-54` from `range`, with the same helper rule as the MCP:
  `reachRange(p10, p90, meta.rangeMarginMinutes, meta.capMinutes)`. Two pins show one line each.
- 255 in a normal band reads "Over 2 hours or no trip found": the byte cannot tell them apart. In a weak band it reads "No trip found".
- A band with `confidence: "low"` shows its `caveat` in the panel while chosen.

### Attribution, address, flag

- The panel's last line is always `Powered by TfL Open Data · National Rail not modelled`, from `meta.attribution`. The
  map attribution stays too. No roundel and no line colours (`CLOSE_KNIT_TFL_BRANDING`).
- Address: `reach=E01000001,E01004394&reachBand=weekday-am&reachMinutes=45`. Codes only, without `uk:lsoa:`. Defaults are
  left out. On a reload the pin sits at `meta.points[i]` with the words "Area centre", and `at` is null.
- Invalid values are dropped silently, as other map parameters are.
- Flag off (`available: false`, `reason: "withheld"`) or demo mode: no control is drawn, no mask is mounted, and a
  `reach=` link shows the map as usual with one toast, "Reach isn't available yet". `not-loaded` behaves the same.
- A row whose `orderHash` differs from meta: fetch meta once again, then show "Couldn't load reach". The old mask stays
  until a row loads.
- No new analytics event in this version.

### Mobile and design

- Entry: a **Reach** tick in the Show card, keyed by its dot.
- Desktop: the panel sits above the colour range, bottom-left.
- Phones: one compact strip above the sheet's peek with the slider and its minutes, so the map stays in view while
  sliding. A tap on the strip opens a modal bottom sheet with bands, pins and caveats. No horizontal scroll at 390 px.
- The slider is a native `input[type=range]` with `aria-label="Minutes to the pin"` and `aria-valuetext="45 minutes"`.
  Targets are at least 44 px. Tokens only, both themes, Bricolage Grotesque, a plain `Dot` for pins, no texture on the
  mask, and no running stitch except the chosen band's tag. Run `npm test` including `colour-contrast` and `knit`.

## 6. MCP

### Which pins change

| Pin (transit mode, `kind: point`, flag on) | Answer |
|---|---|
| In a matrix LSOA, more than 1.5 km from every hub | **`area-matrix`**, replacing the straight line |
| In a matrix LSOA, any hub distance, `time_band` set and not `weekday-am` | **`area-matrix`**: hubs only hold the morning |
| Within 1.5 km of a hub, `time_band` unset or `weekday-am` | Today's hub answer, routes included |
| Walk, cycle or car | Today's answer: the matrix is transit only |
| A category, brand, school, `any_of` or flight | Today's answer |
| Pin outside the matrix (outside London) | **Today's answer** |
| Origin area outside the matrix | Today's answer; a find_areas row stays the lower bound it is today |
| Flag off, or matrix not loaded for the active network | Today's answer |

A hub pin may differ a little between the map and `get_commute`. That is accepted for now, because the hub path is the
calibrated one. Compare them on the golden pairs before removing the rule.

### Snapping and walking

The pin snaps to the LSOA that contains it (`evidence.AREA_AT_SQL`, with an empty scope), then to `order`.

**No walk is added.** The matrix runs between LSOA points, and a pin sits about 170-270 m from its LSOA's point at the
median and p90 (half the distances in section 1), or 2-3.5 min at 80 m a minute. That offset has no sign: a pin can be
nearer the stop than the point, or further. So a walk would add its minutes to every answer and correct none. The
TfL-only bias of -5.0 was measured point to point, with no pin in it, so it is not a pin walk and a pin walk should not
pay for it. Both are smaller than the ±10 margin and the 6.9 MAE.

A pin over 1 km from its LSOA's point (only large LSOAs: 99% of points have a neighbour closer) adds the caveat
`CAVEAT_FAR_PIN`. `lastLegMinutes` is 0.

### `time_band`

`PlaceInput.time_band: Literal[...the five ids...] | None = None`, in `home_search.py`:

```python
time_band: ReachBand | None = Field(default=None, description=(
    "[option] When they travel, for a pinned London place by transit: weekday-am (default), weekday-day, weekday-pm, "
    "late-evening or saturday."))
```

- `_place` adds `"timeBand"` only when it is set, so unset places stay byte-identical.
- It applies per place: one household may have a morning commute and a Saturday trip.
- **Flag off:** `tools/list` stays byte-identical (the property is left out of the schema when `reach_map()` is off,
  decided where the tool descriptions are, inside `public_call`), the field is still accepted, the band is ignored, and
  the answer adds `CAVEAT_WITHHELD`. The same goes for a weak band with `reach_weak_bands()` off.
- REST `POST /api/v1/commute` does not change.

### The fact

`commute.HEADLINE_BASIS["area-matrix"] = "route model between areas on TfL timetables"`,
`home_search.LABEL_BASIS["area-matrix"]` the same, `COMMUTE_MARGIN["area-matrix"] = 10`, `REACH_RANGE_MARGIN = 10`.

```json
{
  "value": 33, "unit": "minutes",
  "range": [20, 46],
  "spread": [30, 36],
  "quality": "modelled",
  "basis": "area-matrix",
  "routeType": "area-matrix",
  "band": "weekday-am",
  "source": "Close Knit route planner on TfL timetables (Powered by TfL Open Data)",
  "verifyUrl": "...", "planUrl": "...",
  "label": "20-46 min, estimate (route model between areas on TfL timetables)"
}
```

- `value`: p50. `spread`: `[p10, p90]`, with null for a 255 p90.
- `range`: `[max(0, p10 - 10), min(120, p90 + 10)]`; a 255 p90 gives a high end of 120.
- `verifyUrl`: from the origin's point to the **pin's LSOA point** at the band's `verifyTime`, on a matching day
  (`journey_date` or the next Saturday). `live_tfl.verify_url` gains a `depart: str = DEPART` argument.
- A live TfL check runs only as today: `live_pair` returns None when `timeBand` is set and not `weekday-am`, and a matrix
  answer has no hub, so it stays `modelled`. The pin is never sent to TfL.

### Where it plugs in

`reach.place_via(connection, network, place) -> dict | None` applies the table above and returns
`{"kind": "area-matrix", "id": <pin lsoa>, "band", "weak", "latitude", "longitude", "km", "lastLegMinutes": 0, "cells": {origin: (p10, p50, p90)}}`.

| Function | Change |
|---|---|
| `commute.routed_minutes` | Asks `place_via` first and returns `(minutes, via)`, so `_place_rows` keeps its one path |
| `commute.area_fact` | With `hub["kind"] == "area-matrix"`, builds the fact above after the National Rail branch, which stays |
| `commute.commute_fact` | Asks `place_via` before `_snap` |
| `commute.area_commute` | New branch before the hub path: `transit` from the matrix, other modes from `_estimated`, `basis: "area-matrix"`, `reach: {pinLsoaId, band, km, matrixVersion}`, no entry-level `estimate` |
| `home_search._commute_facts` | Basis text names the band and "between area centres" |
| `home_search.commute_confidence` | `low` for a weak band; otherwise as today |

**In `minutes`:** a normal band's 255 is a key with `None`, so `_place_rows` marks it `capped`, out of reach. A **weak**
band's 255 leaves the key out, so the row takes the existing `lowerBound` path: it can only be ruled out by distance, and
`nr_only` still applies. In `get_commute`, a weak band's 255 gives today's straight-line entry for transit plus
`CAVEAT_WEAK`.

`must` needs no change: the decision layer reads `routeType` for its margin, and a National Rail-only area keeps its rail
estimate when that is quicker.

### Caveats

Constants in `reach.py`, added to `caveats` when the answer used the matrix or asked for a band:

| Constant | Text |
|---|---|
| `CAVEAT_MODEL` | "Minutes run between neighbourhood centres on TfL timetables. National Rail is not modelled, so south London can read slower. The Overground and Elizabeth line are a frequency approximation." |
| `CAVEAT_WEAK` | "This time band under-reports: `<reason>`. An area with no trip here may still have one." with the reason per band |
| `CAVEAT_FAR_PIN` | "The pin is `<km>` km from its area's centre, so minutes may differ more than the range." |
| `CAVEAT_WITHHELD` | "time_band is not available yet: minutes are for weekday 08:00-09:00." |
| `CAVEAT_NOT_LOADED` | "The time band is not loaded: minutes are for weekday 08:00-09:00." |

### Cache

No change to `answer_cache.py`. `get_commute` stays uncached. For `find_areas`, `call_key` already holds the tool, the
canonical arguments (so `time_band`) and the product release, and the entry holds the day and flag state. A matrix reload
keeps the product release, so section 3 restarts `mcp`, which empties the cache. A test pins this: the same call with
another `time_band` gets another key.

### Words

With the flag on only, so answers and instructions stay byte-identical with it off: a line in `guidance.py`,
`tool_guide.py` and `also_available.py`, and a step in `agents/claude/plugin/skills/find-a-home/SKILL.md`. Tool answers and
docs say "time band", never "percentile".

### Failing first

Before any fix, in this order (docs/mcp-first.md):

1. `api/tests/test_reach_mcp.py::test_any_london_pin_answers_from_the_matrix`: the fixture's cases with a fake hub list.
   It must fail on today's code with `basis == "straight-line"`.
2. `agents/persona_checks.py`, `@check("REACH-any-pin", "reach-map", ...)`, the relocator's journey, with a test in
   `api/tests/test_persona_checks.py`. Pin at `51.51487, -0.20091` (1.64 km from Paddington, the nearest hub), area
   `uk:lsoa:E01001884`, `transit`, `max_minutes: 45`, `must: true`:
   - `get_commute` has `fact.basis == "area-matrix"`; the pilot gave p50 33, spread 30-36, TfL 38, straight line 20.7.
   - TfL's recorded 38 is inside `range`.
   - `find_areas` keeps the area, with the same value as `get_commute` within `ONE_COMMUTE_SLACK`.

## 7. Flags and licences

The `FLAGS.md` rows are in place, status planned. The builder who adds the code flips them to "in code" with the paths:

```python
def reach_map() -> bool:
    """The reach map and the area matrix for pinned London places (docs/reach-map.md)."""
    return _on("CLOSE_KNIT_REACH_MAP")


def reach_weak_bands() -> bool:
    """The reach bands that under-report (late evening, Saturday); needs reach_map."""
    return reach_map() and _on("CLOSE_KNIT_REACH_WEAK_BANDS")
```

Add to the TfL Journey Planner row of `DATA-LICENCES.md`, with the data load:

> Offline area-to-area transit minutes for the reach map: every London LSOA to every London LSOA in five departure
> windows, from the same timetables and OSM walking network (R5, offline). Shown and served behind the default-off flag
> `CLOSE_KNIT_REACH_MAP`, with "Powered by TfL Open Data". No TfL request is made for the map, and the user's pin is not
> sent to us or to TfL: the browser asks for the LSOA only.

**Open licence question for the owner.** The rows can be read in bulk from a public route. The hub matrix is served only
as answers, while this one could be collected whole. Check the TfL terms and whether ODbL treats it as a derived database
needing share-alike, before the flag goes on in public. It is listed as a blocker on the flag.

## 8. Shared test fixture

`contracts/fixtures/reach.json`, read by the API, MCP, loader and web tests. It holds no binary: arrays of integers, so
tests encode them. **The minutes are invented for tests.** The ids are real. `E01004427` (Lea Bridge) stands for a
National Rail-only area, and `E01031453` (Bognor) is outside London.

Row values are by origin, in `order`. They are not symmetric, so a build that swaps direction fails.

```json
{
  "order": ["uk:lsoa:E01000001", "uk:lsoa:E01004394", "uk:lsoa:E01004427", "uk:lsoa:E01004447"],
  "orderHash": "7f307e32e5db",
  "points": [[-0.0964, 51.5181], [-0.0362, 51.5818], [-0.0308, 51.5654], [-0.0199, 51.5767]],
  "nationalRailOnly": [2],
  "outsideLondon": "uk:lsoa:E01031453",
  "version": {"weekday-am": "fixture00001", "saturday": "fixture00002"},
  "rows": {
    "weekday-am": {
      "uk:lsoa:E01000001": {"p10": [0, 28, 41, 33], "p50": [0, 31, 48, 38], "p90": [0, 36, 55, 44]},
      "uk:lsoa:E01004394": {"p10": [29, 0, 12, 90], "p50": [33, 0, 15, 118], "p90": [38, 0, 19, 255]},
      "uk:lsoa:E01004427": {"p10": [43, 12, 0, 255], "p50": [50, 16, 0, 255], "p90": [57, 21, 0, 255]},
      "uk:lsoa:E01004447": {"p10": [34, 85, 255, 0], "p50": [39, 112, 255, 0], "p90": [46, 255, 255, 0]}
    },
    "saturday": {
      "uk:lsoa:E01000001": {"p10": [0, 36, 255, 40], "p50": [0, 41, 255, 47], "p90": [0, 47, 255, 55]},
      "uk:lsoa:E01004394": {"p10": [37, 0, 18, 255], "p50": [42, 0, 22, 255], "p90": [49, 0, 27, 255]},
      "uk:lsoa:E01004427": {"p10": [255, 17, 0, 255], "p50": [255, 22, 0, 255], "p90": [255, 28, 0, 255]},
      "uk:lsoa:E01004447": {"p10": [41, 255, 255, 0], "p50": [48, 255, 255, 0], "p90": [56, 255, 255, 0]}
    }
  }
}
```

Expected answers. Every suite asserts the ones it can reach:

| # | Case | Answer |
|---|---|---|
| 1 | Encode `weekday-am`, `E01000001`, p50 | `AB8wJg==` |
| 2 | Encode `weekday-am`, `E01004394`, p50 | `IQAPdg==` |
| 3 | Pin `E01000001`, 40 min | in: indexes 0, 1, 3 |
| 4 | Pins `E01000001` and `E01004394`, combined p50 | `[33, 31, 48, 118]` |
| 5 | Same pins, 40 min, then 50 min | 0, 1, then 0, 1, 2 |
| 6 | Limit 40 to 50 with those pins | delta is one write: index 2 in |
| 7 | Pins `E01004394` and `E01004427`, combined p50 | `[50, 16, 15, 255]`: 255 wins, so index 3 is never in |
| 8 | From `E01004394` to a pin in `E01000001`, `weekday-am` | value 31, spread `[28, 36]`, range `[18, 46]` |
| 9 | From `E01004447` to a pin in `E01004394`, `weekday-am` | value 118, spread `[90, null]`, range `[80, 120]` |
| 10 | From `E01004427` to a pin in `E01004447`, `weekday-am` | `capped` (out of reach), raw value 120 |
| 11 | Same, `saturday` | `lowerBound` row, weak caveat, never `capped` |
| 12 | Pin in `E01031453` | Web: "Reach covers London only", no row request. API: 404 `outside-reach`. MCP: today's answer |
| 13 | Flag off, any band | `available: false`, keys kept, values null, no SQL |
| 14 | `saturday`, weak flag off | `withheld: ["reachWeakBands"]`, `p50: null` |

## 9. Who builds what

| Builder | Owns | Done when |
|---|---|---|
| **Data and API** | Sections 2-4: `reach_pack.py`, migration, `etl_reach.py`, `reach.py` meta and rows, routes, `feature_flags.py`, the fixture file, `DATA-LICENCES.md`, README | `deploy/tests/test_etl_reach.py` and `api/tests/test_reach.py` pass; `gen_openapi.py --check`; loaded into a **local** database only |
| **Web** | Section 5, `DESIGN.md` | `web/tests/reach.test.ts`, `npm test`, `web/e2e/reach.spec.ts` |
| **MCP** | Section 6, on top of the API builder's `reach.py` | The two failing-first checks pass; `test_commute.py`, `test_persona_checks.py`, `test_answer_cache.py` pass unchanged with the flag off |

`web/e2e/reach.spec.ts` must show, with fixtures:

- 50 slider moves make 0 requests.
- Over a pin and a slide, no request URL or body holds the tap's latitude or longitude to 3 places, and the address holds
  no such value.
- The row request names the LSOA id and nothing else about the pin.
- At 390 px there is no horizontal scroll.

All builders: no production calls, no commit, no deploy. Never in the repo: anything from `~/data/aework/reach/`.

## 10. Not in this version

- Fixing the TfL-only matrix's two weak bands: the all-transport matrix replaces them (section 11).
- Minutes from the pin outward.
- Exact pins in the matrix, or a live router.
- Address or postcode search for pins.
- England outside London.
- Replacing the hub answer for morning pins near a hub.

## 11. All transport and street modes

Both are built and run locally, behind their own default-off flags. FLAGS.md says what each waits for.

| Stored `mode` | Served when | Bands | Holds |
|---|---|---|---|
| `transit` | always, unless `transit-all` is served | all five | TfL timetables and the frequency approximation |
| `transit-all` | `CLOSE_KNIT_REACH_ALL_TRANSPORT` on and loaded | all five | TfL buses, Tube, DLR, tram, river and cable car; National Rail with the real Overground and Elizabeth line; BODS buses across the boundary, coaches and ferries |
| `walk`, `cycle`, `car` | `CLOSE_KNIT_REACH_STREET_MODES` on and loaded | `any` | OSRM street routes with the commute release's corrections |

The client always asks for `transit`: the server picks the matrix, and the row's `matrixVersion` differs, so a cached row
cannot cross a flag change. `meta.transitSource` says which is served. With `transit-all`, `nationalRailOnly` is empty,
the rail estimate and "not modelled" wording go, and a hub pin reads the matrix, because the hub matrix has no National
Rail. Street modes keep a hub pin's calibrated path.

Feeds are trimmed by `deploy/routing/feed_trim.py`: a trip stays if it stops inside a box about 10 km around London. From
BODS, rail-like modes and rail replacement go, as does a bus that stops only at London's 490 stops, which TfL's feed
carries. The run uses Tuesday 2026-11-10 and Saturday 2026-11-14, because the rail feed starts on 2026-11-07.

```
commute_r5.py reach --gtfs TFL_BUSES TFL_RAIL_MODES NATIONAL_RAIL BODS_LONDON BODS_SOUTH_EAST BODS_EAST_ANGLIA \
  --weekday 2026-11-10 --saturday 2026-11-14 --band <band> --out /reach/all-full
reach_pack.py --origins /work/origins-lsoa.csv --full /reach/all-full --out /reach/all-packed
etl_reach.py load <url> <packed> --mode transit-all
reach_street.py ORIGINS BOROUGHS OUT --ods cgn0503.ods --car URL --bike URL --foot URL
etl_reach.py load <url> OUT/walk --mode walk   # likewise cycle and car
```

Street modes need `osrm-routed --algorithm ch --max-table-size 6000`: MLD took about 2 minutes per batch of 100 origins.

Late evening stays weak on `transit-all`: trips that run after midnight are missing. Saturday does not.

### Measured, full runs of 2026-11-07

Run locally, 4,994 × 4,994 LSOAs, loaded into the local copy only. All-transport took about 28 minutes per band.

| `mode` | Share of pairs within 120 min | Median of those |
|---|---|---|
| `transit-all` weekday morning, midday, evening peak | 0.986, 0.986, 0.988 | 72 min |
| `transit-all` late evening, Saturday | 0.775, 0.978 | 69, 73 min |
| `walk`, `cycle`, `car` | 0.153, 0.899, 1.000 | 84, 66, 50 min |

Against TfL's Journey Planner answers already cached for the accuracy and band checks (same pairs, same dates),
rerun 2026-11-08 from the cache with no network (`reach_crosscheck.py packed`, section 12.4). Errors are ours minus
TfL; in tolerance is `tfl_crosscheck.tolerance`, max(5 min, 20%), as a share of the compared pairs. "No trip" is a pair
TfL can do and the matrix cannot (255); it is not in the error figures. TfL dates: weekday morning Tuesday 2026-11-10
08:30, Saturday 2026-11-14 11:30, late evening 2026-11-10 23:30.

| Band, pairs | Matrix | No trip | Compared | In tolerance | MAE | Median abs error | Bias | Mean abs % | Median abs % | Bias % |
|---|---|---|---|---|---|---|---|---|---|---|
| weekday morning, 40 | TfL-only | 1 | 39 | 0.897 (35) | 6.8 min | 6 min | −0.1 min | 10.5% | 10.0% | −1.1% |
| weekday morning, 40 | all transport | 0 | 40 | 1.000 (40) | 4.7 min | 4 min | −3.9 min | 7.3% | 5.8% | −5.4% |
| Saturday, 18 | TfL-only | 6 | 12 | 0.750 (9) | 11.3 min | 7 min | +9.5 min | 16.6% | 12.8% | +14.7% |
| Saturday, 18 | all transport | 0 | 18 | 1.000 (18) | 4.4 min | 3.5 min | −0.8 min | 6.1% | 5.8% | +0.1% |
| late evening, 18 | TfL-only | 8 | 10 | 0.800 (8) | 8.8 min | 6.5 min | +7.8 min | 16.3% | 14.9% | +14.8% |
| late evening, 18 | all transport | 1 | 17 | 0.941 (16) | 6.1 min | 5 min | +1.8 min | 9.8% | 6.8% | +4.0% |

Weekday morning is 40 random pairs away from hubs; Saturday and late evening are 12 random pairs plus 6 that lost most
against weekday morning in the pilot, so they lean to hard cases and are small samples.

Pair by pair against the TfL-only matrix, weekday morning: 7.3% of pairs gain a trip, 32% get 5 or more minutes
faster, 2.9% get 5 or more slower (median 6 min). The slower ones cluster around Acton and Ealing: the TfL-only matrix
ran the Elizabeth line and Overground on even headways, the new one on their real timetables.

Street matrices against the hub matrix, where the hub's LSOA centre is within 0.5 km of the hub: cycle agrees on 99.7%
of 153,222 pairs (MAE 1.5 min), car on 99.5% of 154,814 (MAE 1.0). Walk agrees on 12%: the local hub walk matrix runs
at about 3.6 km/h (r5py's default), before the 4.8 km/h calibration; the new one runs at 4.8. Whether production's hub
walk matrix has the same old speed is not checked.

The real stack (local API and web, every flag on) found, and tests now pin: `find_areas` named every matrix minute
"on TfL timetables", `get_commute` kept the National Rail caveats and TfL source beside all-transport minutes, and a
street fact without `spread` broke the compact MCP answer.

Still not done: `get_commute` reads only the place's own mode from a matrix; its other modes stay straight-line
estimates. `networkReleaseId` still names the TfL network release; the rows' `matrixVersion` tells the matrices apart.

## 12. All England, exact pins, several pins, checks

Built 2026-11-08 by three streams, integrated the same day; nothing of it is in production. Every number below is
from the local copy (`ck_prodcopy`) or from cached reference answers.

### 12.1 All England (`CLOSE_KNIT_REACH_ENGLAND`)

Outside London the reach matrix is sparse and tiled. London's dense matrix, its loader and every London answer are
unchanged; England lives in new tables, because London's queries (`reach:bands`, `reach:order`) read `reach_matrix`
with no coverage filter and England rows there would break London's order.

- **Tiles.** A tile is a list of LADs. Its origins are its LSOAs; OSM, National Rail and BODS are cropped to the
  origins' box plus 60 km (`reach_tiles.py`, `osmium extract`, `feed_trim.py --box`); destinations are every England
  LSOA inside the crop. A pair is routed once, in the origin's tile. `feed_trim.py` drops trips with times at or past
  48:00 and skips tables left empty: R5 refused the whole BODS feed over both.
- **Sparse rows.** Per destination, only the origins within 120 min, as u16 indices into the England order
  (33,755 LSOAs, every England LSOA by byte order, the `ST_PointOnSurface` points of `etl_reach.py points`), plus a
  byte each for p10, p50, p90 (street modes: p50 alone). File format `CKR1` (`deploy/routing/r5/reach_rows.py`).
- **Tables** (migration `163-reach-england.sql`): `reach_order` (one England order per release), `reach_sparse_band`
  (mode, band, `matrix_version`, the tiles and `computed`: a bit per origin, most significant first) and
  `reach_sparse` (one row per destination). Modes `transit-all`, `walk`, `cycle`, `car`; no TfL-only matrix outside
  London. An origin outside `computed` has no answer yet, which is not the same as over 120 min.
- **Loader.** `etl_reach.py load-england <db> <points.csv> <tile>... --mode M --band B` merges the tiles by
  destination and replaces that (mode, band) in one transaction, after blocking checks (order, header hash, disjoint
  tiles, ascending indices, bytes, p10 <= p50 <= p90, self-pair 0, and a sanity gate: Piccadilly E01033661 to
  Stockport E01033947, transit 10-45 min, car 8-40). A load replaces the matrix: pass every tile at once.

API (`reach.py`), with the flag on (it needs `CLOSE_KNIT_REACH_ALL_TRANSPORT`, since England's transit carries
National Rail):

- A pin is read from London's dense row when its LSOA is in London's order, else from England's sparse row
  (`place_via` returns `coverage: "england"`). So a London pin's answer is exactly as before, and a pin just outside
  London gets London origins from England's rows. A London pin's commuters from outside London are only in England's
  rows; merging the two for a London pin is a later decision.
- `cells` holds the routed origins only: one outside `computed` is left out, so `get_commute` falls back to today's
  estimate for it and `find_areas` keeps it unverified, as a weak band's "no trip found".
- Exact pins blend the 4 nearest centres in England's order, so neighbours on both sides of the boundary count. A
  missing neighbour row falls back to snapping, as in London.
- `GET /api/v1/reach/meta?coverage=england` returns England's order (33,755 ids), points, bands and modes;
  `nationalRailOnly` is `[]`. `GET /api/v1/reach/rows/{id}?coverage=england` returns the row dense in England's order
  (base64-u8, length 33,755, about 140 KB of JSON) and `computed` (base64 bits). Both carry `coverage`. The default
  coverage is London, so the web map is unchanged; a non-London LSOA without `?coverage=england` is still a 404.
  The flag off: the same shapes with nulls and `withheld: ["reachEngland"]`, and no England SQL runs.
- Caveats: transit says the all-transport wording; cycling says it uses London's observed speed outside London too;
  driving says drives that leave about 60 km around the start are missing (the crop truncates car, below).
- Not done: the web map does not read England's meta yet, and the TfL `verifyUrl` beside an England fact points at
  TfL's planner.

Pilot: Greater Manchester (10 LADs E08000001-E08000010), 1,702 origins × 8,477 destinations, weekday morning Tuesday
2026-11-10 plus walk, cycle and car; local copy only; this Mac (Docker 10 CPU / 16 GB, R5 1.1.7, 5 workers).

| Step | Time | Peak RAM | Output |
|---|---|---|---|
| R5 network build (once per tile) | about 230 s | | cache 3.1 GB |
| R5 routing | 0.21 s per origin wall (London 0.3 s) | 12.26 GiB, the whole 12G heap | rows 29.5 MB |
| OSRM builds car / bicycle / foot on the crop | 414 / 366 / 737 s | 3.0 / 4.0 / 3.5 GB | 0.9 / 2.0 / 1.8 GB |
| OSRM tables car / walk / cycle | 32 / 43 / 27 s | 0.29 GB | |

| Mode | Pairs within 120 min | Median | In the database |
|---|---|---|---|
| transit-all weekday morning | 4.33M | 96 min | 26 MB |
| car | 13.55M | 66 min | 39 MB |
| cycle | 3.95M | 72 min | 11 MB |
| walk | 0.51M | 84 min | 1.5 MB |

- The 60 km buffer: 0.15% of transit pairs end in the crop's outer 10 km (0.75% in the outer 20 km), but 7.45% of car
  pairs (17.1%). Car needs a 150 km buffer or one England car graph (projected about 14 GB extract RAM, not measured).
- Sanity: 0 pairs over crow-fly speed limits (transit 150, car 130, cycle 30, walk 6.5 km/h); transit missing or
  more than 5 min slower than walking on 0.03% of 512,246 walkable pairs.
- Accuracy: **no door-to-door reference exists outside London yet.** The TfL caches hold no Greater Manchester
  points and Google was not called. R5's in-vehicle legs against published run times (Piccadilly to Stockport rail,
  Piccadilly to Altrincham Metrolink; departures 08:00 and 08:20, 2026-11-10): n = 4 legs, mean abs error 0.25 min,
  mean abs % error 3.1%, median abs % error 0%, bias +0.25 min, 4 of 4 within tolerance. That checks the timetable,
  not the door-to-door minutes.
- On the real local stack (2026-11-08): `/reach/meta?coverage=england` gave 33,755 ids with no point missing; the
  Piccadilly row gave Stockport 38 min (the loader's gate pair); `get_commute`'s code for a pin at Piccadilly station
  gave Stockport 34 min by transit (exact pin) and 24 min by car, about 0.2 s for the first call.
- Full England, projected from the pilot: about 17 tiles of about 2,000 origins; 15-23 h for 5 bands and 4 modes, run
  tile by tile and resumable; about 4-5 GB in the database (dense would be 27 GB); about 10 GB of disk at a time if
  each tile's R5 cache and OSRM builds (about 7 GB) are deleted after it. Keep each crop at or under about 370 MB of
  pbf: R5 filled its 12G heap on this one.

Commands for a full run (tile by tile; `E=~/data/aework/reach/england`, `R=deploy/routing`):

```sh
python3 deploy/tools/etl_reach.py points <db> $E/points-lsoa.csv
python3 $R/r5/reach_tiles.py $E/points-lsoa.csv $E/tiles/gm --name gm --lads E08000001 ... E08000010 --buffer-km 60
osmium extract -b <osmiumBbox> --strategy complete_ways ~/data/osm/england-261028.osm.pbf -o $E/tiles/gm/osm.pbf
python3 $R/feed_trim.py ~/data/aework/reach/feeds/rail/gtfs-national-rail-only.zip $E/tiles/gm/rail.zip --source rail --box <trimBox>
python3 $R/feed_trim.py ~/data/bods/itm_england_gtfs-2026-10-30.zip $E/tiles/gm/bods.zip --source bods-england --box <trimBox>
# per band, in area-explorer-r5:1.1.7: commute_r5.py reach --osm .../osm.pbf --gtfs .../rail.zip .../bods.zip \
#   --origins .../origins.csv --destinations .../destinations.csv --weekday 2026-11-10 --saturday 2026-11-14 \
#   --band $band --out .../full --max-memory 12G; then reach_pack.py --tile .../gm --order .../points-lsoa.csv --band $band
# OSRM v6.0.0 on the crop (car, bicycle, foot; CH, --max-table-size 10000), then:
python3 $R/reach_street.py --tile $E/tiles/gm --points $E/points-lsoa.csv --ods ~/data/aework/reach/dft/cgn0503.ods \
  --car http://127.0.0.1:15011 --bike http://127.0.0.1:15012 --foot http://127.0.0.1:15013
# after every tile, one load per matrix with all tiles
python3 deploy/tools/etl_reach.py load-england <db> $E/points-lsoa.csv $E/tiles/* --mode transit-all --band weekday-am
```

BODS's England feed already carries Metrolink and the other trams; adding TfGM's feed would duplicate Greater
Manchester's buses.

### 12.2 Exact pins (`CLOSE_KNIT_REACH_EXACT_PINS`)

A pin's minutes come from its exact point, not its area's centre. The 4 area centres nearest the point get weights
1/max(km, 0.05)²; per origin, a neighbour counts where its p50 has a trip; under half the weight with one, the cell is
255; p10 and p50 are the weighted means of the counted neighbours, p90 too unless a counted p90 is 255. For transit
every value is capped by a walk from the origin's centre to the point (straight line × 1.3, 80 m a minute) when that
walk is within the 120-minute cap. Walk, cycle and car (`paceModes`, since 2026-11-09, section 15.4) take no walk cap:
each counted neighbour at least `paceMinKm` (0.5 km) from the origin is scaled by the origin's line to the pin over its
line to that neighbour, so its pace carries over (with none that far, the plain mean stands). Every value is floored by the same line at the way's top speed (`floorMetresPerMinute`: walk 100, cycle 500,
car 1,900, transit 3,300 m a minute), so a far pin never reads faster than its way allows. A 255 stays 255 and a floor
past the cap is 255, so the bytes keep their 0-120 or 255 meaning (review of 2026-11-08). Half up, as Math.round.
`reach.pin_weights`, `reach.blend_cells` and `web/src/lib/reach.ts` (`reachPinWeights`, `blendReachRows`) do the same
sums on the points meta publishes (four decimals), pinned by the fixture's `exactPin`.

- Meta carries `pinBlend` (the rule's numbers), null with the flag off; `withheld` names `reachExactPins`.
- Browser: a tap with `at` fetches its neighbours' rows (LSOA ids only, as before) and blends them. After a reload
  `at` is null: the pin reads its area's row and says "Area centre".
- MCP: `place_via` returns `exact: true` and `blend` [{id, weight}]; `get_commute` says "from area centres to the
  pin"; `CAVEAT_EXACT_PIN` is added. Hubs keep their rule from section 6.

Measured 2026-11-08 against TfL Journey Planner point answers, fastest journey departing 08:30, weekday-morning
matrix; error is ours minus TfL. Station pins: 200 cached answers, Tuesday 2026-10-13. Place pins: 40 new answers
(40 calls with the team header), real places 0.2-1.0 km from their area's centre, Tuesday 2026-11-10.

| Matrix, set | Pairs | Method | MAE | Mean abs % | Median abs % | Bias | In tolerance |
|---|---|---|---|---|---|---|---|
| all transport, stations | 200 | snap | 4.14 min | 8.92% | 7.32% | −2.23 min | 0.945 |
| all transport, stations | 200 | exact | 3.98 min | 8.38% | 6.63% | −2.21 min | 0.965 |
| all transport, places | 40 | snap | 4.72 min | 9.31% | 9.10% | +0.82 min | 0.900 |
| all transport, places | 40 | exact | 4.42 min | 8.67% | 7.70% | +0.68 min | 0.950 |
| all transport, area centres | 40 | snap = exact | 4.65 min | 7.29% | 5.83% | −3.85 min | 1.000 |
| TfL-only, stations | 200 | snap → exact | 6.88 → 6.64 min | 13.83 → 13.08% | 9.35 → 8.09% | +1.72 → +1.67 min | 0.82 → 0.85 |
| TfL-only, places | 40 | snap → exact | 8.57 → 8.40 min | 17.19 → 16.75% | 12.27 → 11.50% | +5.42 → +5.30 min | 0.775 → 0.80 |

The gain is small (0.2-0.3 min, about half a point of %) and within noise on 40 place pairs; the matrix's own error
dominates. The blend is the only approach tried that is never worse than snapping on the whole sets, it needs no new
data, and the browser can run it sending only LSOA ids. Others tried (all transport, stations then places): last leg
to the nearest stop 4.4 min / 9.4% then 4.2 / 8.3% (needs bus stops the database does not hold); last leg to the
nearest rail station 5.4 / 11.6% then 4.5 / 8.6%; minimum over neighbours of matrix plus walk 4.2 / 8.8% then
5.1 / 9.6%; midpoint of the walking bounds 4.1 / 8.5% then 4.4 / 8.7%.

### 12.3 Several pins

Up to 3 pins, each with its own way, band and limit. For each area: `meetsAll` (every pin within its limit; 255
never is), `longest` (null when a pin has no trip), and `binding`: the pin with the fewest minutes to spare, a pin
with no trip first, the earlier pin on a tie. The fairest view keeps the areas that meet every limit whose longest
trip is within 10 minutes of the best (`FAIREST_MARGIN_MINUTES`), best first by longest, then the sum of trips.
`reach.combine_pins` / `reach.fairest` and `combinePins` / `reachFairest`, pinned by the fixture's `multiPin`.

- Map: the slider and the How/When chips edit the chosen pin; "Show: Within every limit | Fairest" with 2+ pins; the
  mask is a row of 0 (shown) or 255 painted at limit 0, so a slider move still writes only the areas that change.
  Hover: a line per pin, then "Pin 2 sets the limit: 8 min to spare" (or "Longest trip: Pin 1, 48 min").
- Address: `reachBand`, `reachMinutes` and `reachMode` hold one value per pin, or one value for all; `reachView=fairest`.
- MCP `find_areas`, with REACH_MAP on and 2+ timed places: `trips` on each area and `fairest` on the answer. Ranking is
  unchanged. Off: byte-identical. `trips` and `fairest` are gated on REACH_MAP, not a flag of their own.
- In a weak band a 255 is "no trip found": the map veils the area, find_areas keeps it as unverified. Neither calls
  it met.
- Real local stack (2026-11-08): MCP and the browser's code gave the same minutes for one pin and 3 origins (33, 44,
  55). The mask itself was not seen: the local stack has no area PMTiles. Not done: a persona check, a find-a-home
  skill step and an e2e spec for several pins; the MCP `mapUrl` does not open the map's reach with the same pins.

### 12.4 Errors in minutes and in percent

Every cross-check reports errors in minutes and in percent of the reference (`tfl_crosscheck.errors`): mean absolute
error (MAE), median absolute error, bias (ours minus reference), mean and median absolute percent error
(abs(ours − ref) / ref), bias in percent, the share in tolerance (max(5 min, 20%)) and the no-trip count. Section 11's
TfL table is the rerun with these columns. Rerun from TfL answers already cached, no network:

```
PYTHONPATH=api python deploy/routing/reach_crosscheck.py packed --band weekday-am \
  --pairs ~/data/aework/reach/pilot/accuracy/reach-crosscheck.csv --tfl-cache ~/data/aework/reach/pilot/accuracy/tfl-cache \
  --origins ~/data/aework/commute/origins-lsoa.csv \
  --packed tfl-only ~/data/aework/reach/packed --packed all ~/data/aework/reach/all-packed --out ~/data/aework/reach/accuracy-2026-11-08
# saturday and late-evening: --pairs pilot/bands-tfl.csv --tfl-cache pilot/bands-tfl-cache/<band>
```

### 12.5 Google check (`deploy/routing/google_crosscheck.py`)

A second reference beside TfL: Google Maps Platform Routes API `computeRoutes`
(`POST https://routes.googleapis.com/directions/v2:computeRoutes`, headers `X-Goog-Api-Key` and `X-Goog-FieldMask`).
Per route, origin LSOA point to destination LSOA point (the same points as the matrix and TfL), it compares our p50
with Google's first route, and TfL's cached answer with both where TfL is cached. It is a tool run by hand: nothing
reaches the product, so it has no flag; the key's absence is the switch.

- Modes: `transit` (TRANSIT, departing at the band's middle: 08:30, 12:30, 18:00, 23:30, Saturday 11:30, Europe/London
  turned into UTC), `walk` (WALK), `cycle` (BICYCLE), `car` (DRIVE, TRAFFIC_AWARE at 08:30 by default, the Pro SKU;
  `--drive-traffic unaware` uses Essentials). Google plans from 7 days back to 100 days ahead; the script stops before
  calling outside that.
- Pairs: `--pairs CSV` (the TfL check pairs reuse TfL's cache) or `--sample N` random pairs.
- Cost: `--max-calls` (default 100) caps the calls; cached pairs are free. The plan line prints the calls and the
  estimated cost (Essentials $0.005, Pro $0.010 a call, pricing read 2026-11-08, monthly free calls not subtracted).
- `--dry-run` prints the plan, needs no key and calls nothing. Without `GOOGLE_MAPS_API_KEY` a real run stops with
  "GOOGLE_MAPS_API_KEY is not set" before any call.
- Stored: raw responses only in `~/.cache/close-knit/google-routes` (outside the repo; a path inside it is refused),
  deleted after 30 days at the start of every run; an error answer (bad key, quota) is never cached. The per-route
  `google-<mode>-<band>.csv` holds Google minutes, so it is written into that cache and purged with it; `OUT/` gets
  only the `.json` summary (ours vs Google, split with and without rail on Google's route; TfL vs Google and ours vs
  TfL where TfL is cached). Never
  stored: Google minutes in our database, matrices or repo. Google never fills a gap or tunes a matrix; only our error
  statistics go on this page (DATA-LICENCES.md).
- Google's transit may route by National Rail: compare it with the all-transport matrix, not the TfL-only one. It is
  also the first door-to-door reference that could cover England outside London.

```
GOOGLE_MAPS_API_KEY=... python3 deploy/routing/google_crosscheck.py --mode transit --band weekday-am --date 2026-11-10 \
  --packed ~/data/aework/reach/all-packed --origins ~/data/aework/commute/origins-lsoa.csv \
  --pairs ~/data/aework/reach/pilot/accuracy/reach-crosscheck.csv --tfl-cache ~/data/aework/reach/pilot/accuracy/tfl-cache \
  --out ~/data/aework/reach/google-check
# street modes: --mode car --band any --packed ~/data/aework/reach/street/car --sample 100
```

Latest numbers: **not run.** There is no `GOOGLE_MAPS_API_KEY` on this machine (2026-11-08); the dry run plans 40
transit calls for the weekday-morning TfL pairs, about $0.20. Before the first real run the owner should reread the
Maps Platform terms on using Google content to create or improve other mapping data (the page did not load in full
here), and check the field mask (down to `transitLine.vehicle.type`) against a live answer.

### 12.6 Manual check against other planners, 2026-11-08

The 14 weekday-morning pairs (every third row of the 40 TfL pairs), checked by hand in a browser with no API key:
Google Maps, Traveline (traveline.info) and Citymapper, departing Tuesday 10 November 2026 at 08:30, the fastest
public-transport option each (Citymapper's cycle mixes left out). Only our error statistics are kept here; the
planners' per-route minutes are not stored in the repo. TfL's answers are for Tuesday 13 October 2026, 08:30.
Tolerance max(5 min, 20%).

| Ours (all transport) vs | Pairs | MAE | Mean abs % | Median abs % | Bias | Within tolerance |
|---|---|---|---|---|---|---|
| TfL | 14 | 5.5 min | 8.3% | 8.7% | −4.6 min | 14 / 14 |
| Google | 14 | 4.9 min | 7.1% | 5.1% | −4.4 min | 13 / 14 |
| Traveline | 14 | 6.3 min | 7.9% | 6.0% | −5.6 min | 14 / 14 |
| Citymapper | 14 | 3.1 min | 4.6% | 5.3% | −0.2 min | 14 / 14 |
| Median of the four | 14 | 4.1 min | 6.1% | 4.7% | −3.6 min | 14 / 14 |

The TfL-only matrix against the median of the four: 6.1 min, 9.0% / 8.3%, bias −0.1 min, 13 / 14.

Each reference against the median of the other three: TfL 3.1 min / 4.8% (bias +0.9), Google 2.6 min / 4.3% (+1.1),
Traveline 3.9 min / 5.5% (+2.6), Citymapper 4.5 min / 6.1% (−4.1). That spread is the floor any check can see.
Our all-transport matrix is about 4-5 minutes (about 5%) faster than TfL, Google and Traveline, and level with
Citymapper, which is itself about 4 minutes faster than the other three: the optimism is a modelling choice shared
with Citymapper (likely the walking speed or the transfer penalty), not noise. TravelTime's public map gives
isochrones, not a time per route, and National Rail plans station to station only, so neither was used here; a sample
of 14 is a spot check, not a measurement.

## 13. Production: the owner's preview (2026-11-08)

The site is public, so every reach flag stays unset (off) in `deploy/.env`. The owner sees the map through the preview
key (FLAGS.md `CLOSE_KNIT_PREVIEW_KEY`): `CLOSE_KNIT_PREVIEW_FLAGS=CLOSE_KNIT_REACH_MAP,CLOSE_KNIT_REACH_WEAK_BANDS,
CLOSE_KNIT_REACH_ALL_TRANSPORT,CLOSE_KNIT_REACH_STREET_MODES,CLOSE_KNIT_REACH_EXACT_PINS`, opened once per browser with
`https://getcloseknit.com/preview?key=<key>&reach=E01000001&team=1`. England is not loaded in production.

The London matrices go over as rows, not as a rerun: production's active routing release is the local copy's
(`net-2026-10-05-r5py-1.1.7-8ce30ba1`), so the rows fit as they are.

```
docker exec ae-pgold pg_dump -U postgres -d ck_prodcopy --data-only -t reach_matrix -Fc -Z 1 -f /tmp/reach_matrix.dump
# copy to /srv/close-knit-data/reach/ and compare sha256; migrations 161-163 come with ship.sh
C="docker compose -f docker-compose.yml -f docker-compose.prod.yml"
$C cp /srv/close-knit-data/reach/reach_matrix.dump database:/tmp/reach_matrix.dump
$C exec -T database pg_restore -U close_knit -d close_knit --data-only --single-transaction /tmp/reach_matrix.dump
$C restart api mcp
```

Check: without the cookie `/api/v1/reach/meta` says `available: false` with `order: null`; with it, `available: true`
and `cache-control: private, no-store`.

## 14. England from TTM 2023 (owner decision 2026-11-08)

Owner rule: when ready data exists, measure it against Google Maps and use it if the error is small; compute ourselves
only what is missing, and show a missing mode as missing. So England's reach rows come from TTM 2023 (University of
Glasgow, OGL v3, DATA-LICENCES.md) instead of a 15-23 hour R5 run of our own. London keeps its own matrix (five bands,
car and cycle, fresher timetables); a pin outside London moves every pin to England's matrix, which covers London too.

**Check against Google Maps** (first itinerary, Tue 10 Nov 2026 08:30; tolerance max(5 min, 20%); Google's answers stay
outside the repo):

| Source | Routes | MAE | Median abs % | Within tolerance | Bias vs Google |
|---|---|---|---|---|---|
| TTM 2023 public transport, outside London | 22 | 9.1 min | 10.7% | 19 / 22 | -3.5 min |
| TTM 2023 public transport, London | 11 | 5.9 min | 6.5% | 11 / 11 | -2.6 min |
| Ours, all transport, London | 14 | 4.9 min | 5.1% | 13 / 14 | -4.4 min |
| TTM 2023 walk | 10 | 8.7 min | 9.6% | 8 / 10 | -8.7 min |
| TTM 2023 bicycle (not used) | 9 | 14.7 min | 57% | 2 / 9 | +14.7 min |
| DfT JTS 2019 to the nearest GP, PT / car / walk (not used: no area-to-area times) | 12 each | 3.7 / 2.9 / 9.1 min | 18 / 39 / 22% | 10 / 9 / 6 | |

TTM against our London all-transport matrix, every origin to 400 sampled destinations (1.7M pairs, weekday morning):
MAE 3.8 min, median 3.9%, 98% within tolerance, bias +1.2 min. Both are R5.

**Conversion** (`deploy/routing/ttm_reach.py`, duckdb): one tile `ttm2023` with every England LSOA as computed, loaded
by `etl_reach.py load-england` with all its checks. TTM `am` (07:00-10:00) becomes `transit-all` `weekday-am`, `pm`
(21:00-24:00) `late-evening`, its p25/p50/p75 the p10/p50/p90 bytes; TTM walk becomes `walk`. 2011 LSOAs map to 2021
by ONS's exact-fit lookup (England: 31,584 unchanged, 1,828 split rows, 194 merged, 10 irregular): a 2021 pair is the
mean of its source pairs, kept when at least half have a time; split parts share their parent's times and centre.
121-150 minutes become 255. Cycle and car are not loaded for England, so the map shows them disabled there.

**API.** A band whose tiles are `["ttm2023"]` makes England's meta say so: departure `Weekday 07:00-10:00` /
`21:00-24:00`, attribution `ATTRIBUTION_TTM`, caveat `CAVEAT_MODEL_TTM`, walk caveat `CAVEAT_WALK_TTM`; `place_via`
adds `source: "ttm2023"`, so get_commute's basis and caveats name TTM. London's answers are unchanged.

**Web.** London's meta first. A tap whose LSOA is outside London's order hands every pin to the host
(`use-reach-entry.ts` `toEngland`), which loads `meta?coverage=england` and remounts the panel on it (key: orderHash);
rows then carry `&coverage=england`. A `reach=` link naming a non-London LSOA opens on England's meta. The panel stays on
England's matrix until reach closes.

**Production.** Behind `CLOSE_KNIT_REACH_ENGLAND`, in the owner's preview only (FLAGS.md `CLOSE_KNIT_PREVIEW_FLAGS`).

## 15. One map for England (owner decision 2026-11-08)

The owner asked for one map with no London-to-England switch, plus cycling, driving and every transit time across
England. This section is the one map; the data runs are below it as they land.

**API.** With `CLOSE_KNIT_REACH_ENGLAND` on, `meta?coverage=england` lists a band or mode as ready when England's
sparse matrix or London's dense one holds it (`one_map_matrices`; London's served transit matrix stands for England's
`transit-all`, a version both hold reads `eng+lon`). `rows/{id}?coverage=england` for a destination in London's order
takes London's own minutes for every London origin and England's for the rest (`_one_map_row`; `computed` gains the
London origins). A band only London holds answers London origins alone for a London destination, and
`available: false, reason: "not-loaded"` for one outside London. `place_via` (MCP, `get_commute`, `find_areas`) is
unchanged: a London pin reads London's dense row, as before.

**Web.** `use-reach-entry.ts` loads England's meta first and London's only when England's is not ready, so the map
never switches. A row that is not loaded shows "This time isn't ready here yet: try another", not a failure.
England's meta is about 270 KB compressed against London's 40 KB, asked for once per page.

### 15.1 England-wide runs (2026-11-08)

**OSM.** `osmium tags-filter england.osm.pbf w/highway w/route=ferry w/railway w/public_transport n/public_transport
n/railway=station,halt,tram_stop,subway_entrance r/type=restriction r/route=ferry` keeps what R5 and OSRM route on:
1.71 GB to 478 MB in 13 s. The Greater Manchester crop drops from 369 MB to 105 MB, so a dense tile fits R5's heap.
Against the unfiltered crop, weekday morning on GM's 14.4M pairs: reachable 4,328,559 vs 4,330,096; minutes changed on
0.57% of reachable pairs, mean change 0.007 min, max 11; R5 shards 4.0 min against 5.4.

**Tiles.** `deploy/routing/r5/england_tiles.py points-lsoa.csv --max 2200`: 23 tiles of whole LADs inside a region,
1,011 to 1,922 origins, 33,755 in all. `deploy/routing/r5/england_run.sh` runs one tile: transit (crop, trim, R5 for
every band, pack, delete the cache) or a street mode. Car tiles (`NAME-car`) take destinations within 150 km.

**Street modes** on England-wide OSRM graphs (CH, `--max-table-size 40000`), one profile served at a time:

| Graph | Build | Peak RAM | On disk | Tables, 23 tiles | Pairs within 120 min |
|---|---|---|---|---|---|
| foot (walk) | 31 min | 12.6 GiB | 7.3 GB | 28 min | 7.77M |
| bicycle (cycle) | 11 min | 11.4 GiB | 7.2 GB | 15 min | 60.5M |
| car | 8.6 min | 9.4 GiB | 4.0 GB | 20 min | 329M |

**Against Google** (first route, departing Tuesday 2026-11-10 08:30; car: the midpoint of "typically X-Y min"; answers
kept outside the repo and the database), outside London, tolerance max(5 min, 20%):

| Mode | Routes | MAE | Bias | Median abs % | Within | TTM 2023 on the same routes |
|---|---|---|---|---|---|---|
| walk | 10 | 7.6 | -7.6 | 10.1% | 9 | 8.7 min, 8 within |
| cycle | 10 | 5.2 | -3.6 | 17.4% | 7 | 57%, 2 of 9 within |
| car | 12 | 5.6 | -4.8 | 11.2% | 11 (11 inside Google's range) | none |

So England's walk, cycle and car are ours; TTM's walk is replaced.

### 15.2 Random addresses against Google (2026-11-08)

15 random place pairs per mode from `place` (1% sample, every region at least once; crow-fly walk 1-5 km, cycle
3-12 km, car 8-45 km), Google Maps in a browser, departing Tuesday 2026-11-10 08:30 (car: the midpoint of
"typically"); answers kept outside the repo and the database. Ours through `reach.place_via` (exact pins on; the
map's one-map row where it gives none), origin = the start's area centre, as on the map.

| Mode | MAE | Bias | Median abs % | Within | Area centre to centre: median %, within |
|---|---|---|---|---|---|
| cycle | 8.5 | -0.3 | 10.6% | 12/15 | 10.6%, 13/15 |
| walk | 11.3 | -8.9 | 13.8% | 10/15 | 14.3%, 12/15 |
| car | 9.9 | -9.8 | 23.2% | 7/15 (10 inside Google's range) | 18.5%, 8/15 (12 inside) |

What the worst routes show:
- Car is short on congested short trips (Cambridge, Hull, Gloucester, Southampton: 11-19 min under): the morning
  speed covers only the first and last 5 km.
- The exact pin's walk cap (the line at `DETOUR`) ignores rivers: Wallsend to Hebburn across the Tyne reads 44 min
  against Google's 93 (area 77).
- Cycling round a river: Saltash to Plymouth reads 103 min against 44 (the Tamar crossing).
- `place_via` (MCP) for a London pin reads London's dense row only: an origin outside London (Grays to Harrow by car)
  gets today's estimate, while the map's one-map row has 65 min. London walk and cycle hub pins keep the calibrated
  path, as before.

### 15.3 The same routes in other services (2026-11-08)

The 45 routes of 15.2, pin to pin, against the same Google answers (tolerance max(5 min, 20%)). Public OSRM and Valhalla
are the FOSSGIS servers (routing.openstreetmap.de, valhalla1.openstreetmap.de; Valhalla car with Tuesday 08:30 as its
time). Apple Maps, Bing Maps and Citymapper were read in a browser on Sunday night, so Apple's car is free-flow ("now"),
not Tuesday 08:30. Bing has no cycling, Citymapper no car, and Citymapper did not answer 4 walks and 7 rides in time.
TravelTime needs an API key (none here).

| Mode | Service | Routes | Median error | Within | Mean shift |
|---|---|---|---|---|---|
| Walk | Close Knit | 15 | 13.8% | 10 | −8.9 min |
| Walk | Public OSRM foot | 15 | 4.0% | 14 | +2.4 min |
| Walk | Citymapper | 11 | 5.4% | 11 | −2.8 min |
| Walk | Apple Maps | 15 | 5.9% | 14 | +4.3 min |
| Walk | Bing Maps | 15 | 11.5% | 15 | −6.4 min |
| Walk | Public Valhalla | 15 | 12.1% | 14 | −7.7 min |
| Cycle | Apple Maps | 15 | 4.5% | 15 | +0.8 min |
| Cycle | Public Valhalla | 15 | 5.8% | 15 | −2.8 min |
| Cycle | Close Knit | 15 | 10.6% | 12 | −0.3 min |
| Cycle | Public OSRM bike | 15 | 14.5% | 10 | +6.0 min |
| Cycle | Citymapper | 8 | 32.4% | 1 | +13.2 min |
| Car | Public Valhalla | 15 | 16.0% | 10 | −4.7 min |
| Car | Close Knit | 15 | 23.2% | 7 | −9.8 min |
| Car | Apple Maps (free-flow) | 15 | 31.4% | 4 | −15.1 min |
| Car | Public OSRM car | 15 | 33.9% | 4 | −14.6 min |

What it says: our walk engine is not the problem. The same OSRM foot profile, pin to pin, is within tolerance on 14 of
15 routes. We lose the accuracy in the area-centre origin and the exact-pin cap (15.2; the cap is fixed in 15.4). Our car is better than
free-flow OSRM, so the DfT morning factor helps, but it is still behind Valhalla's default speeds. Citymapper rides slowly
on purpose (about +30%).

### 15.4 Street pins at the neighbours' pace (2026-11-09)

The walk losses in 15.2 came from the pin blend, not the engine. Two cases:
- A river. Wallsend to Hebburn: the neighbours said 66-84 min, but the walk cap (the straight line × 1.3) cut it to
  44. Google says 93.
- A rural pin 3.3 km from its own area's centre, with the origin's own centre (0 min) among the 4 neighbours. The mean
  read 23 and the floor 33. Google says 62.

The rule now, for walk, cycle and car (12.2): each neighbour's minutes × the origin's line to the pin ÷ its line to
that neighbour. Neighbours under 0.5 km from the origin are left out, and there is no walk cap. Transit is unchanged.
The same 15 routes per mode against Google, through `reach.place_via`, origin at the start's area centre:

| Mode | MAE | Bias | Median abs % | Within |
|---|---|---|---|---|
| walk | 11.3 → 7.1 | −8.9 → −0.7 | 13.8% → 13.8% | 10 → 12 of 15 |
| cycle | 8.5 → 8.9 | −0.3 → −0.7 | 10.6% → 11.4% | 12 → 11 |
| car | 9.9 → 9.7 | −9.8 → −9.7 | 23.2% → 23.2% | 7 → 7 |

Tyne 44 → 77, the rural pin 33 → 64. Cycle and car trips are long next to the spacing of area centres, so the rule
barely moves them (one ride fell just outside tolerance: 50 → 43 against 54). The rest of the walk error is the origin:
public OSRM foot from the same area centre to the pin is within tolerance on only 10 of 15 (median 10.8%), against
14 of 15 pin to pin. The map's minutes are from each area's centre by design.

### 15.5 England car: county speeds and the delay free flow leaves out (2026-11-09)

Two changes in `deploy/routing/reach_street.py`:

- **A bug.** DfT's CGN0503d lists the two-tier counties (E10), not their districts (E07). 169 of 296 LADs (12,772 of
  33,755 LSOAs) found no speed, so both ends of the drive ran at free flow. `speed_area` now tries the LAD's own code,
  then its old code (Barnsley, Sheffield, North Yorkshire, Somerset changed theirs), then its county (the ONS
  ward/LAD/county lookup, `--counties`), then its region (only the Isles of Scilly).
- **A delay factor.** OSRM's car profile has no junction or signal delay. On the 15 random routes, Google's
  "typically" midpoint is 1.5 times OSRM's free-flow time. `CAR_DELAY_FACTOR` = 1.2 multiplies the whole morning
  time. A grid of 1.0-1.4 picked 1.2 on all 15 leave-one-out folds.

Offline, with public OSRM car from the start's area centre and our formula (which reads within about a minute of our
rows):

| Formula | MAE | Bias | Median abs % | Within |
|---|---|---|---|---|
| before | 9.8 | −9.8 | 23.5% | 7 of 15 |
| county speeds | 8.5 | −7.8 | 18.0% | 9 |
| county speeds, × 1.2 | 6.6 | +0.1 | 14.0% | 11 |
| public Valhalla, 08:30, pin to pin (15.3) | | −4.7 | 16.0% | 10 |

Other knobs did worse in leave-one-out: longer morning ends (`END_KM` 5 → 10) 20.6%, 7 within; a factor on the
free-flow middle only, 18.0%, 9 within. London's boroughs already had their own speeds, so for London the change is the
factor alone: its car rows were rebuilt with it (median 50 -> 60 min) and checked on 12 random London drives against
Google (3-20 km line, same departure): within tolerance 7 -> 11 of 12, bias −11.5 -> −2.7, all 12 inside Google's
"typically" range. The "before" row is the new minutes divided by 1.2.

**Measured after the rerun** (all 23 England car tiles, 2026-11-09, loaded into the local prod copy, read through
`place_via` with exact pins). The London-origin route (car-05) reads London's old rows and is left out, so 14 routes:

| Rows | MAE | Bias | Median abs % | Within |
|---|---|---|---|---|
| before | 8.8 | −8.8 | 20.8% | 7 of 14 |
| after | 6.5 | +1.0 | 15.5% | 10 of 14 |

The error now has two signs: long trips over motorways read slow (Yorkshire 44 km: 69 against 52), short town trips
still read fast (East 16 km: 26 against 38). One factor cannot fix both; a delay per junction or per urban kilometre
might. The 12 short GP drives from 15.2 (0.2-2.8 km) stay 12 of 12 within tolerance (MAE 2.4, bias −2.3).

### 15.6 England transit of our own against TTM 2023 (2026-11-09)

All 23 tiles ran every band (R5, National Rail + BODS; e12000004-02 needed `R5_MEMORY=14G`). On the 22 Google public
transport routes outside London (weekday 08:30, Google's first answer; ours and TTM's morning p50):

| Source | Answered | MAE | Bias | Median abs % | Within |
|---|---|---|---|---|---|
| ours | 19 of 22 | 8.3 | +2.0 | 6.2% | 13 of 19 |
| TTM 2023 | 22 of 22 | 9.1 | −3.5 | 10.7% | 19 of 22 |

Ours is closer on the typical route but misses more: three routes read "no trip" (one past the 120-minute cap, two
more that Google makes in about 100 minutes, in Liverpool and Cornwall), and six are off by 13-20 minutes, both ways (a 4 km
Sheffield trip reads 62 against 43). TTM stays the England transit layer until those are explained.

### 15.7 What the area centre alone costs (2026-11-09)

One engine for every answer (our England OSRM, free flow), so traffic and engine errors drop out. 1,500 random door
pairs per mode from FHRS places (walk 0.5-5 km, cycle 1-12 km, car 3-45 km line; about two thirds in London):
door to pin, against the product's sums (home area's point to the 4 centres around the pin, `pin_weights` +
`blend_cells`). Script `centre_artefact.py` in the session scratchpad.

| Mode | Median error | 90th pct | 99th pct | Within max(5 min, 20%) | Over 15 min |
|---|---|---|---|---|---|
| walk | 2.1 min | 6.0 | 13.5 | 93% | 0.7% |
| cycle | 1.2 min | 3.6 | 8.9 | 99% | 0.3% |
| car | 0.9 min | 2.5 | 5.8 | 100% | 0.1% |

- Unbiased (mean +0.2 to +0.8 min): a door on the near side of its area reads long, on the far side short.
- The spread grows with the door's distance from its area point. Walk: under 250 m, median 1.4 min; 0.5-1 km,
  6.5 min (64% within); over 1 km, 13.6 min (27% within). Car barely notices.
- The pin side costs almost nothing: the area point to the exact pin gives nearly the same errors (walk median 1.9).
- Outside London the area point is `ST_PointOnSurface`, not the homes' mean, and walk is worse there (median 2.8 min,
  85% within, 1.9% over 15 min).
- The tail is barriers: a car start 0.7 km from its area point that reads 67 min against 49 door to door.

Against Google the same routes miss by more (15.4-15.5: walk MAE 7.1, car 6.5), so for car most of the error is the
traffic model, not the area point; for short walks the area point is a large part of it.
