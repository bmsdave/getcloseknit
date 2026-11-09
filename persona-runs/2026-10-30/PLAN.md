# Close Knit MCP fix plan, 2026-10-30 run (tech lead merge)

Inputs: the architect plan and the product plan built from the 2026-10-30 persona runs (`SUMMARY.md` plus 8 transcripts, average 5.9/10).
Product order: **the shortlist obeys hard rules, then it ranks, then its numbers agree with the deep-dive tools**.

Scope rules for this run:
- API, MCP, tool-description and playbook changes only. No web UI.
- No new data source or licence. No DB migration: precomputed results go into the existing `release_artifact` table (migration 128).
- No new restriction, so FLAGS.md is unchanged. No flag is turned on in prod.
- Each item ships with a unit test and a prod MCP acceptance check.

Prod checks go to `/mcp` with header `X-Close-Knit-Team: 1` and client name `ck-persona-check`, through the WS4 harness. Results are saved to `persona-runs/2026-10-30/acceptance.json`.

Owner decisions: the owner said "no questions, run to the end". The tech lead made these calls (listed so they can be reversed):
- National Rail-only areas under a must are judged on a labelled rail estimate. They are kept only when the estimate fits, and are marked `verified:false`.
- The budget sorts after the user's priorities of equal importance. The default importance stays 5, and the band edges are unchanged.
- There is no automatic default region. `regions` is a new parameter, and an England-wide search carries a caveat.
- The flood `highestBand` rule is kept, and new sibling fields explain it.

## File ownership (no file is in two workstreams)

| WS | Owns (edit only these) |
|---|---|
| WS1 places-engine | `api/area_api/personal_places.py`, `match_model.py`, `commute.py`, `custom_criteria.py`, `release_build.py`, new `nearest_grid.py`; tests `test_personal_places.py`, `test_match_model.py`, `test_commute.py`, `test_custom_criteria.py`, new `test_nearest_grid.py`, new `test_release_build.py`, `match_contract_fixtures.json` |
| WS2 shortlist-and-numbers | `api/area_api/home_search.py`, `repository.py`, `toolspec.py`, `tools.py`, `similarity.py`, `flood.py`, `contract_aliases.py`; tests `test_home_search.py`, `test_flood.py`, `test_zones_similarity.py`, `test_places.py`, `test_tools.py`, `test_contract_aliases.py`, `test_openapi_contract.py` plus its recordings |
| WS3 guidance-and-small-tools | `api/area_api/mcp_server.py`, `school_rank.py`, `guidance.py`; `agents/claude/plugin/skills/find-a-home/SKILL.md`, `references/{interview,listings,monitoring}.md`, `agents/claude/plugin/.claude-plugin/plugin.json` (version bump); tests `test_mcp_http.py`, `test_school_rank.py`, `test_guidance.py`, `test_call_notes.py` |
| WS4 acceptance-harness | new `agents/persona_checks.py` (cloned from `agents/smoke_mcp_http.py`), `persona-runs/2026-10-30/acceptance.json` (output) |

### Interface contract between WS1 and WS2

WS2 codes against these names. WS1 must emit exactly these:
- **Place row and component fields.** `quality: 'fallback'` and `nationalRailEstimate: true` mark a National Rail-only area scored on the rail estimate. `nationalRailNotModelled` stays as it is. `basis: 'rail-estimate' | 'straight-line'` is set on fallback rows.
- **Must result.** An NR-only area whose estimate is over the limit gets `unmetLimits` `place:<id>:outside`. An area kept on an estimate gets `verified: false` on its place factor.
- **Place timeout.** If a place query hits the statement timeout, `place_rows` logs it and returns no rows for that place. It never raises a raw psycopg error. WS2 then reports it in `notScored` with the cause `timeout`.
- **`get_commute` payload.** Each place gains `estimate: bool` and `reason: 'outside-routing' | None`. `modes.*` hold estimates instead of nulls. Each route gains `waitMinutes`, `origin: {kind:'msoa-centre', geographyId}`, `representative: bool` and `exampleTotalMinutes`. `legs` is omitted when `representative` is false. Path coordinates stay in the reader payload; WS2 strips them in the MCP tool.
- **Custom criteria.** A custom criterion row may carry `carrier: 'msoa'` and `quality: 'fallback'`.

