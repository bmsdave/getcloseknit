# find_areas by level: big to small (design, 2026-10-30)

Design only, no code. Follows the owner's request and decisions of 2026-10-30, [MCP first](../mcp-first.md),
[the MCP decision layer](mcp-decision-layer.md) and [research 01](../research/london-housing-criteria-2026-10/01-london-buyers-renters.md).
It does not change the scoring model the web map shares (`match_model`, standing, tiers, budget bands); it groups
what `find_areas` already computes and adds facts to each item. Data first, drawing last: the widget only renders lists.

**Problem.** `find_areas` returns a flat list of LSOAs. An answer reads "Walthamstow Market & South Grove · E17", while
a web-only assistant leads with places people know, like Highams Park and Chingford (r4 family-mover). Londoners
search hyperlocally and by station: more than half of the zones drawn on Rightmove are 5 km² or less (research 01
§1.1). The answer should go from big to small, stay in the user's scope, and never lose a great small area inside a
weak borough.

## 1. Decisions

| # | Decision |
|---|---|
| 1 | `value.levels` holds at most 3 short lists (≤ 5 items each), from big to small, for the user's scope. `value.areas` stays as it is today and is the smallest list. |
| 2 | Every list ranks the **whole scope** at its own level. To drill down, the assistant makes a follow-up call (`find_areas(boroughs=[…])`); there is no nested tree. |
| 3 | A group's score is the **mean standing of its best tenth of LSOAs**, k = max(2, ⌈total/10⌉). Only LSOAs that meet every must within budget count; empty slots count 0. This is a quantile, not a maximum, so big groups get no edge. |
| 4 | `value.standouts` lists up to 3 top LSOAs whose borough, LAD or region is not in the top list. `value.nearby` gives at most one group just outside the scope that scores higher. |
| 5 | Each item has `f`, a dict of **facts** with terse keys and no nulls, in `factOrder`: the user's criteria, then 1–2 segment defaults, then everything else we have. The widget sends no badges; it builds its chips from `f` + `factOrder`. |
| 6 | `value.defs` describes each fact key once: what is counted, unit, period, area level, scope reference, source, better end. |
| 7 | Every id comes with a name in words: a place, its station (`near`), its postcode district. |
| 8 | `detail: compact` (default) or `full`. Compact leaves out `evidence` and each place fact's journey and source text (the sources stay once, in `caveats`); check `A-answer-size`. Anything more comes from `get`. |
| 9 | Facts are visible to the model (structuredContent and the text block), never widget-only `_meta`. |
| 10 | Prerequisite (PR 0): the MCP text block is sent as compact JSON. Today the SDK indents it (indent=2), which makes it **2.7×** bigger (section 6). |
| 11 | `rank_areas_by_metric` gets `level`. Its group rows name their best LSOA, and up to 2 standout rows follow. |
| 12 | The tool descriptions explain levels, facts and standouts (section 8). No new flag: nothing is withheld. |

## 2. Levels that exist now

| Level | Id | Name in words | Source | Coverage |
|---|---|---|---|---|
| Country | — | England | `scope.py` | one value, never a list |
| Region | `E1200000x` | ONS region name | `area_region` (migration 103; `regions.area_regions`, a cached map of ~41k rows) | England |
| Local authority (borough in London) | `uk:lad:E0…` | `area_geography.name` | kind lad, parent of MSOA (`kinds.PARENT_SQL`) | England |
| Neighbourhood (MSOA) | `uk:msoa:E02…` | station (`near`), else HoC Library MSOA Names 2.3 (`area_label.friendly_name`), + main outcode (`area_label.postcode_district`) | parent of LSOA; `area_label` (migration 023, England by default) | England |
| Station for a group | `station.id` | `station.name` | `lsoa_station_walk`: the nearest station per LSOA with walk minutes (`brief.NEAREST_STATION_SQL`) | where the table has rows |
| LSOA | `uk:lsoa:E01…` | `title` (MSOA name · outcode) + up to 2 street names (phase B, OS Open Names `street`) | `value.areas`; outcodes from `area_lookup` | England |
| Postcode district | `E4` | `postcode_district.name` | migration 057 (London only); dominant district per LSOA in `area_label` | **not a level**: districts cross borough and MSOA lines; shown as the outcode next to the name |

