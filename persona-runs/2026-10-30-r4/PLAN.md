# Round 4 plan: right first shortlist, honest numbers, live TfL on

Merged from the architect and product plans (2026-10-30). Evidence: `persona-runs/2026-10-30-r3/` (COMPARISON.md, PLAN.md, persona-checks-cold.json) and read-only SQL on ae-pgold.

## Rules for this round

- MCP, API, tool descriptions and the playbook only. Web UI: the one /privacy line for live TfL.
- The scoring model shared with the web map (`match_model.py`, `matching.py`, R5 waits, `estimate_minutes`) is not changed. MCP-side pool filters, ordering, labels and caps only.
- No migration. No new licensed data source. Rents and Ofsted MI reloads use existing sources through the one-command refresh with the coverage guard.
- The only flag turned on in prod: `CLOSE_KNIT_LIVE_TFL` (owner's yes 2026-10-30), only after WS4's /privacy line and DATA-LICENCES terms are merged.
- Test first: each fix starts as a failing unit test; each fix that shows on prod also gets a check in `agents/persona_checks.py` that fails on today's prod (`--cold`, `X-Close-Knit-Team: 1`, client `ck-persona-checks`).
- An honest range or "fails" beats a confident wrong point. Smallest clear change in local style.

## Decisions taken while merging

| Conflict | Decision | Why |
|---|---|---|
| House-share threshold: 0.4 (architect) vs ⅓ (product) | `HOUSE_MARKET_MIN_SHARE = 1/3` (MSOA, 36-month HMLR sales) | Product taste, product's call; owner may change one constant. Drops Homerton South 0.11, Hackney Wick 0.28, Lea Bridge 0.32; keeps Snaresbrook 0.43 and up |
| Stretch rows: cap `top_n // 3` vs "only to fill" | Sort key puts `band != within` first; stretch rows appear only after every within row. No cap | One sort-key change covers both; simpler |
| Coverage gap and clear fails | One rule set in `decision.place_status`/`annotate`: estimate whose low end > target = `failed`; straight-line walk > target + 5 = `failed`; a must with a coverage gap (> 45 min walk) stays out and is named in a caveat. Margin band stays `unverified` | Covers architect S3/S4 and product 2b; the place-type fixes (WS1) land first so fails are safe |
| Two-sided commute range: fit from 6 new golden pairs vs fixed m − 10 | Fixed `FREQ_LOW_MARGIN = 10` for frequency-approximated lines (Overground, Elizabeth, NR-mixed), checked by 6 new golden pairs; raise or lower only if the pairs say so | Smallest change; golden pairs still verify it |
| Crime verifyUrl: LSOA polygon vs point | `data.police.uk/api/crimes-street/all-crime?lat&lng&date` at the LSOA's public point, with note "1-mile radius, one month; our figure is 12 months per 1,000 residents in the LSOA" | No geometry simplification; the note keeps it honest |
| /privacy wording | Product's one sentence (below) | "Single line" rule |
| Two prices per area (D2) and find_similar_areas (D3) | Both in WS2 | Same file, same figure (`_type_figure_for`) |

## Workstreams (non-overlapping files)

### WS1. Data bugs (priority 1)

Files: `api/area_api/repository.py`, `api/area_api/personal_places.py`, `api/area_api/schools.py`, `api/area_api/school_rank.py`, `api/area_api/school_links.py`, `pipelines/area-analytics-ingest/area_analytics/rents.py`, `deploy/tools/etl_manifest.py`, `api/area_api/area_rents.py` (stale caveat), and their tests (`api/tests/test_repository.py`, `test_personal_places.py`, `test_school_rank.py`, `test_schools.py`, `test_rents.py`).

| # | Fix | Red unit test first | Prod check |
|---|---|---|---|
| 1a | Price guard also checks the borough. `TYPE_MARKET_SQL` (`repository.py:523`) adds a depth-2 row (the borough, same type, 12 months). `typical_price` keeps `depths=(0,1)`, so figures elsewhere don't change; `like_for_like` ignores depth 2. In the guard (`repository.py:590`), a step must be ≥ `PLAUSIBLE_SHARE` × the next level **and** × the borough median; otherwise it steps up. Barkingside West (E01003649) then reads £180,950 (MSOA 36m, n=29). | `test_repository.py::test_guard_checks_borough_median`, `::test_guard_keeps_cheap_area_in_dear_borough` (0.55× passes) | existing `M3-implausible` goes green |
| 1b | Stale ONS rents. Bump to the 22 Oct 2026 PIPR workbook (`rents.py:38-43`, `etl_manifest.py:108`; confirm the file URL on the ONS dataset page), reload with the one-command refresh. `get_rent_levels` and the rent fact add "ONS publishes monthly; a newer month may be out" when `period` is more than 50 days before today. | `test_rents.py::test_stale_edition_caveat` | new `m2-rent-fresh`: period ≥ 2026-09 |
| 1c | Ofsted grade with a date. Each school in `rank_schools` and `get_area_overview` carries `inspectionDate` (= `standing_date`, `schools.py:107`), `framework` and `verifyUrl` (Ofsted provider page via `school_links`). A report-card inspection (from Nov 2025) has overall grade null with "no overall grade (report card)". A grade older than 3 years adds "check the newest report". Reload Ofsted MI to the latest month. | `test_school_rank.py::test_ofsted_grade_has_date_and_link`, `test_schools.py::test_report_card_has_no_overall_grade` | new `m16-ofsted-dated`: Greenleaf (URN 103054) has a date and verifyUrl, and either no overall grade or the "check the newest report" caveat |
| 1d | Wrong place types under walk musts. Kind `gp` (`personal_places.py:55`) drops names matching `podiat\|chiropod\|dental\|physio\|osteo\|optic\|aesthetic` (266 of 5,956 rows). Brand match also reads `brand`/`brand:wikidata` and name variants ("Pure Gym"). | `test_personal_places.py::test_gp_excludes_podiatry`, `::test_brand_tag_match` | extend `M11-venues-and-stations`: E01031453 gp is not a podiatry clinic; new `m11-puregym-seven-sisters`: Tottenham Green West nearest PureGym ≤ 10 min walk |

Order inside WS1: 1d before WS2's clear-fail rule ships (fails are only safe once place types are right).

### WS2. First shortlist matches intent, one price (priorities 1-2)

Files: `api/area_api/decision.py`, `api/area_api/home_search.py`, and tests `api/tests/test_decision.py`, `api/tests/test_home_search.py`.

| # | Fix | Red unit test first | Prod check |
|---|---|---|---|
| 2a | One price per area and type. In `_area_entry` (`home_search.py:1628`), the budget factor's `rawValue` is the typed `estimatedPrice` whenever `priceBasis != ballpark-ppm`; the model's value moves to `modelRawValue`. Labels say "typical flat, all sizes" with p25-p75, never "2-bed". | `test_home_search.py::test_budget_factor_raw_is_typed_figure` | new `M3-one-price`: FLAT_450 rows, budget rawValue = estimatedPrice = typicalPrice; `get_area_overview(property_type)` for the top 3 gives the same value |
| 2b | `find_similar_areas` uses the same price. `SimilarAreasInput.property_type` (optional); with it, the budget filter and `estimatedPrice` use `_type_figure_for` (`home_search.py:1781`). | `test_home_search.py::test_similar_budget_uses_type_figure` | new `M3-similar-one-price`: Walthamstow 016A, £450k, 2-bed flat; every estimatedPrice = overview typicalPrice |
| 2c | House intent drops flat-dominated areas. For `house`, `detached`, `semi-detached`, `terraced`: house share = house `price_sales` ÷ (house + flat) from the already-loaded `type_price_rows` (MSOA, 36 months). Keep areas ≥ `HOUSE_MARKET_MIN_SHARE = 1/3`. Each row carries `houseMarketShare`. Caveat: "N flat-dominated areas left out (houses under a third of sales over 3 years)". | `test_home_search.py::test_house_search_drops_flat_markets` (Homerton 0.11 out, Leyton East 0.62 in) | new `B3-house-intent`: family turn 1 has no Homerton South, Hackney Wick or Lea Bridge, every row ≥ ⅓, and one of Highams Park, Woodford, Chingford, Wanstead or South Woodford in the top 20; swim turn 1 has no Carpenters or Hackney Wick |
| 2d | Within budget before stretch. A typed search with a budget sorts `(band != within, tier, band, -standing, id)` (`decision.py:186`); update the early-break counter in `select()` (`home_search.py:777`) and the `ORDERED_BY` wording. | `test_decision.py::test_typed_within_before_met_stretch` | new `M3-within-first`: family turn 1 has no stretch row above a within row |
| 2e | A clear fail is `failed`. `place_status` (`decision.py:113`): an estimate or modelled minute whose low end is over the target is `failed`; a straight-line walk over target + 5 is `failed`; the margin band stays `unverified`. `annotate` (`decision.py:72`) no longer un-excludes an area whose unmet must is a coverage gap; it records `gapLeftOut` (count and 5 names). Caveat per must: "N areas left out: the nearest PureGym we know is over a 45-min walk; our place data can miss a venue, pin one with search_places: ...". Non-must gaps stay "unknown". | `test_decision.py::test_estimate_low_over_target_fails`, `::test_crow_fly_over_target_fails`, `::test_margin_band_unverified`, `::test_gap_must_stays_out`, `::test_gap_left_out_named` | rewrite `B2-coverage-gap` (no listed must factor has coverageGap; caveat present); new `B1-clear-fails-out`: tech-dev, downsizer and swim musts leave no top-10 area at ≥ 1.5× target (no Blackhorse Road; no Goudhurst or West Chiltington); `--golden`: zero pairs where the rule fails an area TfL meets |
| 2f | Live TfL refills the list. When `feature_flags.live_tfl()` and a point-transit place exists, take `_one_per_neighbourhood(..., 2 × top_n)`, build entries, run `_live_verify` (`home_search.py:828`), then trim to `top_n` and renumber. | `test_home_search.py::test_live_verify_refills` (fixture: 1 fail, the 11th area moves in) | new `L-live-musts` (flag on): KX ≤ 25 must, every listed must measured; LAC ≤ 30 list has no Lea Bridge (golden JP 32) |
| 2g | Labels in find_areas rows: every non-measured place factor `label` gives a range and "estimate", e.g. "19-30 min, estimate (route model on TfL timetables)"; measured reads "18 min, TfL Journey Planner, Tue 08:30". `budgetLabel` adds "(n sales, 12 months)"; ballpark reads "about £X-£Y, estimate". The crime factor carries `verifyUrl` from WS3's `facts.crime_verify_url`. | `test_home_search.py::test_place_label_says_estimate` | new `V-labels` (find_areas part) |
| 2h | Borough names accepted in `find_areas(boroughs)` (`home_search.py:685`), resolved like `search_places`. | `test_home_search.py::test_borough_by_name` | new `m8-borough-names` ("Waltham Forest") |

### WS3. Honest commute and links an assistant can open (priority 3)

Files: `api/area_api/facts.py`, `api/area_api/live_tfl.py`, `api/area_api/commute.py`, the golden-pairs fixture, and tests `api/tests/test_facts.py`, `test_live_tfl.py`, `test_commute.py`.

| # | Fix | Red unit test first | Prod check |
|---|---|---|---|
| 3a | Commute `verifyUrl` = `live_tfl.request_url(origin, hub, day)` with no app_key (JSON that WebFetch reads); the JS planner link moves to `planUrl` (`live_tfl.py:70`). | `test_live_tfl.py::test_verify_url_is_api_without_key` | new `V-verify-urls` (commute) |
| 3b | `price_fact.verifyUrl` (`facts.py:63`) = `https://landregistry.data.gov.uk/data/ppi/transaction-record.json?propertyAddress.postcode=<full postcode with most window sales>&_pageSize=50&_sort=-transactionDate`, plus `verifyNote` "sales on this postcode; the median covers N sales". | `test_facts.py::test_price_fact_ppd_url` | `V-verify-urls` (price) |
| 3c | `facts.crime_verify_url(lat, lon, month)` = `https://data.police.uk/api/crimes-street/all-crime?lat&lng&date` at the LSOA's public point, note "1-mile radius, one month; our figure is 12 months per 1,000 residents". WS2 attaches it in find_areas; WS3 attaches it wherever `facts` builds the overview crime fact. | `test_facts.py::test_crime_verify_url_public_point` | `V-verify-urls` (crime) |
| 3d | National Rail-only areas: get_commute labels `modes.transit` "bus/tube only; National Rail not modelled" and keeps `fact` as the one headline (`commute.py:318`). | `test_commute.py::test_nr_only_transit_labelled` | extend `M2-one-commute`: Lea Bridge to LAC shows one headline |
| 3e | Two-sided range for frequency-approximated lines: `[m - FREQ_LOW_MARGIN, m + margin]` with `FREQ_LOW_MARGIN = 10` for Overground, Elizabeth and NR-mixed rows (`commute.py:325`). With WS2's rule (low end over target = failed), Highams Park East stays `unverified` for LST ≤ 45 and live TfL settles it. Record 6 new golden pairs (Highams Park E to LST, Chingford, Brownswood to KX, Greenwich Creekside to CW by DLR, Stroud Green, Woodford); adjust the constant only if they say so. Commute headline text gives the range and "estimate" for non-measured minutes. | `test_commute.py::test_frequency_line_lower_edge`, `::test_modelled_headline_has_range` | new `M2-highams-park`; new `golden-range`: ≥ 90% of pairs inside the range |

If the TfL terms (WS4) do not allow a 7-day cache, WS3 cuts the cache TTL in `live_tfl.py` to what they allow.

### WS4. Prod checks, words, terms, judge, ship (priorities 4-6)

Files: `agents/persona_checks.py` (owned only here), `api/area_api/guidance.py`, `api/tests/test_guidance.py`, `agents/claude/plugin/skills/find-a-home/SKILL.md`, `agents/persona-journeys.json`, `docs/mcp-first.md`, `FLAGS.md`, `DATA-LICENCES.md`, `web/src/app/privacy/page.tsx`, `web/e2e/privacy.spec.ts`, prod `deploy/.env`.

1. **Checks first (day 1).** Add every new and rewritten check named in WS1-WS3 (`M3-one-price`, `M3-similar-one-price`, `m2-rent-fresh`, `m16-ofsted-dated`, `m11-puregym-seven-sisters`, M11 extension, `B3-house-intent`, `M3-within-first`, `B2-coverage-gap` rewritten, `B1-clear-fails-out`, `L-live-musts`, `V-labels`, `m8-borough-names`, `V-verify-urls`, `M2-one-commute` extension, `M2-highams-park`, `golden-range`). Run `--cold` against prod; each must fail today (`L-live-musts` is skipped while the flag is off). `V-verify-urls` does one GET per URL on the third-party host for find_areas top 3 plus one overview: HTTP 200 and parseable (TfL journeys present, PPD rows present, police.uk JSON array, Ofsted page names the URN).
2. **Words (priority 4).** One paragraph in `guidance.py` TEMPLATE ("Honest figures", line 24) and `SKILL.md`:
   > Close Knit searches every area, drops those that fail a must, and says why these and not others (caveats name what was left out). Minutes and prices marked estimate are ranges: quote them as ranges. Before you recommend, confirm the price, commute and school of the 2-3 finalists at the primary source (each fact's verifyUrl: Land Registry, TfL, Ofsted, police.uk) and cite that page. If a check contradicts Close Knit, say so and send feedback. Leave to the web, and say so: timetables and night services, venue sessions and pool length, admissions cut-offs (say the year), live asking rents, same-street £/sq ft. Never restate a listing's size or chain status without quoting the listing page.

   Intent line: "a house with a garden" means `property_type: house`; Close Knit has no garden data, say so. If the user has not mentioned safety or noise, add crime (importance 3) and noise (2) and tell them. `test_guidance.py` asserts both; `guidance-skill-stale-phrases` covers SKILL.md.
3. **Live TfL terms (priority 5), one PR "live-tfl-terms" that blocks the flag.**
   - `/privacy`: one `<p data-testid="privacy-live-tfl">` after `privacy-home-postcode` (`page.tsx:216`): "To check journey times we send Transport for London only the public centre point of an area and the station you travel to, never your address or pin; answers are cached for 7 days." Extend `web/e2e/privacy.spec.ts`.
   - `DATA-LICENCES.md` TfL Journey Planner row (60): fetch the TfL transport data terms and quote them: the limit ("up to a maximum of 500 calls per minute per data feed"; our caps 300/min keyed, 20/min keyless, `live_tfl.py:39-40`), what they say on caching (if a 7-day cache is not allowed, WS3 cuts the TTL and the /privacy line follows), attribution ("Powered by TfL Open Data", plus the OS line if JP answers need it). Don't guess.
   - `FLAGS.md` `CLOSE_KNIT_LIVE_TFL`: blocker met (owner's yes 2026-10-30, /privacy line PR, terms row PR); state on in prod.
4. **Ship.** After all four PRs pass `gate.sh --fast` and are merged and deployed: set `CLOSE_KNIT_LIVE_TFL=1` in prod `deploy/.env` (key already there), run `persona_checks.py --cold --golden`. Watch TfL 429s in the log for one day.
5. **Persona judge (priority 6).** `agents/persona-journeys.json` gets machine-checkable `musts[]` per persona ("≤25 min to KX 08:30", "PureGym ≤12 min walk", "house", "≤£750k"). `docs/mcp-first.md` "Persona-run protocol" step 3: the judge reports per persona and arm (a) must-pass rate: each shortlisted area against each must, checked independently at the primary source (TfL JP 08:30, walking route, PPD same-type sales, Ofsted page): met, failed or unverifiable; (b) novel areas: shortlisted areas the user, the article or the arm's first web search did not name, and how many pass every must; (c) error source: tool data or the assistant reading the web. COMPARISON gets the 3 columns. The judge prompt in the workflow script (outside this repo) follows the doc.

## Order

1. WS4 step 1: checks written, all red on prod.
2. WS1 (1d first), WS2, WS3 in parallel, each PR test-first; WS2 2e merges after WS1 1d; WS2 2g's crime link after WS3 3c.
3. WS4 steps 2-3 (words and terms PRs).
4. `gate.sh --fast`, ship themed PRs, data reloads (rents, Ofsted MI), flag on, `--cold --golden`.
5. Round 4 persona runs with the new judge protocol.

## Acceptance

- Every new unit test goes red, then green; `gate.sh --fast` passes.
- Prod: the 49 existing checks plus every new check pass; `M3-implausible` green.
- With the flag on: `--golden` has zero `met` where TfL is over the target and zero areas failed where TfL meets; Highams Park East reads 38-45 to LST; Greenwich and Deptford Creekside `met` to Canary Wharf; Tottenham Green West, Lea Bridge (LAC ≤ 30) and Goudhurst not in the top 10 where they fail; the live stage adds ≤ 6 s to `find_areas` (measure p95 with the flag off and on and report both; the 3-borough call is already 21.7 s).
- Round 4: zero confidently wrong claims from tool data; unverifiable < 25%; wrong ≤ 3%; CK ≥ 7.5 and gap ≥ +0.5; first-turn family and swim shortlists contain no area with house share < ⅓ and no stretch row above a within row; first-shortlist must-pass ≥ 90%; at least 2 novel must-passing areas per search persona.

## Deferred

| Item | Reason | Needs |
|---|---|---|
| Rate limits: `initialize` in its own class, `Retry-After` in the 429 body | Not in priorities 1-6; 4 of 8 personas hit it, first in round 5 | Its own PR in `ratelimit.py` |
| Schema leniency (`priorities[].id`, `query`/`q`, `metric_id`, `near_stations` strings) | Costs a turn in 6 of 8 personas but not in 1-6; would touch `home_search.py` inputs owned by WS2 this round | Next round |
| `pool: {searched, droppedBy}` counts on find_areas | Caveats from 2c/2e already name what was left out; counts are extra | Reuses WS2 counts next round |
| `get_area_overview` GP from the same function as `get_commute` | Overview code path not located inside WS1's files; WS1's kind filter fixes the podiatry case for both | Locate path, one PR |
| First-time buyer framing via `weakest[]` (noise, crime, trend) | Code change to row explanations; the playbook line in WS4 covers crime and noise for now | Next round |
| `assess_listing` outcode input; `search_places` street returns postcode | Not in 1-6 | Next round |
| `exclude_area_ids` also excludes same-title neighbours | Not in 1-6 | Next round |
| `assess_listing` bedroom-aware verdicts / same-bedroom comps with £/sq ft | PPD has no bedrooms; `CLOSE_KNIT_PER_HOME_PRICE_PER_SQM` stays off (counsel) | EPC habitable-rooms aggregate |
| Sub-regions ("north-east London") | `MAX_ZONES = 3` is in shared `matching.py` | Design board; use `exclude_boroughs` |
| Override table for missing PureGym branches | Needs a migration | Owner decision on a migration |
| R5 wait recalibration, two-sided model on the web map, new `estimate_minutes` | Shared scoring model | Design board |
| police.uk live crime, Defra Lnight, Ofcom postcode gigabit, Sport England pools, National Rail outside London | New adapters or new licensed sources | Licence rows first; RDM licence for NR |
| `find_similar_areas(cheaper=true)` returning 0; `indie-cafes` with an empty boundary; sports club name and session | Not in 1-6 | Next round |
| `CLOSE_KNIT_CENSUS_RANKED`, `CLOSE_KNIT_EPC_PER_HOME` | Stay off; 2c uses HMLR sales mix | Owner/counsel |