Merge order: WS1, then WS2, then WS3 and WS4, then one `gate.sh --fast`, then ship.

---

## WS1: places engine, must places and cold loads (P0 blockers first)

1. **B1: a must place always filters.**
   - **Bug:** in `match_model._score_area` (around line 530), an NR-only must at fit 0 adds a weight of 0 to `missing`. The area is neither excluded nor penalised, so it scores 96–100 with `fitKind 'out'`.
   - **Rail estimate:** `personal_places.rail_estimate_minutes(km, station_walk)` = walk to the nearest NR station + 5 min wait + km × 1.25 / 40 km/h × 60. For NR-only areas, `place_rows` takes `min(TfL routed, rail estimate)` with `quality:'fallback'`, `nationalRailEstimate:true` and `basis:'rail-estimate'`.
   - **Must rule:** delete the `missing += weight` branch for musts. The must is applied to that value: over the limit means excluded (`place:<id>:outside`); a fit means kept with `verified:false`.
   - **get_commute:** `commute.area_commute` adds a `modes.rail` entry for these areas (`estimate:true`).
   - **Web:** the web model does not mirror `nationalRailNotModelled`, so `match_contract_fixtures.json` is updated only if a fixture covers this case.
   - **Test:** `test_match_model.py`, an NR-only area at 84 TfL minutes with estimate 39 under must 35 is excluded with `unmetLimits == ['place:…:outside']`. An estimate of 30 is kept with `verified False`. `test_personal_places.py` checks the estimate value for a known distance.
2. **B2: brand, sport, pool and park nearest search without timeouts.**
   - **New `nearest_grid.py`:** a generalised `custom_criteria._Grid` (adaptive cell of about sqrt(bbox/n), no 5 km cap, `max_metres` default 15 km). `custom_criteria` imports it from there.
   - **Two-step lookup:** `personal_places._nearest` first selects the matching points with `kind = ANY(...)`, the brand/name `LIKE ANY` and the sport filter (btree `place_amenity_kind_brand_idx`), then computes metres from the cached `area_points` on the grid. Parks keep polygon distances in SQL.
   - **Brand OR (M9 part):** `brand_patterns` splits "M&S or Waitrose" and "M&S, Waitrose" into a union of patterns.
   - **Swimming:** `sport=swimming` also matches `kind=pool`.
   - **`commute.local_places`** uses the same matching.
   - **Timeout:** a place query that times out returns no rows, per the contract above.
   - **Test:** new `test_nearest_grid.py` compares random points with brute-force haversine and requires the same nearest id. `test_personal_places.py` covers a brand OR, swimming including pools, and a timeout giving empty rows.
3. **Cold-cache warm-up (precompute, survives deploys).**
   - **Precompute:** England-wide nearest results go into `release_store.cached(..., payload=True)`. `release_build.derived()` gains tier-0 tasks for every `CATEGORY_KINDS` key plus park, step_free and `area_points`. `deploy/ship.sh` already runs tiers 0 and 1 before the restart.
   - **Cache key:** it drops the scope. England is computed once and the scope is filtered in Python.
   - **Test:** new `test_release_build.py` asserts the tasks are listed.
4. **A4: `top_school` cold.** `_nearest_school` uses the grid over `school_points`, top N per region, and computes only the regions in the call's scope. Precompute N ∈ {10, 20, 50, 100} × phase in tier 0. **Test:** grid result equals the KNN result on a fixture.
5. **M5: long-distance estimates.**
   - **Transit estimate:** `estimate_minutes` runs at 30 km/h for the first 15 km and 75 km/h beyond, plus 10 min interchange beyond 40 km, with `basis:'straight-line'`.
   - **Outside the routing:** `area_commute` returns walk, cycle, car and transit estimates with `estimate:true` and `reason:'outside-routing'`, instead of all nulls.
   - **Test:** Eastbourne to Clapham Jn ≤ 110 min, Worthing to Clapham Jn ≤ 100, London pairs unchanged within ±1 min.