The only new piece is a cached **hierarchy map** `lsoa → (msoa, lad, region)` with names. It is read once, like
`regions.py`: one SQL over `area_geography` + `area_label` + `area_region`, TTL 600 s.

`near` for a neighbourhood lists the 1–2 stations that are nearest to most of its fitting LSOAs within a 12-minute
walk ("St James Street / Walthamstow Central"). Without a station, the item keeps the MSOA name.

### Lists per scope

| Request scope | Lists (big to small) | `nearby` |
|---|---|---|
| London (`regions=['london']` or a London-only server) | boroughs → neighbourhoods → areas | best LAD bordering London (phase B) |
| One other region | local authorities → neighbourhoods → areas | best bordering LAD of another region (phase B) |
| Several regions or all England | regions → local authorities → areas | none |
| `boroughs` (1–3 LADs) | (boroughs, if 2–3) → neighbourhoods → areas | best LAD outside them when `only_in_zones=false` (same pack); else phase B |
| `near_stations` | neighbourhoods → areas | none |

## 3. Scoring a group

All inputs come from the pack that `_shortlist` already builds.

| Term | Definition |
|---|---|
| eligible LSOA | what `select()` keeps: not excluded; not over budget unless `include_over_budget`; under a budget must, within (unknown counts as unverified); a house search skips flat markets; tier not `failed` |
| **fits** ("N" of "N of M") | eligible, tier `met`, budget band `within` |
| near-fit | eligible, and tier `unverified` or band `stretch` |
| total ("M") | the group's LSOAs inside the scope |
| score | mean standing over k = max(2, ⌈total/10⌉) slots; the group's fits fill them by standing; empty slots count 0 |
| order | groups with fits: by score, then fits, then id. Then groups with only near-fits, scored the same way and marked `tier: "unverified"`. Groups with neither are left out but counted (`groups`, `withFits`) |
| price | min–max price of the fits (the same-type figure in a typed search, else the ballpark), and `band: [within, stretch]` |
| best | the group's best fit `{id, name}` |

- **The budget is soft.** On a portal, the ceiling changes 25% of the time at each step, and viewed homes sit about
  12% under it (research 01 §1.1). So every item shows within and stretch counts, and a group with only stretch
  areas can still follow the fits, marked as such.
- **Musts carry up.** A group counts only areas that meet every must as fits.
- **Stage 2.** Live TfL checks only the listed LSOAs (`_live_verify`). If an LSOA fails, it leaves its group's fits and
  the group is re-sorted. Otherwise group counts use the stage-1 modelled minutes, and `levelsBasis` says so.
- **No extra price reads.** Group bands use `estimate_known`: the 36-month MSOA same-type rows that are already
  loaded, with no 12-month fetch (as `_emptied_by` does). A listed LSOA keeps its fetched figure, so it can differ from
  its group by a few percent; in text, the LSOA figure wins.
- **Standouts.** Walk the LSOA order across the scope (`candidates`, `decision.sort_key`, before the per-LAD cap of
  `_one_per_neighbourhood`). Take up to 3 fits within the first 2 × `top_n` whose top-list group is not among the 5
  listed and that are not already in `areas`. Each one carries `groupRank: [11, 33]` and `areaRank`.
- **Nearby.** At most one group just outside the scope whose score beats the scope's best group.
  - v1: only from LSOAs that the pack already scores (zone searches with `only_in_zones=false`).
  - Phase B: for a region scope, a second small pack over the LADs that border it (≤ ~15 LADs, ~2k LSOAs), run only
    when the call is still under 7 s. It needs a cached list of border LADs across regions (`area_neighbour` only
    pairs LADs of the same region) and `load_match_rows` over a list of LADs.

## 4. Facts

### Shape

