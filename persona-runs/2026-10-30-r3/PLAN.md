# Round 3 plan: honest decisions first, live TfL behind a flag

Merged from the architect and product plans (2026-10-30). Scope: MCP, API, tool descriptions and the playbook only. The web map is out of scope, and so is the scoring model it shares with the MCP. MCP-side ordering, labels and caps are in scope. No new licensed source, no migration.

## 0. The owner's question: can we be a proxy?

Yes, where an open service is more accurate than our precomputed number and its terms let us show the answer. Our own data does the first pass over the whole region. For the short list (the top N of `find_areas`, one `get_commute`) we ask the open service live. Each number is labelled with its quality (`measured`, `modelled`, `estimate`, `unknown`) and its source.

| Fact | Live source | Terms | This run |
|---|---|---|---|
| Door-to-door commute at 08:30 on a weekday: lines, changes, walks. Inside London this includes National Rail. | TfL Journey Planner (`/Journey/JourneyResults`) | TfL open data terms, already DATA-LICENCES.md row 60 | **Built in WS-B behind a default-off flag** `CLOSE_KNIT_LIVE_TFL` |
| Flood and noise for one home in London | None: already in our DB (`dwelling_flood`, `dwelling_noise`) | Already used | Flood at postcode level: WS-C |
| Street crime around a point | police.uk API | OGL, no key | Deferred |
| Flood and noise outside London | EA NaFRA2 WMS, Defra WCS | OGL | Deferred |
| Whether a venue exists and is open | Overpass (OSM) | ODbL; needs our own instance | Deferred |
| Google, Citymapper, TransportAPI, portals | None | Ban storing or showing the data | Never |

The adapter sends only the area's public LSOA point and the station hub that the pin snaps to. The walk from the hub to the pin stays our own leg, so the user's pin never leaves us. Even so, the site is now public. Under AGENTS.md the switch is therefore a **default-off flag**: its FLAGS.md blocker is the owner's yes, a /privacy line, and TfL's anonymous quota and caching terms recorded in row 60. We never turn it on in prod. The honesty fixes below do not depend on it: tiers plus a margin already stop the false "met" verdicts.

## 1. Evidence

- In the r2 cold acceptance run, 39 checks passed and 1 failed. The failure is `m11-brand-angel`, and the check itself is wrong: it hard-codes an LSOA that the shortlist need not return.
- Four checks pass while the persona runs show the bug: `B1-unverified-must-tier`, `M3-budget-truth`, `M6-indie-cafes` and `m4-street-town`. With `m11`, these are **the 5 failing checks**. Each one is rewritten in WS-D so that it fails on current prod.
- Close Knit made 9 confidently wrong claims; web-only made 4. They cost us all 3 lost personas. Confirmed / wrong / unverifiable shares: CK 59/6/35%, web-only 82/5/13%.

## 2. Confident wrong signals (P0, in priority order)