6. **M2: the commute route agrees with the headline (API only).**
   - **Waits:** per route, `waitMinutes = totalMinutes − sum(legs)`, placed on the first transit leg. The route also carries `origin:{kind:'msoa-centre', geographyId}` and `exampleTotalMinutes`.
   - **Representative flag:** `representative:false` when |route − headline| > 8 min or > 25%, with a caveat. `legs` is then omitted and only the line names stay.
   - **Test:** `test_commute.py`, legs summing to 23 against a total of 38 give `waitMinutes 15`. A 15-minute gap gives `representative False` and no `legs`.
7. **m6/m7: nearest park.** `AREA_PARK_SQL`'s `nearestPark` takes kind in (park, common, nature-reserve) and at least 2 ha. `nearestGreenSpace` keeps any. **Test:** a fixture where a 0.33 ha shrubbery is skipped.
8. **M6: `indie-cafes` with no data.**
   - **Fix:** when an LSOA's A+B < 3, use its MSOA's counts with `carrier:'msoa'` and `quality:'fallback'`.
   - **Unchanged:** the base formula and the map layer.
   - **Test:** an LSOA with 0 cafés and an MSOA with 6 independent and 2 chain cafés gives 0.75 `fallback`.

**WS1 acceptance (prod MCP):**
- B1, Priya: `find_areas(market rent, max_budget 2300, bedrooms 1, places=[{Canary Wharf from search_places, mode transit, max_minutes 35, must true}], priorities=[crime 4])` returns no area with a place factor at `fitKind 'out'` or `rawValue > 35`, and no Bexley area with `verified:true`.
- B1, Aisha & Dan: `find_areas(buy 750000, 3-bed, places=[{Liverpool St, transit, max 40, must}])` returns no Coulsdon.
- B1, Marco: `find_areas(rent 2800, 1-bed, places=[{51.5306,-0.1239 KX, transit, max 25, must}])` returns no Crayford, Sutton or Orpington.
- B2, cold process right after ship: `find_areas(buy 650000, 2-bed, places=[{supermarket, brand 'Waitrose or M&S', walk 15}])` gives ≥1 area in < 15 s.
  - The same with `{sports_club, sport 'swimming', car 20}`, and with `{pool}` and no boroughs, each < 15 s.
- A4: `find_areas(..., places=[{top_school 100, school_phase primary, walk 15}])` cold < 10 s.
- M5:
  - `get_commute(<Eastbourne LSOA>, [Clapham Junction])` gives `modes.car.minutes` and `modes.transit.minutes` not null, with `estimate:true` and transit between 70 and 110.
- M2: `get_commute(uk:lsoa:E01004394, [Liverpool St])` passes when, for every route, either `representative:false` or legs + `waitMinutes == totalMinutes`. Every route has `origin.kind`.
- m6: `get_area_overview(<Beckenham LSOA>)` gives `nearestPark` Kelsey Park. `get_area_overview(<Peckham LSOA>)` gives Peckham Rye Park.
- M6: `evaluate_custom_criterion(indie-cafes, area_ids=[5 Priya LSOAs])` is not null for ≥ 4 of them.

---

## WS2: shortlist, prices and tool surface (`home_search.py` hub)

Work in this order:

1. **B1/M5/B2 surface.**
   - **`_place_caveats`:** the NR text becomes "minutes are a rail estimate (National Rail not in the timetable data); check the train". When a must sits on a fallback row, the caveat says "must applied to a straight-line estimate".
   - **Pack field:** `unverifiedMust: n`.
   - **`_get_commute`:** `commute_confidence` returns `low` for estimate places. Coordinates and paths are stripped from the MCP answer; REST keeps them.
   - **Timeout:** a timed-out place goes to `notScored` with the cause `timeout`, and the caveat names the place.
   - **Test:** `test_home_search.py`.