- `f` per item: `{key: [value, rating]}`, or `{key: [value]}` when the fact has no better end (price, leasehold, cafés).
- `rating` is a decile from 1 to 10 within `value.factScope`: London for a London search, the region, or England. It
  counts toward `defs[key].better` and is computed in the request from the values of every LSOA in scope (one sort
  per key).
- A third element appears only when quality is not observed: `"md"` (modelled), `"e"` (estimate), `"m"` (measured
  live). For a must, the item's `tier` already gives its status.
- A missing value means no key. A rating never comes alone: `defs` always gives the reference and the definition.
- **Group values** are the median over the group's fits; for a must, also `[min, max]` in `fr`. A group's rating is the
  decile of that median among the scope's LSOAs.
- `urls: {key: verifyUrl}` appears only on LSOA-level items (standouts; `areas` already carry them in `factors`). It
  covers TfL Journey Planner, police.uk and Ofsted.

### `value.defs` (each key once)

`{key: {what, unit, period, level, ref, src, better?, must?, from}}`. `ref` is the median over the scope's LSOAs, and
`from` is `user`, `segment` or `extra`. Example: `"cr": {"what": "Street crimes per 1,000 residents, excluding ASB",
"unit": "/1k", "period": "12 months to 2026-08", "level": "lsoa", "ref": 78, "src": "police.uk", "better": "low",
"from": "user"}`.

### `value.factOrder` and the facts per item, in priority order

`factOrder` is the single order list (it is not called `criteria`, because `value.criteria` already exists). The
widget's chips are its first 3–5 keys present on an item.

| Priority | Facts | Source (have / derive) |
|---|---|---|
| 1. The user's criteria, musts first, in criteria order | commute minutes per place; ranges (any map layer); places (park, school, gym…); custom presets | the pack's components (have) |
| 2. Segment defaults (≤ 2, see the table below) | | |
| 3. Extras, in the area card's section order (Price → Getting around → Safety → Schools → Local places → Environment → Homes → Living costs) | price trend `pt`; station walk `stw`; crime `cr`, disorder `dis`; KS2 at the nearest primary `ks2`, last distance offered `adm`; park `pk`, GP `gp`, cafés and bars `cafe`; road noise `nz`, surface-water flood `fl`, NO2 `no2`, PM2.5 `air`, green cover `gc`, street trees `tree`; house share `hs`, leasehold `lh`, EPC `epc`, gigabit `bb`, planning refusals `pop`; council tax `ct`, rent `rent`; IMD decile `dep` | value packs (`get_value_pack`, cached, all LSOAs), factor rows, `_house_shares` (have); `adm` partial (London admissions rows) |

Census layers and religion never appear. Income and social housing appear only when the user asks for them.

### Segment defaults

Showing a criterion at search time changes what people choose (research 01 §1.1, Bergman RCT). Each segment gets at
most 2 defaults it did not ask for. `find_areas` takes an optional `segment`. When it is absent, `market=rent` →
renter, and a school place or `top_school` → family; otherwise there are no defaults.

| Segment | Defaults | Data |
|---|---|---|
| family | `adm` last distance offered at the nearest top primary; `hs` house share | `adm` partial; `hs` have |
| first-time-buyer | `lh` leasehold share; `cafe` cafés and bars; `pt` price trend (2 of 3 by room) | have |
| renter / relocator | door-to-door minutes to their place; `cr` street crime; monthly cost `mc` = rent + council tax | have; `mc` derived. Crime is not split by time of day: say "street crime", never "at night" |
| landlord | gross yield `yld` = borough rent × 12 / same-type price; `epc`; licensing scheme `lic` | `yld` derived; `epc` have; `lic` borough level (have) |
| downsizer | `gp` GP walk; `fl` flood; step-free station walk `sf` | have (`step_free_station` place) |
| explorer | none extra: every fact already has its rating, `ref` and definition | — |

### `detail`

