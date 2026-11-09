# Round 2 plan: honest signals first (2026-10-30)

Merged from the architect and product reviews of round 1.

## Where we are

| | CK+web | web-only | Gap | Target |
|---|---|---|---|---|
| Average (8 personas) | 6.5 | 6.25 | +0.25 | ≥ 7.5 and ≥ +1.5 |

- CK+web won 6, tied 2 and lost 0. There were no timeouts, and the slowest call took 12.9 s.
- Close Knit loses points through confident wrong signals, not missing data. In 6 of 8 runs the assistant had to override us with web data.
- The prod acceptance run (c121e343) had 9 FAILs:
  - **5 are real:** M3, M5, m6, M10 and P1-13.
  - **4 are already fixed in HEAD (#478, fc59f578):** m9, m15, guidance-instructions and guidance-skill-stale-phrases. They only need a deploy and a re-run.
- **Expected gain:** about +0.5 to +1.0. A +1.5 gap probably needs National Rail data, which is deferred.

## Rules for this run

- Scope is MCP, API, tool descriptions and playbook only.
  - No web UI.
  - No change to the scoring model shared with the web map; that needs a design board.
  - MCP-side ordering, labels, caps and nulls are allowed.
- No new licensed data source, no migration, and no flag turned on in prod.
  - FLAGS.md does not change: no workstream adds a restriction.
- **Test first.** Every fix starts as a failing unit test. When it shows on prod, it also gets a check in `agents/persona_checks.py` (owned by WS4 only).
- An honest "unknown" beats a confident wrong answer.
- Our own traffic: every prod call sends `X-Close-Knit-Team: 1` and names its MCP client `ck-<what>`.

## Step 0: deploy what is already merged

1. Deploy main (fc59f578 or later) with `ship.sh`.
2. Run `agents/persona_checks.py --cold`.
3. m9, m15, guidance-instructions and guidance-skill-stale-phrases must go OK. This is the baseline that WS4's new checks are measured against.

## Workstreams

Each source file belongs to exactly one workstream.

### WS1: find_areas, prices and overview truth

**Files:**
- `api/area_api/home_search.py`
- `api/area_api/repository.py`
- `api/area_api/flood.py`
- `api/tests/test_home_search.py`
- `api/tests/test_flood.py`

**1. A rail estimate never meets a must (P0)**
- In `_shortlist` (~745-756), a must component with `verified: false` gets `mustStatus: "unknown"`. Verified components get `met` or `failed`.
- Order the tiers verified-met, then unknown, then failed.
- An unknown area's score is capped below the worst verified area.
- `_meets` (1351) and `aheadBecause` / "inside the band (estimate)" (1377) no longer count estimates as met.
- When `emptiedBy` is a must place that dropped areas only on an estimate, bring them back through the existing `match_model.relax()` as the unknown tier. This keeps Linda's 193 coastal areas.
- Add a caveat telling the assistant to check the train time door-to-door on the web.
- `match_model.py` is not edited.

**2. budgetFit uses the same-type median (P0)**
- When `property_type` is set, `estimatedPrice`, `budgetFit` and the `budget` must filter (~834) use one figure, chosen in this order:
  1. the 12-month same-type `typical_price` when n ≥ 10;
  2. else the 36-month same-type MSOA median (a new column in `TYPE_PRICE_LEVELS_SQL`, `repository.py:487`);
  3. else the £/m² ballpark.
- The answer carries `priceBasis`, `geographyId` and `homeType`.
- Fetch typical prices for the whole candidate pool before the budget filter. This takes 0.57 s for 500 ids locally.
- Guard: a house figure below the flat figure at the same level steps up to the next level. This fixes **M3** (Lambeth 024E/034E).
- `get_area_overview` accepts `property_type`, so overview, find_areas and assess_listing quote one price.

**3. assess_listing without a floor area (P0)**
- When the floor area is missing and `same_type.usable`, compare against the same-type median price, with `verdictBasis: same-type-median-price` and a "not size-adjusted" caveat (2520-2525).
- With market=rent, there is no SDLT, HPI or purchase estimate.

**4. Street to town in search_places (P0, MCP side)**
- When WS2's payload has `placeMatched: false` and more than one street: `best` = null, `confidence: low`, `reason: town-mismatch`, and the candidates are listed with their towns.

**5. M10 flood source (FAIL)**
- `_get_flood_risk` (1620) sets `sourceId: ea-nafra2` and `sourceName` (a constant in `flood.py`), as `uk_hpi.py` does.
- Each share is labelled as % of homes or % of land.

**6. P1-13 overview size (FAIL)**
- Sources become compact: {release, sourceName, licence, sourceUrl}.
- Drop the metric duplicates in evidence, the null fields in priceTrend and `sourceVersion` from school rows.
- Keep at most 3 schools per phase.
- `detail: "full"` keeps the full form.
- Target: under 20 KB.

**Acceptance:**
- Failing-first tests in `test_home_search`, all green:
  - verified musts rank before rail-estimate ones;
  - an estimate must reads `unknown`;
  - a Winchmore-like fixture at £750k for a 3-bed house reads `over`;
  - a house is never priced below a flat in the same area;
  - no floor area gives a verdict against the same-type median;
  - rent has no SDLT;
  - search_places with a town mismatch gives `best` null and `confidence: low`;
  - the fixture overview is under 20 KB.
- `test_flood`: sourceName is present.
- `gate.sh --fast` passes.
- On prod: M3, M10 and P1-13 are OK, and so are WS4's checks `B1-unverified-must-tier`, `M3-budget-truth` and `M4-no-floor-area`.

### WS2: commute, venues, brands and streets

**Files:**
- `api/area_api/personal_places.py`
- `api/area_api/commute.py`
- `api/area_api/evidence.py`
- `api/tests/test_personal_places.py`
- `api/tests/test_commute.py`
- `api/tests/test_street_search.py`

**1. Rail estimate honesty (P0, M5 FAIL)**
- `get_commute` estimate rows (through `evidence.get_commute`) carry:
  - `estimate: true`;
  - `confidence: low`;
  - `range: [low, high]`;
  - a breakdown {walkToStation, wait, onBoard, change}.
- `low` = walk to the nearest national-rail `place_station`, plus 5 min, plus km×1.2/80 km/h.
- The `estimate_minutes` formula stays the same; the web match model shares it.
- `commute.py:155`: set `nationalRailNotModelled` on areas whose station mixes TfL and national rail too (Peckham/Thameslink), not only on areas with no TfL at all.

**2. Street in the wrong town (P0)**
- In the unmatched-place fallback of `evidence.py` (2633-2637; order at 535), sort streets by distance to the resolved place (Eastbourne).
- Set `placeMatched: false`.
- Return each street's town and `postcodes[]`.
- WS1 turns this into `best` null.

**3. Brand nearest (P0)**
- `personal_places.py:96-103` also reads the unified `place` table: category supermarket, confidence ≥ 0.6, excluding Travel Money and bank.
- Expected: M&S at Angel in about 3 min, not 17.5.

**4. Closed or unknown venues (P0)**
- First, trace why Crystal Palace NSC (CPNSC) matches as a swimming venue with an empty sport tag (`any_of`).
- Then drop venues whose already-loaded OSM tags mark them disused, abandoned or `opening_hours=closed`.
- Every venue carries `facilitiesVerified: false` and the caveat "status and pool length unknown, check with the operator", unless OSM gives a length.

**Acceptance:**
- Failing-first tests, all green:
  - an estimate row has a range and a breakdown, with no exact claim;
  - a mixed TfL and national-rail station sets `nationalRailNotModelled`;
  - an unmatched town ranks streets by distance with `placeMatched: false`;
  - brand nearest reads the unified table;
  - a disused venue is not matched.
- `gate.sh --fast` passes.
- On prod: WS4's M5 (rewritten), `m4-street-town`, `m11-brand-angel` and `venue-unverified` are OK.

### WS3: café shares, guidance and playbook

**Files:**
- `api/area_api/custom_criteria.py`
- `api/area_api/guidance.py`
- `agents/claude/plugin/skills/find-a-home/SKILL.md`
- `api/tests/test_custom_criteria.py`
- `api/tests/test_guidance.py`

**1. A zero sample never reads 1.0 (P0)**
- `area_values` returns `sample` (a+b of the carrier) and `carrierCounts`, with counts taken from the level the value came from.
- On the MCP paths (`evaluate` / `_evaluate_values`, and whatever function `_match_rows` uses for custom criteria), the value is null when the carrier sample is below `SHARE_MIN_PLACES` (5).
- Nulls are not ranked, so there is no flat 51st percentile.
- The map rollup (line 906) and the formula stay as they are.
- If a `home_search.py` call site needs a new argument, WS1 adds that one line.

**2. Guidance and skill**
- An unknown must means "verify the train on National Rail or TfL door-to-door".
- Compare door-to-door times with door-to-door times, never with time on the train.
- Before a must around a venue, check that it is open and its facilities on the web.
- `typicalPrice` is the type's price; `priceBasis` tells which figure it is.
- A null share means too few places, not "none".
- Keep the stale-phrase checks green.

**Acceptance:**
- Failing-first tests, all green:
  - a 0:0 LSOA with an MSOA at 1:0 gives null in MCP output;
  - the map value is unchanged;
  - `test_guidance` covers the new lines.
- `gate.sh --fast` passes.
- On prod: WS4's stricter M6 and the guidance checks are OK.

### WS4: prod checks and re-run

**Files:**
- `agents/persona_checks.py`
- `api/tests/test_persona_checks.py`

**1. New checks**

Write them first and confirm they FAIL on the current prod.

| Check | Workstream | What it tests |
|---|---|---|
| `B1-unverified-must-tier` | WS1 | Canary Wharf transit ≤ 45 must: no `unknown` area above a verified one; no top-5 area `met` on an estimate (article-reader and relocator cases) |
| `M3-budget-truth` | WS1 | £750k, 3-bed house: no `within` area whose same-type typical price is over budget |
| `M3-one-typical-price` (extended) | WS1 | Same type gives the same price in overview, find_areas and assess_listing |
| `M4-no-floor-area` | WS1 | E18 2NS, £740k terraced: about +2%, not +21.7%; `verdictBasis` present |
| `M5` (rewritten) | WS2 | Eastbourne: estimate true, range covers 85-105, breakdown present |
| `m4-street-town` | WS1+WS2 | "Broadview Close, Eastbourne" is never TN25 with high confidence |
| `m11-brand-angel` | WS2 | M&S nearest to Angel ≤ 5 min |
| `venue-unverified` | WS2 | The CPNSC pool answer carries `facilitiesVerified: false` or is dropped |
| `M6-indie-cafes` (stricter) | WS3 | FAIL on any value with counts 0:0 and carrier sample < 5 |

**2. Rewritten checks**
- **m6:** the nearest park is in PARK_KINDS, ≥ 2 ha and not a cricket club; expect Beckenham Place Park. This was a wrong expectation, not a bug.
- **M10 and P1-13:** unchanged.

**3. After WS1-WS3 merge and deploy**
- Run `persona_checks.py --cold` with team headers. All 9 old FAILs and all new checks must be OK.
- Then run round 2 with identical user replies in both arms.

**Acceptance:**
- `test_persona_checks` is green.
- The pre-fix prod run shows the new checks FAILing; the evidence goes to `persona-runs/2026-10-30-r2/`.
- The post-deploy `--cold` run is all OK, or each remaining FAIL is listed with its cause.

## Order

1. Step 0.
2. WS4 writes the checks, with a red prod run.
3. WS1, WS2 and WS3 run in parallel, tests first.
4. Interfaces between workstreams:
   - WS2 → WS1: `placeMatched`;
   - WS3 → WS1: an optional call-site argument.
5. Merge, ship, run `--cold`, then round 2.

## Deferred

| Item | Why it waits | What it needs |
|---|---|---|
| National Rail in R5/OTP; a fastest-direct station→terminal table | New licensed source | RDG/NRDP CIF or GTFS terms check, owner yes to register, R5 rebuild and routing batch |
| Pool status and length; GP accepting patients | New sources | Operator or NHS data and a licence |
| Hand-kept `venue_overrides` (CPNSC closed) | Needs a new table (migration) and an owner call on manual data | Owner decision |
| New `estimate_minutes` formula; crime-must weight | Shared with the web match model | Design board and owner |
| Implicit affordability weight 0.41-0.61; importance-tightened bands; 800 m walking buffer for custom criteria | Shared scoring | Design board |
| Café share formula on the map | Shared with the web layer | Design board (MCP nulls ship now) |
| Fixed `rankBasis`, no score-0 areas, `likedAreas` status | Not a confident-wrong signal | Round 3, MCP side |
| Schema leniency (`factor: affordability`, `must_haves` list, brand list as OR, default watch name, `q`/`query`, `area_ids`, outcode + street in assess_listing) | Usability, not correctness | Round 3 |
| `webChecks[]`, `standouts`, street crime contrast, distinct titles for same-named LSOAs | New output features | Round 3, product pass |
| Highams Park 47 vs ~35 min (Overground wait); M2 rewrite to cover every route | ETL/R5 frequency batch | Separate batch |
| `londonChange` null outside London; `evaluate_custom_criterion` region limit (m3); `find_similar_areas` keeps pins; Rightmove sort, second outcode, OpenRent cap | Minor | Round 3 |
| Asking rents; per-home EPC, lease and service charge; admissions outside London | Partnership or licence | Default-off flags `CLOSE_KNIT_PORTAL_LISTINGS`, `CLOSE_KNIT_EPC_PER_HOME` and `CLOSE_KNIT_LA_ADMISSIONS_ALL` stay off |
| Landlord pack, night-time crime, first-time buyer tools | New sources and scope | Owner |
| A third arm "web without shell" | Process change | Next run's harness |

## Notes for the owner (no blocker)

- The MCP `budgetFit` will differ from the web Budget row until a web board.
- The rail estimate is shown as `unknown` plus a range, not hidden.