2. **A3/P0-7: the `schools` range layer.** A range on `schools` with no rows in the active release raises a typed `MalformedQuery` that names `places=[{top_school:N}]` / `places=[{school:{…}}]`. `schools` comes out of the `RangeInput`, `list_metrics` and `get_area_metric` descriptions; the `FACTOR_LAYERS` key stays. **Test:** fake reader with no rows raises an error that names `top_school`.
3. **M1/P0-3: the shortlist ranks.**
   - **(a) Budget order:** `budget_importance` defaults to `None` (weight as 5), and the budget sorts after the user's criteria of equal importance.
   - **(b) Borough cap:** with no zones, at most `ceil(top_n/4)` areas per LAD (2 of 8). With 2–3 boroughs, at least one per borough when it scored, plus `zoneCounts`.
   - **(c) New area fields:**
     - `standing` (0–100 from `_standing`): the existing value is exposed, and the formula is unchanged.
     - `meets: "4 of 5"`.
     - `aheadBecause`: up to 2 short strings from component percentiles.
   - **(d) New pack fields:** `zeroedBy` with a caveat when every score is 0, and `rankBasis:'standing'` when ≥3 areas tie.
   - **(e) Description:** present by `rank`, never by `score`; a deal-breaker range needs `must:true`.
   - **Test:** crime 5 with no budget_importance puts crime at `criteria[0]` and the budget weight < 0.3. 10 cheap areas in one LAD give ≤2. 7 tied areas give distinct `standing`. Also `zoneCounts` and `zeroedBy`.
4. **M8/P0-6: regions.**
   - **Parameters:** `FindAreasInput.regions` (E12 codes or names resolved via `scope.parse`, plus `england`) and `exclude_boroughs` (reusing `_expand_excluded`).
   - **Plumbing:** `scope.current(args.regions)` reaches `load_match_evidence(profile, served)` through `ToolContext.load_match_rows(profile, served=None)` (`toolspec.py`, `repository.py`).
   - **England caveat:** with no zones and no regions, "Searched all of England; pass regions to narrow".
   - **`top_school`** ranks within the served regions. The area entry gains `nearestTopSchool:{name, urn, rank, minutes}`.
   - **Test:** fake reader asserts `served.regions == ('E12000008',)`.
5. **M9 and m5: place inputs.**
   - **`any_of`:** `PlaceInput.any_of: [{latitude, longitude, label}]` (2–3) builds `{"kind":"any-of","points":[…]}`, and each area reports which point it counted.
   - **`center`:** `PlaceInput` accepts `center:[lng,lat]`, the shape `search_places` returns.
   - **Measure ids:** `SchoolMeasureInput` accepts the `rank_schools` measure ids.
   - **Validation hints:** errors from `tools.py` around line 658 become one-line, per-field hints ("unknown field 'metric'; did you mean 'factor'?").
   - **Test:** `_place` builds an any-of target. `test_tools.py` checks the hint text.
6. **M11/m4: `search_places`.**
   - **Venues:** a new block of ≤5 `place_amenity` rows matched by name with ILIKE (length capped, `search_text.normalise_query`), carrying lat/lon, kind and sport. `_best_place` takes an exact venue name.
   - **Fallbacks:** an unknown postcode falls back to `postcode_civic`, or the reason names the postcode release. `query` is accepted as an alias of `q`.
   - **Ranking:** a station-like query ("Liverpool St") ranks a station above an address. Area hits carry their `uk:lad`.
   - **Test:** `test_places.py`.
7. **M4/P0-4: like-for-like listing check.**
   - **`_price_check` ladder:** same-type £/m² in the LSOA, then the MSOA (n≥10 with floor area); then same-type median price and p25–p75 in the LSOA, then the MSOA (n≥10, `basis:'same-type-price'`); then all types.
   - **All-types fallback:** gives verdict `indicative-only`, never below/above-local, with a caveat.
   - **Test:** an SE15 4QY fixture (flat, 30 sales, 6 with floor area) gives `comparedWith.propertyType 'flat'`, basis `same-type-price`, and £525k `in-line`.
8. **M3/P1-2/P1-3: one typical price.**
   - **`typicalPrice`:** one figure, `{value, n, windowMonths, geographyId, propertyType}`, defined as same type when given, last 12 months of Land Registry sales, narrowest LSOA→MSOA with ≥10 sales. It is an area figure, never a home's value. `get_area_overview`, `assess_listing`, `get_home_prices` (`tools.py`) and `find_areas` all quote it under that name.
   - **`ballpark`:** the £/m² × floor area figure, which only drives `budgetFit`. A caveat names the difference when the two differ by more than 15%.
   - **House buyers:** `property_type` house or flat in `find_areas` uses the same-type band from `area_type_price`, via a new type-band loader in `repository.py`.
   - **Test:** for one LSOA, three tools give the same `typicalPrice`. A house ballpark is ≥ the flat ballpark.