| | compact (default) | full |
|---|---|---|
| facts per item | criteria + defaults + extras up to 16 keys | every key we have (~24) |
| standouts | ≤ 3 | ≤ 5 |
| `urls` | standouts | standouts + each group's best LSOA |
| `defs` | keys used | keys used |

For the full area card (schools list, noise, trend, market), use `get_area_overview` on the item's id.

## 5. Payload

```
value.factScope     "London" | region name | "England"
value.factOrder     [key…]                                      priority order (section 4)
value.defs          {key: {what, unit, period, level, ref, src, better?, must?, from}}
value.levels[]      {level: "region"|"lad"|"msoa"|"lsoa", label, groups, withFits, items[] | in: "areas"}
  items[]           {id, name, near?, outcode?, lad?, fits, total, score, tier?, price: [lo, hi], band: [w, s],
                     best: {id, name}, f: {key: [v, r?, q?]}, fr?: {key: [min, max]}}
value.standouts[]   {id, name, near?, lad, groupRank: [n, of], areaRank, price, band, f, urls}
value.nearby        {id, name, near?, level, fits, total, score} | null
value.levelsBasis   one sentence: how groups rank, what N of M counts, how to read f
value.areas[*]      unchanged + f (the same keys; criteria repeat factors tersely, so one shape everywhere)
```

`schemaVersion` stays `tool-find-areas.v1`; the change is additive.

## 6. Byte budget

Measured on the worked example below: 5 + 5 groups, 3 standouts, 8 area rows, London. Scratch build, not prod.