| # | Signal | Root cause | Fix | Failing unit test first | Prod check | WS |
|---|---|---|---|---|---|---|
| 1 | A commute must reads "met" on optimistic minutes. KX ≤ 25 is "met" by Old Street 17, Hoxton S&E 19, Belsize 22 and Stockwell 24, but TfL at 08:30 gives 26/29/33/31. | `personal_places.py:386`: every routed row is `observed`. `match_model.py:600` sets `verified = quality != fallback`, and `home_search.py:899` turns that into `met`. R5 is an uncalibrated median with no station access time. | A routed minute becomes `modelled`, with range `[m, m + margin(route type)]`. A must is `met` only when `m + margin ≤ target`, or when a measured JP answer is ≤ target. Otherwise it is `unverified`, with `reasons[]`. Start margins: tube-only 5 min, Overground/Elizabeth 10 min. WS-D's golden set re-fits them as the 80th percentile of JP − modelled. | `test_decision.py::test_modelled_must_inside_margin_is_unverified` (19 at must 25 → unverified; 12 → met) | `B1-commute-golden` (replaces `B1-unverified-must-tier`) | A (tier), B (quality, margin) |
| 2 | Harringay is `verified: true` in find_areas but `low` / `nationalRailNotModelled` in get_commute (#22a). Peckham is the same. | `personal_places.py:389` flags only `national_rail_only` areas. The mixed set (`commute.py:183`) keeps `observed`. | The row carries `nationalRailMixed: true` (metadata only). A must on it is `unverified` unless measured. `verified: true` now means tier `met`. | `test_personal_places.py::test_mixed_station_row_flagged`; `test_decision.py::test_nr_mixed_must_unverified` | `B1-nr-mixed` | B, A |
| 3 | Blackheath "23 min, 0 changes", though no direct train exists | `personal_places.py:277` hard-codes `change: 0.0` | Estimate breakdowns report `changes: null` and show the estimate as a range | `test_personal_places.py::test_rail_breakdown_changes_unknown` | extend `M5-eastbourne-estimate` | B |
| 4 | Two answers to one question: Lea Bridge is ~19 in find_areas and 49 in get_commute; Blackheath reads 18 / 23 / 46 / 32 in one chat | find_areas uses `min(routed, rail_estimate)` (`personal_places.py:395`), while get_commute leads with routed (`commute.py:458`) | One function, `commute.commute_fact(area, place)` → `{value, range, quality, basis, verifyUrl}`, used by both tools. With the flag on, the JP route is both the headline and the example. | `test_commute.py::test_find_areas_and_get_commute_same_fact` | `M2-one-commute` | B |
| 5 | `budget_must` lets through Wanstead £1.078m and Hackney Downs £1.126m at a £1m budget | `select()` (`home_search.py:765`) drops only `over`; `stretch` (≤ 1.15×) passes | With a budget must, keep only `within`, judged on the typed same-type figure. `unknown` goes to `unverified` with reason `budget-unknown`. | `test_home_search.py::test_budget_must_drops_stretch` | `M3-budget-must` (replaces `M3-budget-truth`) | A |
| 6 | Leytonstone East £847,750 ranked 2nd at £750k (no must) | The order uses the model's ballpark affordability, not the typed figure | The MCP sort puts the budget band (`within` before `stretch` before `unknown`) ahead of standing when a budget is given. A stretch row is labelled "typical house ~£X, Y% over". "Within budget" appears only for a same-type figure at or under the budget. | `test_decision.py::test_stretch_after_within` | `M3-stretch-not-top` | A |
| 7 | Every area gets 1.0 on `indie-cafes`: zero cafés read as fully independent | `repository.py:320` calls `custom_criteria.rows` without `strict_shares=True`; only `evaluate_custom_criterion` applies the null rule | `load_match_evidence(..., strict_shares=False)`, bound to True for MCP in `toolspec.py`. The web path (`app.py`) keeps False and is not edited. | `test_repository.py::test_mcp_match_rows_null_small_share` | `M6-indie-find-areas` (replaces `M6-indie-cafes`) | C |
| 8 | The order disagrees with `rankBasis` (#3, #7: standing 49.3 at rank 1, 78.6 at rank 10) | `home_search.py:1392` switches `rankBasis` on ties; the real order is the score; the caveat at `:843` is false | One MCP sort key: `(tier, budgetBand, -standing, geographyId)`, where standing is the existing `_standing` share, unchanged. `rankBasis: "standing"` always, plus an `orderedBy` sentence. `score` stays and is labelled `mapScore`. `_rank_basis` and the false caveat go. | `test_decision.py::test_order_monotonic_in_rank_basis` | `M1-rank-monotonic` | A |
| 9 | One low-weight criterion zeroes every score (#7: leasehold-share, weight 0.044) | The geometric mean in `match_model.py:542` | Covered by row 8: standing is additive, so a zero fit loses only its own weight. `zeroedBy` stays as a diagnostic. `match_model.py` is not touched. | `test_decision.py::test_one_zero_fit_loses_own_weight` | `M1-no-zeroing` | A |
| 10 | Nearest pool is a "125–135 min walk" in Harpenden, which has a town-centre pool (#2, #6) | `personal_places.py:410` turns any distance into minutes | In the MCP, a nearest-of-a-kind walk over 45 min becomes `quality: unknown`, `coverageGap: true`. It counts as missing in standing, and a must on it is `unverified`. | `test_decision.py::test_long_category_walk_is_gap` | `B2-coverage-gap` | A |
| 11 | "Chester Road E11" resolves to Chichester Road | `evidence.py:2578` uses a substring `ILIKE '%chester road%'`, and home hits beat the street table | Match on a word boundary (`'% chester road%'` OR a `chester road%` prefix), with exact-street hits first. When the best hit's street name is not the query's, return `match: none` plus candidates. | `test_street_search.py::test_word_boundary_street` | `m4-street-name` (extends `m4-street-town`) | C |
| 12 | `m11-brand-angel` FAIL | `persona_checks.py:52,538` hard-codes E01002802 | Check the shortlisted area closest to Angel station: its M&S minutes are ≤ 10 and within 1 min of the unified nearest | `test_persona_checks.py::test_m11_picks_area_nearest_station` | rewritten `m11-brand-angel` | D |
| 13 | Flood "almost identical" for SE15 4QY (surface water high for 11 of 14 homes) and E17 4PP (very low for 8 of 9) | `assess_listing` and `_get_flood_risk` read area land shares only | `flood.postcode_bands(postcode)` reads `dwelling_flood` (home counts per band, `level: postcode`; no migration). `assess_listing` leads with it; `FloodRiskInput` gets an optional `postcode`. | `test_flood.py::test_postcode_bands`; `test_home_search.py::test_listing_flood_postcode_first` | `M10-flood-postcode` | C (data), A (wiring) |
| 14 | Rent "above local" by 27–50% on ordinary new lets | `home_search.py:2868` compares against the ONS borough mean of all tenancies | The verdict becomes `above-borough-average`, with `verdictBasis: borough-all-tenancies` and confidence `low`. "Above local" is never used. | `test_home_search.py::test_rent_verdict_basis` | `m2-rent-basis` | A |
| 15 | Barkingside West ranked 1 on a £118,750 typical flat (n=12) | `repository.py:574`: `type_figure` has no plausibility guard | MCP-only parameter (bound in `toolspec.py`; web default unchanged): skip a step under 0.5× the next level's same-type median and step up. With no step left, set `plausibility: low`; budget band `unknown` then goes to `unverified`. | `test_repository.py::test_implausible_typical_steps_up` | `M3-implausible` | C |
| 16 | "Searched all of England" while a commute must silently limits results to London (#5) | `home_search.py:615`; areas outside the matrix have no must row | Count `place:*:missing` outside the routing. The caveat reads "N areas outside London had no routed minutes and were left out". | `test_home_search.py::test_england_commute_must_caveat` | `B1-england-commute-caveat` | A |
| 17 | A route is marked representative at 28 min against a 40 min headline (#22b) | `commute.py:457` compares without `last_leg_minutes` | Compare total + last leg against the minutes shown | `test_commute.py::test_representative_counts_last_leg` | extend `M2-route-adds-up` | B |

## 3. Interfaces between workstreams

- `facts.py` (WS-A owns it) provides the `Fact` dict: `{value, unit, quality, level, source, asOf, basis, verifyUrl, range?, sample?}`. It is attached to place factors, every `get_commute` mode, `estimatedPrice` and flood. Existing keys stay. WS-B and WS-C return plain dict fields and do not import it.
- WS-B provides `commute.commute_fact(area, place)`, `commute.COMMUTE_MARGIN[route_type]`, `live_tfl.verify(areas, places, n)` (a no-op when the flag is off), and row flags `nationalRailMixed` / `coverage` metadata.
- WS-C provides `flood.postcode_bands(postcode)`, `load_match_evidence(strict_shares=)` and `type_figure(..., plausibility_guard=)`.
- WS-A depends on all three. It starts with stubs that match these signatures and merges last.

## 4. Live TfL adapter (WS-B, flag off)

- **Request:** `GET api.tfl.gov.uk/Journey/JourneyResults/{lsoaLat},{lsoaLon}/to/{hubLat},{hubLon}`, for the next Tue–Thu at least 2 days ahead, 08:30 departing, `journeyPreference=leasttime`. Add `app_key` only when `CLOSE_KNIT_TFL_APP_KEY` is set. Stdlib `urllib`.
- **Parse:** the minimum duration, lines, modes and changes. Result: `quality: measured`, with a `verifyUrl` to TfL's plan-a-journey page using the same points and time.
- **Budget:** at most 4 calls in parallel, a 4 s timeout each, 6 s for the whole stage. A token bucket shared through SQLite (pattern: `ratelimit.SharedBuckets`), with a conservative keyless rate of 20/min.
- **Cache:** SQLite at `CLOSE_KNIT_LIVE_CACHE`, key `(lsoa, hub, wkday-0830, ISO week)`, TTL 7 days. No migration.
- **Fallback:** on a timeout, 429, 5xx, malformed reply or flag off, keep the stage-1 fact with its honest quality and the caveat "TfL check unavailable; minutes are modelled".
- **Tests:** recorded fixtures only, no network. They cover pass/fail setting the tier, refill from the next candidates, fallbacks, cache hits, the flag, and that the request URL carries only coordinates.

## 5. Workstreams (file sets do not overlap)

- **WS-A: decision layer.** Rows 1, 2, 5, 6, 8, 9, 10, 14 and 16 (tier, sort and words), plus the wiring for row 13 and the `Fact` attachment.
- **WS-B: commute and live TfL.** Rows 1–4 and 17 (quality, flags, one fact) and the adapter.
- **WS-C: data truth.** Rows 7, 11, 13 (data) and 15.
- **WS-D: checks, golden set, words and protocol.** It owns `agents/persona_checks.py` and writes the prod checks for every workstream: day 1, before any code, and each must fail on current prod. It also records the golden set, writes the playbook and docs, adds the FLAGS.md and DATA-LICENCES.md rows, and the round-3 protocol.

**Playbook lines (WS-D)**, in `guidance.py` and `SKILL.md`:
- Quote `fact.quality`. A `modelled` or `estimate` minute is never exact: give the range.
- An `unverified` must: open its `verifyUrl` before calling it met.
- Say "checked with TfL at 08:30" only when quality is `measured`.
- Say "within budget" only for a same-type figure at or under the budget.
- Present results by tier, then budget band, then standing.
- Name the region in every percentile.
- On a 429, wait `Retry-After` and batch calls in tens.
- Leave these to the web, and say so: admissions tables (say the data year), whether a venue is open, timetables and pool length, live asking rents, per-sale £/sq ft (`CLOSE_KNIT_PER_HOME_PRICE_PER_SQM` is withheld here).
- Intent mapping with existing tools: "lively high street" → `custom food-variety`; "a house, not a flat" → `property_type: house`.

**Protocol update in `docs/mcp-first.md` (WS-D), "How we measure it" → persona runs:**
- A separate agent scripts the user turns once per persona (`turns.json`). They are replayed unchanged in every arm.
- The assistant agent never rates itself.
- A blind judge per persona compares the arms and fact-checks every factual claim against the web: confirmed, wrong (and confidently wrong), or unverifiable.
- Arms: CK+web and web-only; web without a shell is optional.
- Run at most 2 personas in parallel, with one MCP session per chat.
- **KPI**, next to the score: the confirmed / wrong / unverifiable share per arm (r2: CK 59/6/35%, web-only 82/5/13%).
- **Round-3 targets:** zero confidently wrong claims in the CK arm, wrong ≤ 3%, unverifiable < 25% (goal < 20%), zero must violations judged against TfL at 08:30, CK ≥ 7.5, and a gap of ≥ +0.5 over web-only (goal +1.5).
- The golden layer: `persona_checks.py --golden` after every MCP deploy.

## 6. Order

1. **WS-D checks first.** Rewrite the 5 failing checks and add every row's check. Run `persona_checks.py --cold` against prod with `X-Close-Knit-Team: 1` and client `ck-persona-checks`; each new check must fail. Record the golden set with `agents/golden_commute.py`: about 20 pairs, TfL JP at 08:30, saved once to `agents/golden_facts.json`, never fetched in unit tests.
2. **WS-B and WS-C in parallel, tests first.** WS-B re-fits `COMMUTE_MARGIN` from the golden set.
3. **WS-A on top** of the interfaces in section 3.
4. **WS-D words** (playbook, docs, FLAGS.md, DATA-LICENCES.md).
5. Run `gate.sh --fast`, ship, run `persona_checks.py --cold --golden`, then round 3 under the new protocol.

## 7. Acceptance

- Every new unit test is red first, then green. `gate.sh --fast` passes.
- On prod with `CLOSE_KNIT_LIVE_TFL` off:
  - every section-2 check passes;
  - `--golden` finds no pair where a must is `met` while JP > target;
  - for at least 90% of pairs, the reported range contains the JP minutes ±2.
- The adapter has unit-test coverage. A local run with the flag on gives at least 90% of pairs within ±5 min.
- `find_areas` p95 stays under 15 s cold.
- `FLAGS.md` has the `CLOSE_KNIT_LIVE_TFL` row (default off, blocker as in section 0). The flag is not turned on in prod.

## 8. Deferred

| Item | Reason / what it needs |
|---|---|
| Turning `CLOSE_KNIT_LIVE_TFL` on in prod | The owner's yes, a /privacy line, and TfL's anonymous quota and caching terms recorded in row 60 |
| A free TfL app key (`CLOSE_KNIT_TFL_APP_KEY`) | The owner registers it; keyless is slow |
| Rate-limit code (`initialize` class, `Retry-After` in the 429 body) | Not a confident wrong signal. Staggering the harness removes the r2 cause. Next round. |
| A `verifyUrl` on every factor (police.uk, GOV.UK flood, PPD, Defra, GIAS) | Lowers the unverifiable share but is not a wrong signal. P1 after P0. Commute and flood get one in P0. |
| `contributions[]` and considered/excluded counts (#12, #17, #21) | Explainability, not a wrong signal; P1 |
| Postcode noise from `dwelling_noise` | Same pattern as flood. No r2 wrong claim depended on it. P1. |
| `get_area_overview(property_type)` one price, p25/p75, n (#13, #18, #24) | Consistency; P1 |
| `detail: compact` (#9), schema leniency (`q`/`query`, `must_haves` list, outcode), school dates (#25), region sub-areas, station line lists (#22d) | Not wrong signals; P1 |
| police.uk live crime around a point (#15, #20) | OGL, keyless; a new adapter after TfL proves the pattern |
| JP for the commuter belt (S5) | Needs fixture proof that JP routes National Rail from outside London, and the flag on |
| National Rail outside London in R5/OTP | A Rail Data Marketplace licence and the owner's yes (new licensed source) |
| Pool status and length, venue overrides (CPNSC closed) | A Sport England Active Places licence check, or the owner's call on hand-kept data (a migration for a table) |
| Overpass live venue checks | Our own instance (infrastructure) |
| Asking rents | A partnership or licence; `CLOSE_KNIT_PORTAL_LISTINGS` stays off |
| Census "mostly houses" as a filter | `CLOSE_KNIT_CENSUS_RANKED` (owner and legal) |
| A new `estimate_minutes` formula, R5 recalibration, the café formula on the map | Shared with the web model: needs a design board |
| `compare_areas`, sensitivity (#16) | P2; a design board where the web shares it |
| Trust page (#10) | Web UI: needs a design board |
| Weekly golden-set refresh cron | After the golden set has proved stable |