9. **M7: `find_similar_areas`.**
   - **New inputs:** `cheaper_by_percent` (default 15), `max_budget` and `bedrooms`. `not_worse` defaults to crime (no more than 10 percentile points worse) when cheaper is set.
   - **Titles:** `title` comes from area_lookup (`similarity.py`, `home_search.py`).
   - **Test:** `test_zones_similarity.py` drops a 5%-cheaper area, keeps a 20%-cheaper one, and drops a worse-crime area.
10. **M10/m8: flood.**
    - **New sibling fields** next to the unchanged `highestBand`: `highestMappedBand` (any share above 0), `atRiskShare` (low+medium+high) and `highestBandRule:'covers ≥1% of land'`.
    - **Envelope:** `_get_flood_risk` strips the envelope keys from `value`, uses `release_sources()`, and adds `checkUrl` (the GOV.UK long-term flood risk service, a link only).
    - **Overview and listing check:** a `flood` line in `get_area_overview` and `assess_listing`, from existing data.
    - **Test:** `test_flood.py` with high 0.82% and medium 0.04% gives `highestMappedBand 'high'` and `atRiskShare 0.0086`.
11. **m2/P1-9: rent honesty.**
    - **Fields:** `averageMonthlyRent` with `carrier:'lad'`. The old `medianMonthlyRent` stays as a `contract_aliases` alias for one release.
    - **Confidence and sources:** confidence `medium` when a borough figure stands for an LSOA; sources come from `release_sources`.
    - **Overview:** `get_area_overview(market='rent')` leads with the rent block.
    - **Test:** `test_home_search.py` and `test_contract_aliases.py`.
12. **Small items.**
    - **m1, slug and wording:** the slug uses `re.sub(r"[^a-z0-9]+","-")`, and a plural helper fixes "1 bedroom".
    - **m3, custom-criterion links:** the map link has no `FRESH_PROFILE` and no `layer=crime`; area links use `layer=custom:<id>`. Best and worst come from the region of the first `area_ids`.
    - **m13, ambiguous street:** `get_home_prices` with a fragment whose candidates all share one LSOA returns `areaPrices` with `home:null` (`tools.py`).
    - **m14, titles:** `title` is filled on similar-area entries and on the assess_listing `area`.
    - **#4/P1-4, portal filters:** `portal_links`, `get_listing_search_links` and `build_watch_spec` take `property_type` (house/flat/bungalow/any): Rightmove `propertyTypes`, Zoopla `property_sub_type`, OnTheMarket `prop-type`. When a portal has no such filter, the answer says so.
    - **P1-13, payload size:** the overview `priceTrend` defaults to 24 quarterly points, with monthly points via `detail='full'`.
    - **Tests:** one per item in `test_home_search.py`, plus `test_tools.py` for m13.
    - **OpenAPI:** the recordings are refreshed for the new fields.

**WS2 acceptance (prod MCP):**
- **Shortlist, M1:** `find_areas(buy 450000, 2-bed, priorities=[{crime,5},{station-access,4}])` with no boroughs passes when:
  - no LAD appears more than twice;
  - `criteria[0].kind != 'budget'`;
  - every area has `standing` (≥4 distinct values) and `aheadBecause`.
- **Shortlist, M8:**
  - `find_areas(buy 350000, 2-bed, regions=['london'])`: every geography is E09-borough, with no Cumbria, Durham or Teesside.
  - `find_areas(…, regions=['E12000008'])`: every area is in the South East (check `get_area_overview` `rankScope`).
- **Shortlist, A3:** `find_areas(…, ranges=[{layer:'schools', min:70}])` returns an invalid-query error that mentions top_school.
- **Shortlist, M9:**
  - `find_areas(places=[{label:'Pool', any_of:[London Aquatics Centre, Crystal Palace NSC], transit, max 25, must}])`: every area has rawValue ≤ 25 or `verified:false`.