| | compact JSON | today's text block (SDK `indent=2`) |
|---|---|---|
| `detail=compact`, 16 facts/item | **11.2 KB** (defs 2.8, levels 4.4, standouts 1.7, areas' `f` 1.6, rest 0.7) | 30.5 KB |
| `detail=full`, 24 facts/item | 16.2 KB | 45.7 KB |
| one group item (16 facts) | 390 B (of which `f` 200 B) | — |

- **The text block is the cost.** `mcp.server.mcpserver.utilities.func_metadata._convert_to_content` writes the result
  as `pydantic_core.to_json(result, indent=2)`. With `structured_output=True` the client gets that text *and*
  `structuredContent`. Hosts give the model the text block, so every tool's answer costs ~2.7× its compact size.
  **PR 0** returns the text block as compact JSON (`separators=(",", ":")`) in `mcp_server.py`, keeping
  `structuredContent`. This cuts tokens on every tool, and the levels then cost what the left column says.
- **Today's baseline.** The fixture's `find_areas` row is 1.65 KB with one criterion (`api/tests/test_home_search.py`
  stub). PR 1 measures the prod family query before and after.
- **Limits.**
  - Compact adds ≤ 12 KB and full ≤ 18 KB (compact JSON). Unit test and prod check `LV-size`.
  - P1-13 is a 20 KB limit on `get_area_overview`. It is measured with `json.dumps(structuredContent)` (default
    separators), not on the indented text the model reads; `LV-size` measures both.
  - Client ceilings are far off: `api/tests/test_tools.py` holds tools under 512 KB; Claude Code warns above 25k
    tokens (`MAX_MCP_OUTPUT_TOKENS`).
  - 11 KB compact is about 3–4k tokens.
- **What gets cut first when over** (never the user's criteria or the segment defaults):
  1. `areas[*].f` keys that repeat `factors` (the criteria);
  2. extras on groups ranked 4–5, from the end of `factOrder`;
  3. extras on every group, from the end;
  4. `nearby`;
  5. standouts down to 1.
- **`_meta` split.** Checked: the widget tools are registered through `Apps` with `structured_output=True`, results
  carry no `_meta`, and the widget reads `structuredContent` (`toolData`). Facts stay model-visible, as decided.
  A later saving, outside this change: move widget-only fields (`areas[*].center`, per-area `links`) to the result
  `_meta`. The ChatGPT Apps SDK keeps `_meta` from the model; Claude must be checked first.

## 7. Performance

- **The pipeline already scores every LSOA in scope.** `build_match_pack` scores every row and `_standing_scores`
  covers every scored area. Only the budget walk in `select()` stops early: after `pool` = top_n × 6 × 4 settled
  candidates, to save the 12-month type fetches.
- Aggregation adds one O(N) pass over `pack["values"]`: `area_tier` + `estimate_known` (dict lookups, no DB) + the
  hierarchy map. Estimate: ~20 ms for London's ~5k LSOAs, 50–150 ms for England's ~33k.
- Facts: deciles and refs need every scope LSOA's value per key. That is one cached `get_value_pack` per extra key
  (≤ 16 in compact), plus a median over the fits per group. If cold value packs cost more than 1 s, compact
  keeps the criteria + defaults + the 6 cheapest extras until warm; PR 1 measures it.
- Station names (≤ 10 groups) and defaults are read in one batch each, for the listed ids only.
- Target: **+300 ms p95 warm**. `find_areas` p95 stays under 15 s cold (mcp-first). Phase B's second pack runs only
  when the call is under 7 s. `LV-time` runs cold.

## 8. Tool descriptions (draft text)

**find_areas**, appended to the current text:
> "Answers big to small. value.levels holds up to 3 lists for the user's scope (London: boroughs, neighbourhoods,
> then value.areas; England: regions, local authorities, then areas). Each list ranks the whole scope at its own
> level and has at most 5 items. fits/total = areas in the group that meet every must within budget. Lead with the
> level the user asked about, then drill down with boroughs=[id]. value.standouts names top areas inside groups that
> rank low: always mention one. value.nearby is one group just outside the scope that scores higher: one sentence
> at most. Each item's f holds facts as [value, rating 1-10 within factScope]. value.defs says once what each key
> counts, its unit, period, level, reference (ref, the scope median) and source. Quote a rating with its value and
> ref ('crime 8/10: 44 vs London 78 per 1,000'), never alone. Name a neighbourhood by near and outcode ('around
> Highams Park station, E4'). detail='full' adds every fact; get_area_overview has the rest."

**rank_areas_by_metric**:
> "level (lsoa default, msoa, lad, region) ranks groups by the median of their areas. Each group row names its best
> area (best); up to 2 rows marked standout: true follow, top areas outside the listed groups."

## 9. Playbook lines (`agents/claude/plugin/skills/find-a-home/SKILL.md`, `guidance.INSTRUCTIONS`)

- Lead with the level the request names: London or a region → `levels[0]`, one line per group; a borough →
  neighbourhoods; a station or a street → `areas`. Then drill down: the 2–3 best groups, then the best areas in them.
- Name places in words: borough, "around <station>", outcode. Ids are for calls only.
- Always mention a standout if there is one: "Forest Gate North (E7) is in London's top 5 although Newham ranks 11th".
- Choose the facts this person needs from `f`: their criteria first, then the segment defaults. Say rating + value +
  `ref` + period.
- At most one sentence for `nearby`. "N of M fit" counts areas, not homes.

## 10. Widget (minimal, no new UI work)

Plain lists above today's cards, with the existing classes (`card`, `row`, `fact`). For each list: a heading (`label`);
one row per item with name + `near` + outcode, "N of M fit" and the price range toned by band; one line of 3–5 facts
from `factOrder` (value, rating, `ref`). Then standouts under "Also worth a look", and `nearby` as one muted line.
Tapping a row sends "Show me areas in <name>". No map changes. A Claude Design board is needed only if the layout
grows past these lists.

## 11. Tests

| Kind | Test |
|---|---|
| unit (`api/tests/test_home_search.py`) | two groups with the same distribution and 10× different size score the same (quantile, not max) |
| unit | the best-standing LSOA in the lowest borough appears in `standouts` |
| unit | fits leave out the failed tier, over budget and flat markets in a house search; a budget must leaves out stretch |
| unit | an LSOA that fails live TfL leaves its group's fits |
| unit | decile direction (lower crime and minutes rate higher, KS2 higher); no rating without a `defs` entry; no null keys; `factOrder` = criteria, defaults, extras |
| unit | lists per scope: London → lad, msoa; England → region, lad; `boroughs` → msoa |
| unit | added bytes ≤ 12 KB compact, ≤ 18 KB full; the cut order holds; `value.areas` keys unchanged apart from `f` |
| unit (`api/tests/test_mcp_http.py`) | PR 0: the text block is compact JSON and equals `structuredContent` |
| contract (`api/tests/test_tools.py`) | `tool-find-areas.v1` additive fields; `rank_areas_by_metric(level=lad)` rows carry `best`, standout rows are marked |
| prod (`agents/persona_checks.py`) | `LV-levels-london`: family query → `levels[0].level == "lad"`, ≤ 5 items per list, fits ≤ total, every `f` key is in `defs` |
| prod | `LV-standout`: a standout outside the top groups appears (its `lad` not in `levels[0]`, `areaRank` ≤ 2 × top_n) |
| prod | `LV-size` (compact ≤ baseline + 12 KB, measured on the text block and on `structuredContent`), `LV-time` (cold < 15 s), `LV-near-names` (≥ 3 of 5 neighbourhoods carry `near`) |
| persona run r5 | family-mover and relocator: the judge counts familiar place names in CK's first shortlist against web-only |

## 12. Rollout

| Step | What |
|---|---|
| PR 0 | compact JSON text block in `mcp_server.py` (+ test). Small, on its own, every tool benefits |
| PR 1 (API) | hierarchy map, group scoring, `levels`, `standouts`, `f` + `defs` + `factOrder`, `segment`, `detail`, v1 `nearby`, tool descriptions; unit and contract tests; baseline and new sizes measured |
| PR 2 | widget lists, playbook and instruction lines, `LV-*` persona checks |
| PR 3 | `rank_areas_by_metric(level)`, phase B `nearby`, street names on area rows |
| Ship | deploy, `persona_checks.py --cold`, persona run r5 |

## 13. Open questions for the owner

1. Middle level in London: MSOA named by its station (this design), or postcode district ("E4")? Districts are
   familiar but cross borough lines.
2. Group score: mean of the best tenth (this design), or just the share of fits? The share is easier to say but
   penalises big, mixed boroughs that hold several great streets.
3. Phase B `nearby` costs a second small pack. Is it worth it for London searches (Epping Forest, Elmbridge…)?
4. `rank_areas_by_metric`: are standout rows appended to the ranked list acceptable, or should they wait for a
   dict-shaped `tool-rank-areas.v2`?

## 14. Worked example (illustrative numbers)

A family in London: 3-bed house ≤ £750k; Liverpool St by transit ≤ 40 min (must); a primary with KS2 ≥ 65% within a
15-minute walk; a park; low crime. `segment` is inferred as family. The numbers are made up to show the shape, not data.
One item per list is shown; there are 5 in the real answer.

```json
{"factScope": "London",
 "factOrder": ["lst", "ks2", "pk", "cr", "adm", "hs", "pt", "stw", "gp", "nz", "fl", "no2", "gc", "lh", "epc", "bb"],
 "defs": {
  "lst": {"what": "Door-to-door minutes to Liverpool Street, weekday 08:30", "unit": "min", "period": "timetable 2026-09",
          "level": "lsoa point", "ref": 47, "src": "route model on TfL timetables", "better": "low", "must": "max 40", "from": "user"},
  "ks2": {"what": "KS2 expected standard at the nearest primary with 65%+ within 15 min walk", "unit": "%", "period": "2024/25",
          "level": "school", "ref": 64, "src": "DfE performance tables", "better": "high", "from": "user"},
  "cr":  {"what": "Street crimes per 1,000 residents, excluding ASB", "unit": "/1k", "period": "12 months to 2026-08",
          "level": "lsoa", "ref": 78, "src": "police.uk", "better": "low", "from": "user"},
  "hs":  {"what": "Houses among sales", "unit": "%", "period": "36 months to 2026-08", "level": "msoa", "ref": 38,
          "src": "HM Land Registry Price Paid", "better": "high", "from": "segment"},
  "…": "one entry per key in factOrder"},
 "levels": [
  {"level": "lad", "label": "Boroughs", "groups": 33, "withFits": 14, "items": [
    {"id": "uk:lad:E09000031", "name": "Waltham Forest", "fits": 38, "total": 144, "score": 64,
     "price": [585000, 745000], "band": [31, 7], "best": {"id": "uk:lsoa:E01004401", "name": "Highams Park · E4"},
     "f": {"lst": [34, 7, "md"], "ks2": [71, 8], "pk": [6, 8], "cr": [61, 6], "adm": [0.8, 6], "hs": [71, 9], "pt": [1.4],
           "stw": [9, 7], "gp": [7, 7], "nz": [28, 6], "fl": [3, 6], "no2": [21, 6], "gc": [36, 7], "lh": [38], "epc": [44, 4], "bb": [91, 7]},
     "fr": {"lst": [31, 38]}}]},
  {"level": "msoa", "label": "Neighbourhoods", "groups": 983, "withFits": 61, "items": [
    {"id": "uk:msoa:E02000898", "name": "Highams Park", "near": "Highams Park", "outcode": "E4", "lad": "Waltham Forest",
     "fits": 4, "total": 6, "score": 79, "price": [640000, 745000], "band": [3, 1],
     "best": {"id": "uk:lsoa:E01004401", "name": "Highams Park · E4"},
     "f": {"lst": [35, 7, "md"], "ks2": [76, 9], "pk": [4, 9], "cr": [44, 8], "adm": [1.1, 8], "hs": [84, 10], "pt": [2.0],
           "stw": [7, 8], "gp": [6, 8], "nz": [22, 7], "fl": [2, 8], "no2": [19, 8], "gc": [44, 9], "lh": [21], "epc": [41, 3], "bb": [93, 8]},
     "fr": {"lst": [34, 37]}}]},
  {"level": "lsoa", "label": "Areas", "in": "areas"}],
 "standouts": [
  {"id": "uk:lsoa:E01003520", "name": "Forest Gate North · E7", "near": "Wanstead Park", "lad": "Newham",
   "groupRank": [11, 33], "areaRank": 4, "price": [655000, 735000], "band": "within",
   "f": {"lst": [29, 9, "md"], "ks2": [77, 9], "pk": [2, 10], "cr": [64, 6], "adm": [0.6, 4], "hs": [58, 8], "…": "…"},
   "urls": {"lst": "https://tfl.gov.uk/plan-a-journey/results?…", "cr": "https://data.police.uk/…"}}],
 "nearby": {"id": "uk:lad:E07000072", "name": "Epping Forest", "near": "Loughton / Buckhurst Hill", "level": "lad",
            "fits": 31, "total": 78, "score": 71},
 "levelsBasis": "Groups rank by the mean standing of their best tenth of areas (at least 2) that meet every must within budget; fits/total count such areas. f[key] = [value, decile 1-10 within factScope toward defs.better]; one number = no rating. A group's value is the median of its fits."}
```

Full example (5 + 5 groups, 3 standouts, `f` on 8 area rows, 16 facts per item): 11.2 KB as compact JSON, 30.5 KB as
today's indented text block (section 6).

The widget's chip line for Waltham Forest (the first 5 `factOrder` keys present): *Liverpool St 31–38 min · primary
KS2 71% 8/10 (London 64%) · park 6 min 8/10 (9) · crime 61 6/10 (78) · last offer 0.8 km 6/10*.

What the assistant then says: "Across London, Waltham Forest and Redbridge have the most fitting areas (38 and 29).
The best neighbourhoods are around Highams Park and Chingford stations (E4) and Woodford (IG8): Liverpool St in
34–39 min, primaries 9/10 (KS2 76% vs London 64%, 2024/25), crime 44 per 1,000 vs London 78. One standout: Forest Gate
North (E7), 29 min, although Newham ranks 11th. Just outside London, Epping Forest (Loughton, Buckhurst Hill) scores
higher still."