- **Places, M11:** `search_places('London Aquatics Centre')` and `search_places('Crystal Palace National Sports Centre')` each give `best` with latitude and longitude. `search_places('Liverpool St').best.kind == 'station'`.
- **Prices:**
  - M4: `assess_listing(SE15 4QY, 525000, flat, 2-bed, 64 m²)` gives `comparedWith.propertyType == 'flat'`, a verdict that is not below-local, and |differencePercent| ≤ 10.
  - M3: for one E17 LSOA, `get_area_overview`, `assess_listing` and `get_home_prices` give the same `typicalPrice.value`.
  - M3, house: `find_areas(buy 1000000, 3-bed, property_type house, boroughs=[Lambeth])` gives each area's `estimatedPrice` ≥ its flat estimate.
  - M7: `find_similar_areas(E01004462, cheaper true, bedrooms 2, max_budget 450000)`: every estimate ≤ 450000, every title is non-null, and none has a crime percentile more than 10 points worse than the origin.
- **Area answers:**
  - M10: `get_flood_risk(uk:lsoa:E01035295)` gives `riversSea.highestMappedBand == 'high'`, no `schemaVersion` inside `value`, and a non-null `sourceName`.
  - m2: `get_rent_levels(1, [<LSOA>])` has `averageMonthlyRent`, `confidence 'medium'` and a titled source.
  - M2: `get_commute(uk:lsoa:E01004394, [Liverpool St])` has no `coordinates` key.
- **Small items:**
  - m1: `build_watch_spec(name 'Greenwich - Deptford', bedrooms 1)`: the slug has no `--`, and the text says "1 bedroom".
  - #4: `get_listing_search_links(..., property_type house)`: the Rightmove URL contains `propertyTypes=detached,semi-detached,terraced`.
  - m13: `get_home_prices('Bellenden Road SE15 4QY')` gives `areaPrices` that is not null.
  - m5: `get_commute(places=[{label, center:[lng,lat]}])` succeeds.
  - P1-13: the overview answer is < 20 KB.

---

## WS3: guidance, playbook and small MCP tools

1. **m9: `rate_previous`.** `mcp_server.py` (around line 286) returns `ratePrevious: 'stored' | 'not-stored'` in the answer meta instead of discarding the result of `call_notes.rate`. **Test:** `test_mcp_http.py`.
2. **m15 and m5: `rank_schools`.** `school_rank.py` adds `metres` from the area point when `area_id` is given, and accepts `find_areas` measure spellings. **Test:** `test_school_rank.py`.
3. **Server instructions (`guidance.py`).**
   - Present the shortlist by `rank` and `standing`, never by `score`.
   - Pass `regions` (ask "London only, or further out?").
   - A deal-breaker is `must:true`.
   - Use `any_of` for "either pool".
   - Quote `verified:false` and `estimate` minutes as estimates and check the train.
   - Quote `typicalPrice` as "typical" and never the ballpark.
   - Pass `property_type` to links and watches.
   - Explain the order with `aheadBecause`.
   - **Test:** `test_guidance.py`.
4. **Playbook (find-a-home skill).**
   - **Fixes:** remove "find_areas does not compute commute times" (`references/interview.md:10`) and "no rental evidence" (`references/listings.md:35`).
   - **Additions:** the same rules as item 3, in the interview and listings steps.
   - **Version:** bump the version in `plugin.json`.
   - **Test:** a grep in `test_guidance.py` (or the gate lint) checks the two phrases are absent.

**WS3 acceptance (prod MCP):**
- m9: `rate_previous` with callId `'abc'` returns `ratePrevious 'not-stored'`.
- m15: `rank_schools(area_id=<LSOA>, …)` gives every row `metres`.
- Guidance: the MCP `initialize` instructions contain "regions" and "rank". `grep` finds neither stale phrase in the skill.

---

## WS4: acceptance harness

- **Script:** new `agents/persona_checks.py`, cloned from `agents/smoke_mcp_http.py`.
  - Client name `ck-persona-check` and header `X-Close-Knit-Team: 1`, prod `/mcp` URL from env.
  - One function per acceptance line in WS1–WS3. Each prints PASS or FAIL with elapsed seconds and writes `persona-runs/2026-10-30/acceptance.json`.
  - A `--cold` mode runs the B2 and A4 timing checks first, right after ship.
  - Exits non-zero on any FAIL.
- **Test:** a `--dry-run` against a local API (no prod traffic) lists every check, and a unit stub validates the result-parsing helpers.
- **Acceptance:** `python agents/persona_checks.py --cold` against prod right after deploy: all PASS, every B2 check < 15 s cold.

## Verification and ship

- **Gate:** `gate.sh --fast` runs all touched tests plus `test_match_contract`, `test_openapi_contract` and `test_contract_aliases` once all workstreams have merged.
- **Ship:** `deploy/ship.sh`, which builds tier 0 including the new nearest precompute.
- **Prod check:** run WS4 `--cold` immediately after deploy, with no warm-up call first.

## Re-run protocol (after acceptance passes)

- **Personas:** the same 8 personas and briefs, each in a **fresh context** with no memory of earlier runs, this plan or the findings.
- **Two arms per persona,** same model, same internet access:
  - **Arm A, Close Knit + web:** prod MCP (team header, client `ck-persona-<name>`), plus open-web search for what Close Knit lacks: train times, listings, admissions.
  - **Arm B, web only:** no Close Knit.
- **Measures per arm:**
  - hard rules met, checked independently with `get_commute` or a web journey planner;
  - turns and minutes to an actionable shortlist;
  - numbers with and without a source;
  - factual errors;
  - contradictions between numbers;
  - the persona's 0–10 score and "tell a friend";
  - "what A gave that B did not, and the reverse".
- **Blind judge:** compares the two final answers per persona.
- **Targets:**
  - Arm A average ≥ 7.5, and ≥ Arm B + 1.5;
  - zero must violations and zero timeouts in A;
  - no persona sees two different typical prices for one area.
- **Write-up:** the new SUMMARY.md lists A vs B per finding.

---

## Deferred (not in this run)

| Item | Reason | Needs |
|---|---|---|
| National Rail timetables in R5/OTP | New data source and licence (out of scope) | RDG/NRDP CIF or GTFS feed, reuse-terms check, R5 rebuild, routing batch; until then the B1/M5 estimates stand |
| OTP example routes from each LSOA, not the MSOA centre | ETL batch run (about 5,000 × hubs pairs) on the existing feed; too slow for this run | A routing batch job; rows only, no schema change expected |
| Rank estimated-must areas after verified ones (sort tier) and capping their score | Changes the order semantics; check after the re-run whether estimated areas crowd lists | Re-run evidence, then a small `_shortlist` change |
| Importance-tightened default bands (imp 5 = best quarter) and a fit gradient inside the band | Changes shared profile defaults and the scoring mirrored in `web/src/lib/match-model.ts` and map colours | Claude Design board plus owner agreement |
| More than 3 zones, a region kind inside the profile, and a region in briefUrl | The zone and profile contract is shared with the web map | Web contract change via a design board |
| Automatic default region from the pins (plus neighbouring regions) | Could hide commuter-belt areas; `regions` plus the caveat plus the playbook ask covers it | Re-run evidence; a static region-adjacency map |
| m11 station-access default band, m12 last-leg rounding, `regionPercentile.betterWhen`, `crime.topTypes` without ASB | They live in `evidence.py` and the match defaults, outside this run's file sets; low impact | Next run, own small workstream |
| Rent below borough level and asking rents | New source and licence | VOA PRMS below borough is unavailable; asking rents sit behind `CLOSE_KNIT_PORTAL_LISTINGS` (off) and a partnership |
| GP "accepting new patients" and school admissions distances outside London | New sources; admissions are behind `CLOSE_KNIT_LA_ADMISSIONS_ALL` (off) | NHS source licence; council admissions licences |
| Bungalow and step-free homes data | Per-home EPC built form is behind `CLOSE_KNIT_EPC_PER_HOME` (off); hills need a new source | Owner flag decision; terrain source |
| Landlord pack (yield priority, HMO Article 4, licensing) | Council data, with a licence per council | Council data agreements |
| Night-time crime and street lighting | police.uk has no time of day | A new source |
| First-time buyer tools (mortgage, shared ownership, First Homes) | Product scope | Owner decision |
| Watch filtered to the shortlist's LSOAs | Needs listing-to-area matching behind `CLOSE_KNIT_ADDRESS_MATCH` (off) | Owner flag decision |
