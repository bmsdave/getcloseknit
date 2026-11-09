# MCP data API: describe_data, get, query, get_places (design, 2026-10-30)

The owner's vision, agreed on the Claude Design board **MCP map v2** (2026-10-30): Close Knit's value is data for
analysis, fast and easy. Agents learn what exists (`describe_data`), read everything about 1–10 things (`get`), analyse
many areas or schools (`query`) and list the places themselves (`get_places`). Home search (`find_areas`) stays on top.
This page fixes the contracts and splits the build into three workstreams with non-overlapping files.

It follows [mcp-first.md](../mcp-first.md) (goal, journeys, measures), [mcp-decision-layer.md](mcp-decision-layer.md)
(typed facts, compact answers) and [find-areas-levels.md](find-areas-levels.md) (levels, facts, defs, byte budget).

## 1. Decisions

| # | Decision |
|---|---|
| 1 | 26 tools become **13**: 5 core (`describe_data`, `search_places`, `get`, `query`, `get_places`), `find_areas` on top, 7 helpers (`get_commute`, `assess_listing`, `get_listing_search_links`, `build_watch_spec`, `open_shared_search`, `send_feedback`, `rate_answer`). Old names answer 30 days as aliases (§11). |
| 2 | **One number.** `get` calls the web API's own section functions (the ones `api/area_api/app.py` routes call), with the same scope check and rank scope. A figure on getcloseknit.com and in chat is the same figure. |
| 3 | **Typed ids** pick the entity: `uk:rgn:`, `uk:lad:`, `uk:msoa:`, `uk:lsoa:`, `sector:`, `pc:`, `uprn:`, `school:`, `place:`. Every id in an answer comes with a name in words. |
| 4 | **Summary first.** Every tool answers high level by default and says how to go deeper (theme → table → metric; summary → sections → `detail: "full"`; pages). |
| 5 | **No mini-language.** `select` takes plain dotted paths from a registry. An unknown path is an error with `didYouMean` and the valid paths. |
| 6 | **Semantic query, never raw SQL.** `query` takes a JSON grammar (§7) that compiles to parameterised SQL over a fixed set of tables. Metric ids are checked against the catalogue; nothing from the request is spliced into SQL. No raw SQL tool. |
| 7 | **Honest comparisons.** Every metric carries coverage, period, level and "ranked within". `query` refuses to mix a London-only metric with an England scope (coverage guard). |
| 8 | **Compact envelope.** Compact JSON, nulls left out (except flag-withheld keys), `defs` once per answer, ids with names, `nav`, `related`, `page`/`next`/`truncated`, `sources`, `caveats`. |
| 9 | **People.** Never rank or describe people. Census and other `descriptiveOnly` metrics are readable for one area (`get` layers, as on the area page) but never filtered, sorted, grouped or picked as related unless the site's own flag allows it (§12). |
| 10 | **Flags as on the site.** MCP calls run under `feature_flags.public_call()`. With a flag off: keys kept, values null, the flag named in `withheld`. No per-home valuation. |
| 11 | Facts use the find_areas shape (find-areas-levels §4): `{key: [value, rating?, quality?]}`, `rating` a decile 1–10 within the answer's scope; `defs[key]` gives what, unit, period, level, ref, source, better end. |

## 2. Envelope (every new tool)

```json
{"schemaVersion": "tool-get.v2",
 "value": {"items": [], "compare": {}},
 "defs": {"crime": {"what": "street crimes per 1,000 residents", "unit": "/1k", "period": "12 months to 2026-08",
                     "level": "lsoa", "ref": "London median 78", "src": "police.uk", "better": "low",
                     "quality": "measured"}},
 "nav": {"up": [], "inside": [], "nearby": [], "act": []},
 "related": [{"key": "road-collisions", "id": "uk:lsoa:E01004394",
              "fact": "fewer road collisions than 8 in 10 London areas"}],
 "page": [1, 10], "total": 41, "next": {"page": 2, "release": "<product release id>"}, "truncated": false,
 "withheld": ["CLOSE_KNIT_COUNCIL_TAX_BAND"],
 "sources": [{"name": "police.uk", "url": "https://data.police.uk/", "release": "<source release id>"}],
 "caveats": []}
```

| Field | Rule |
|---|---|
| `schemaVersion` | `tool-describe-data.v1`, `tool-get.v2`, `tool-query.v1`, `tool-get-places.v1` |
| `defs` | each fact key once per answer, only keys used in it |
| guided questions | `describe_data(kind: "questions")` lists the site's questions (`web/src/lib/guided-questions.ts`, written to `api/area_api/guided_questions.json`), `find_areas(answers: {...})` runs them (`guided.py`), so an answer means the same search on both. Instructions and the skill offer them first; a search with under 3 criteria offers them in a caveat |
| `how` | MCP only, added per call after the answer cache (`how.py`): `line`, `read` (the `get` calls that explain this answer's fields), `url`, and `note` the first time a method appears in a conversation; notes are guide text |
| `nav` | on `get` only, per item (§9) |
| `related` | ≤ 3 facts the user did not ask for, never commands (§9) |
| `page` | `[page, pageSize]`; `next` only when more rows exist; `next.release` pins the product release so pages don't shift |
| `truncated` | true when a size budget (§10) cut content; `caveats` says what was cut and how to get it |
| `sources` | one row per source release, not per metric (as `list_metrics` does today) |
| item | `{id, name, kind, url, ...}`; `url` is the site page (`tool_links`), never a long query string |

The old envelope fields `confidence` and `evidence[]` are dropped on the new tools: `defs[key].quality` and `sources`
carry them in less space. Old tools keep their envelope until they are retired.

### Errors

Data tools raise `DataError(code, **fields)` (`data_envelope.py`). W3's registration returns it as an MCP error result
whose text is the compact JSON below; `/api/v2/tools/{name}` returns it with HTTP 400 (404 for `not-found`).

| `error` | Fields | When |
|---|---|---|
| `bad-id` | `id`, `hint` (the id grammar) | an id that parses as no kind |
| `not-found` | `id`, `hint: "search_places(q) finds ..."` | parses, no row, or outside the served coverage (as the site's `_scoped`) |
| `too-many-ids` | `max: 10` | `get` with more than 10 ids |
| `unknown-field` | `field`, `didYouMean` (≤ 3), `valid` (paths of that section, or the call that lists them) | a `select` path or a query field not in the registry or catalogue |
| `unsupported` | `id`, `section`, `kinds` | a section that does not exist for that kind |
| `coverage` | `metric`, `coverage`, `hint` | §7.5 |
| `people` | `metric`, `hint` | a people metric in a filter, sort, group stat or standout (§12) |
| `no-period` | `metric`, `periods` | `change.years` reaches before the metric's first period |
| `too-broad` | `rows`, `hint` | a place filter over more than 5,000 candidate areas (§7.6) |
| `timeout` | `ms`, `hint` | statement timeout (§7.6) |
| `moved` | `to: {tool, args}` | an alias called after its sunset (§11) |

Examples (board):

```json
{"error": "unknown-field", "field": "safety.crimes", "didYouMean": ["safety.crime", "safety.byType"],
 "valid": "describe_data(kind: 'lsoa') lists every path"}
{"error": "coverage", "metric": "air-no2", "coverage": "London",
 "hint": "use scope: 'london', or a metric covering England"}
{"error": "not-found", "id": "school:999999", "hint": "search_places(q) finds a school by name"}
```

A wrong call on any tool answers the teaching shape (`tool_errors.py`), on MCP as an error result of its JSON, on
`/api/v2/tools/{name}` with the original status: schema refusals are `invalid-arguments`; what a handler refuses keeps
its code (`invalid-profile`, `invalid-query`, `area-not-found`, ...). The DataErrors above already teach and stay as
they are. At most 3 KB; `more` says what was left out and where the rest is. A failure that is not the caller's
(`internal-error`, a timeout) stays a bare code, and `internal-error` says nothing else.

```json
{"error": "invalid-arguments", "tool": "get_rent_levels",
 "problems": [{"field": "area_id", "problem": "unknown field", "didYouMean": "area_ids"},
              {"field": "bedrooms", "problem": "required"}],
 "fields": {"area_ids": {"type": "array of string", "required": true, "use": "id",
                         "findWith": "search_places(q) or find_areas"},
            "bedrooms": {"type": "integer", "required": true, "use": "filter: exact"}},
 "example": {"area_ids": ["uk:lsoa:E01000951"], "bedrooms": 2}}
```

`use` is the label every field's description starts with, in brackets (`[filter: exact] ...`): the description, because
client tools often drop non-standard schema keys. `tool_guide.py` holds the vocabulary, `findWith` and one valid example
per tool; `tests/test_tool_errors.py` fails the build on a field without a label or a tool without an example.

## 3. Ids

| Kind | Public id | Parses to | Name in words | Site page |
|---|---|---|---|---|
| region | `uk:rgn:E12000007` | `area_geography` row `uk:region:E12000007` (migration 123) | ONS region name | `/area/london` for London, none yet elsewhere |
| local authority | `uk:lad:E09000031` | as is; `uk:borough:` read as lad (`kinds.canonical_id`) | `area_geography.name` | `/area/lad/[code]` |
| neighbourhood | `uk:msoa:E02000910` | as is | station `near`, else `area_label.friendly_name`, + outcode | area page |
| area | `uk:lsoa:E01004394` | as is | find_areas title: MSOA name · outcode (+ streets when phase B lands) | `/area/lsoa/[code]` |
| postcode sector | `sector:e17-4` | `zones_sector.code_for_slug` | sector label | `/sector/[slug]` |
| postcode | `pc:E17 4PP` | upper case, one space (`pc:e174pp` accepted) | the postcode + its LSOA name | `/postcode/[code]` |
| home | `uprn:<digits>` | digits only | the property page title (flags as on the site) | `/property/[uprn]` |
| school | `school:102345` | `school.urn`; `uk:school:102345` accepted | `school.name` | `/school/[urn]` |
| place | `place:osm:n123` | `place.id` (`osm:n123`, `ovt:…`, `fsq:…`, `fhrs:…`); `place:osm-n123` accepted | `place.name`, else the category label | map link |

- `data_ids.parse(text) -> Ref(kind, key, public_id)` is the only parser. It also accepts the bare codes agents paste
  (`E01…` lsoa, `E02…` msoa, `E06…`–`E09…` lad, `E12…` rgn, a postcode, six digits = school) and says in `caveats`
  what it read them as.
- `data_ids.names(refs, connect)` returns names for a batch in one query per kind. Answers never carry an id without
  its name.
- Answers always write the public form (`uk:rgn:`, `school:`, `place:`). The stored `uk:region:` and `uk:school:`
  forms are accepted on input.

## 4. describe_data(kind?, theme?, query?)

The map of the database. Built from `reader.list_metrics()` (671 metrics on prod, checked 2026-10-30: 54 own + 617
Census), `tools._theme` (theme = the metric's guide page; Census split out as its own theme), `school_rank.list_measures()`,
place category counts and brands, `custom_criteria` presets and the section registry. Cached per product release.

### Input

| Param | Type | Meaning |
|---|---|---|
| `kind` | `metric` (default) \| `place` \| `school` \| `custom` \| `ranking` \| an entity kind (`rgn`, `lad`, `msoa`, `lsoa`, `sector`, `pc`, `uprn`, `school`, `place`) | what to describe; an entity kind lists its sections and select paths (`kind: "school"` lists measures and the school sections) |
| `theme` | string | one theme (`nature`, `census`, …) or one Census table |
| `query` | string ≤ 80 chars | words matched against ids, labels, descriptions, categories, brands and paths |

### Levels of detail

| Call | Answer | Budget |
|---|---|---|
| `describe_data()` | `kinds` (9, with counts), `metrics.total`, `themes[]` (`theme`, `n`, `top` = 1–3 headline ids), Census as one line, places as one line, schools as one line, rankings count, `tools` (which tool reads what) | ≤ 4 KB |
| `describe_data(theme: "nature")` | that theme's metrics, each a compact metric def (below) | ≤ 10 KB |
| `describe_data(theme: "census")` | Census tables only: `{table, n, example ids}`, no metrics | ≤ 4 KB |
| `describe_data(theme: "census", query: "tenure")` | the matching table's metrics | ≤ 10 KB |
| `describe_data(query: "air")` | ≤ 5 best metric matches with the full def, plus matching place categories and paths | ≤ 6 KB |
| `describe_data(kind: "lsoa")` | that kind's sections: `{section, headline[], paths[]}` | ≤ 8 KB |
| `describe_data(kind: "place", query: "gym")` | `categories: [[key, label, count]]`, `brands: [[brand, count]]` (top 10) | ≤ 3 KB |
| `describe_data(kind: "school")` | school measures (`school_rank.list_measures`), phases, filters, sections | ≤ 6 KB |
| `describe_data(kind: "custom")` | custom presets (`list_custom_presets`), neutral names only | ≤ 4 KB |
| `describe_data(kind: "ranking")` | saved rankings as named queries (§7.8) | ≤ 3 KB |

Census on prod: 617 metrics, grouped by `shortLabel` into 11 tables (Ethnic makeup 262, Country of birth 164, …). The
board's "617 in 52 tables" is not what the catalogue holds. Counts are always read from the catalogue, never written
into code or text.

### Metric def

```json
{"id": "air-no2", "label": "Clean air", "unit": "µg/m³", "carrier": "lsoa",
 "levels": ["lsoa", "msoa", "lad", "rgn"], "period": "2022-12", "periods": ["2022-12"],
 "coverage": "London", "better": "low", "ranksWithin": "region",
 "compareTo": ["scope median", "London", "England"],
 "source": "London Atmospheric Emissions Inventory 2022 (GLA, TfL)", "descriptive": false,
 "read": ["query: air-no2", "get: layers.air-no2"]}
```

| Field | From |
|---|---|
| `carrier`, `unit`, `periods`, `period` | catalogue `carrier`, `unit`, `periods`, `defaultPeriod` |
| `levels` | the carrier plus the levels `query` aggregates it to (always up, never down) |
| `coverage` | catalogue `coverage[]` (share per scope id): the widest scope with share ≥ 0.9 in words ("England", "London"), plus the share when below 1 |
| `better` | the better-end rule the `/layers` tiles use (same function); `null` for neutral |
| `ranksWithin` | `region` when `region_percentile` is stored; `null` for `descriptiveOnly` |
| `read` | the `query` metric name and the `get` path(s) that return it |

Theme lists use the compact form (`id, label, unit, period, coverage, better`); `query` matches use the full form.

## 5. get(ids, select?, sections?, detail?, theme?, query?, period?)

### Input

| Param | Type | Default | Meaning |
|---|---|---|---|
| `ids` | list of 1–10 typed ids | — | mixed kinds allowed; the compare view only spans items of one kind. `guide:<slug>` ids go in a call of their own: `{id, name, group, answer, url, text}`, the site's article as text, listed by `describe_data(kind: "guide")`. `api/area_api/guides.json` is generated from the articles the site renders (`web/scripts/guides-json.tsx`, run it after changing an article), so the text is never kept by hand in Python |
| `select` | list ≤ 40 dotted paths | — | exactly these facts (§6) |
| `sections` | `"all"` or a list ≤ 12 section names | — | whole sections |
| `detail` | `compact` \| `full` | `compact` | `full` adds series, by year, lists in full |
| `theme`, `query` | string | — | narrow the `layers` section (Census only appears with one of them) |
| `period` | `YYYY-MM` | latest | as `?period=` on `/profile` |

`select` with `sections` returns the union. Neither: summary + index.

### Answers

| Call | `value.items[i]` |
|---|---|
| `get([id])` | `{id, name, kind, url, verifyUrls, summary: {facts}, index: {section: [paths]}, nav}` |
| `get([id], select: [...])` | `{id, name, kind, url, <section>: {<rest of path>: fact}, nav}` |
| `get([id], sections: ["safety", "schools"])` | those sections' headline facts |
| `get([id], sections: "all")` | every section's headline facts (≤ 24 KB, cut order §10) |
| `get([id], sections: "all", detail: "full")` | every section in full: series, by year, lists (≤ 60 KB, lists paged) |
| `get([id], sections: ["layers"])` | the 54 headline layers as facts (the `/layers` tiles); Census only with `theme` or `query` |
| `get([a, b, ...])` | the above per item, plus `value.compare` (below) |

`summary` per kind: area kinds = the 12 standouts tiles (`/standouts`) as facts, pros and cons; sector = the sector page
headline; pc = its LSOA's summary, homes count, flood and noise at the postcode; uprn = type, tenure, floor area,
energy rating, last recorded sale (flags as `/properties/{uprn}`); school = phase, Ofsted, headline results, last
distance offered (`/schools/{urn}/card`); place = name, category, brand, LSOA, sources; rgn = LAD count and headline
layers as the region's own figures (below).

`verifyUrls` (every item, `verify_links.py`): the publisher's own page for the place, to check a figure where it comes
from: `area` (ONS Explore local statistics), `crime` (police.uk street crimes around the area's point, JSON), `flood`
(the EA long-term flood risk map at that point), `prices` (HM Land Registry price paid on the postcode, JSON),
`ofsted` and `results` (a school's Ofsted page and DfE performance tables). police.uk counts a mile around the point for one month, not our 12-month rate in the area: an answer with a `crime` link says so once in `caveats`. A school row in a list carries its own
`verifyUrl` (Ofsted) and `resultsUrl` (DfE); an Article 4 direction its planning.data page.

### Compare view (2+ ids of one kind)

```json
"compare": {"ids": {"A": "uk:lsoa:E01004394", "B": "uk:lsoa:E01003722"},
 "rows": [["safety.crime", 61, 48, "LDN 92", "B"], ["nature.trees", 31, 22, "LDN 26", "A"],
          ["noise.share55", "39%", "41%", "LDN 50%", "≈"]],
 "leads": {"A": ["nature"], "B": ["safety", "schools", "price"]}}
```

- One row per selected path, or per headline fact when there is no `select`: `[path, value per id…, scope ref, leader]`.
- `leader` is the letter of the id with the better value; `≈` within 5 % (2 points for shares and ratings); empty for
  neutral metrics (a price is never "better").
- `leads` groups rows by section. People metrics never get a leader.

## 6. Sections and select paths

### Section registry (`data_sections.py`)

Each entry: `name`, `kinds`, `call(reader, id, cancel)`, `headline` (paths shown by default), `paths` (every selectable
path → an extractor into the payload), `flags`. Calls are the functions the `app.py` routes call; area routes are
wrapped exactly as `app._scoped` is (`evidence.in_scope` + `regions.with_rank_scope`). A contract test (§13) asserts
each registry call equals the HTTP route's body on fixtures, so the two cannot drift.

| Section | Web route (`/api/v1/…`) | Function | Kinds |
|---|---|---|---|
| `profile` | `areas/{id}/profile` | `reader.get_profile` | lsoa, msoa, lad |
| `standouts` | `areas/{id}/standouts` | `standouts.area_standouts` | lsoa, msoa, lad |
| `layers` | `areas/{id}/layers` | `layers.area_layers` | lsoa, msoa; lad (its own rows, plus five headline small-area layers) and rgn as `query` group figures |
| `market-by-type` | `areas/{id}/market-by-type` | `market.area_market` | lsoa, msoa, lad |
| `market` | `areas/{id}/market` | `reader.get_market_depth` + `market_depth.wrap_market` | lsoa, msoa |
| `recent-sales` | `areas/{id}/recent-sales` | `market.recent_sales` (paged) | lsoa, msoa |
| `pack` | `areas/{id}/pack` | `reader.get_area_pack` + `market_depth.wrap_pack` | lsoa, msoa |
| `safety` | `areas/{id}/safety` | `safety.area_safety` | lsoa, msoa, lad |
| `schools` | `areas/{id}/schools` | `reader.area_schools` | lsoa, msoa, lad |
| `noise` | `areas/{id}/noise` | `reader.area_noise` (`?uprn=` for a home) | lsoa, msoa, pc, uprn |
| `nature` | `areas/{id}/nature` | `nature.area_nature` | lsoa, msoa, lad, uprn |
| `people` | `areas/{id}/people` | `people.area_people` | lsoa, msoa, lad (descriptive only) |
| `places` | `areas/{id}/places` | `places.area_places` | lsoa, msoa, uprn |
| `civic` | `areas/{id}/civic`, `postcodes/{pc}/civic` | `CivicReader.area`, `.postcode` | lsoa, msoa, lad, pc |
| `rents`, `rent-trend`, `hpi` | `areas/{id}/rents`, `/rent-trend`, `/hpi` | `area_rents`, `rent_trend`, `uk_hpi` | lsoa, msoa, lad |
| `flood` | `areas/{id}/flood` | `flood.area_flood` | lsoa, msoa, pc, uprn |
| `kids`, `health`, `location`, `mobile` | same names | the modules of the same names | lsoa, msoa, lad |
| `pipeline`, `future-transport` | same names | `pipeline`, `future_transport` | lsoa, msoa, lad |
| `council-tax`, `build-age`, `planning-trends`, `home` | same names | their modules | lsoa, msoa, lad |
| `ownership`, `short-lets`, `hmo` | same names | their modules | lsoa, msoa, lad |
| `similar` | `areas/{id}/similar` | `reader.get_similar_areas` | lsoa, msoa |
| `trail` | `areas/{id}/trail` | `area_pages.trail` | all area kinds |
| `inside` | `hierarchy` | `area_pages.hierarchy` | rgn, lad |
| `sector` | `sectors/{slug}` | `zones_sector.sector` | sector |
| `homes` | `postcodes/{pc}/homes` | `property_profile.postcode_homes` | pc |
| `property`, `profile` | `properties/{uprn}`, `properties/{uprn}/profile` | `reader.get_property`, `property_profile.property_profile` | uprn |
| `history`, `nearby-sales` | `addresses/{id}/history`, `/nearby-sales` | `reader.get_address_history`, `reader.get_nearby_sales` | uprn (via its address id) |
| `school`, `card` | `schools/{urn}`, `schools/{urn}/card` | `reader.get_school`, `reader.school_card` | school |
| `place` | — | `data_places.get_place` (W2) | place |

The kinds per section are what each route accepts today; the registry test pins them. A section a kind lacks is
`unsupported`, and that item's `index` never lists it. `since` (needs a date) and `brief` stay web-only.

### Headline vs full

| | headline (default) | full (`detail: "full"`) |
|---|---|---|
| numbers | the latest value as a fact `[value, rating?]` | + series by year or month |
| lists (schools, sales, places) | ≤ 3 items, named; a cut list adds `<path>.total` | ≤ 20 items, paged with `next`, `<path>.total` |
| text | none: the agent writes the words, `defs` explains | method notes as `caveats` |
| ids inside | id + name | id + name |

### Select path rules

- A path is `section.key[.key…]`, lower case, `-` inside names: `safety.crime`, `market-by-type.terraced.typical`,
  `layers.air-no2`, `schools.best.ks2`.
- No indexes, wildcards, functions or filters. A path through a list maps over its items and keeps each item's
  `id` and `name` (`schools.lastDist` gives one row per school).
- `layers.<metric-id>` works for any of the 671 catalogue metrics (a people metric as one area's descriptive value).
- A section name alone selects that section's headline.
- An unknown path is `unknown-field` with `didYouMean` (difflib over the kind's paths, cutoff 0.6, ≤ 3) and `valid`.
  Nothing else in the call runs.
- `describe_data(kind: <kind>)` lists every path; the registry is its only source.

## 7. query: the query language

### 7.1 Input

| Param | Type | Default | Meaning |
|---|---|---|---|
| `kind` | `area` \| `school` | `area` | what the rows are |
| `level` | `lsoa` \| `msoa` \| `lad` \| `rgn` | the first metric's carrier | the row level; above the carrier, rows are groups |
| `scope` | `england` \| `london` \| a region name \| a typed area id \| a list of ≤ 10 ids | the served scope | where rows come from; also the reference and the ranking population |
| `fields` | list ≤ 12 metric ids or group stats | the filter and sort metrics | the facts per row |
| `filters` | list ≤ 12 | — | row conditions, ANDed (§7.2) |
| `group_filters` | list ≤ 6 | — | conditions on group stats (HAVING); only when level is above the carrier |
| `sort` | object | the first filter's metric, better end first | §7.3 |
| `page`, `page_size` | int, int ≤ 50 | 1, 10 | pages |
| `standouts` | bool | true when level is above the carrier | ≤ 3 carrier rows from groups not on the page (find-areas-levels decision 4) |
| `saved` | string | — | a named query (§7.8); the other params override its parts |
| `period` | `YYYY-MM` | each metric's default | as of |

### 7.2 Filter grammar (area)

```
filter       := value | pct | vs | change | places | inside | custom
value        := {"metric": id, "min"?: num, "max"?: num}
pct          := {"metric": id, "pct_min"?: 0-100, "pct_max"?: 0-100}     percentile in scope, ascending on value
vs           := {"metric": id, "vs": "above" | "below", "ref"?: "scope" | "london" | "england", "by"?: num}
change       := {"metric": id, "change": {"years": 1-10, "min"?: num, "max"?: num, "unit"?: "abs" | "pct"}}
places       := {"places": {"category"?: key, "brand"?: text, "min"?: int, "max"?: int, "within_m"?: 100-3000}}
inside       := {"in": [typed area ids]} | {"not_in": [typed area ids]}
custom       := {"custom": preset id | criterion}                       custom_criteria.evaluate, as a value filter
group_filter := {"stat": stat, "metric"?: id, "min"?: num, "max"?: num}
stat         := "value" | "median" | "mean" | "p25" | "p75" | "best10" | "count" | "fit_share"
```

- A group's own figure (stat `value`, the bare metric key in `f`): the publisher's figure for the whole council or
  region where one is published (`data_query_sql.OFFICIAL`: UK HPI by LAD and region, ONS PIPR rents by region),
  method `official: <source>`; else the weighted mean of all the group's carrier rows with a value, filters aside,
  each weighed by the metric's own denominator (Ofcom's residential premises for gigabit, so a council's share equals
  Ofcom's local-authority file; residents for crime, crimes / rate, so a council's figure is its crimes per 1,000
  residents) or by its VOA dwellings, method `weighted mean of N LSOAs by <weight>`. Each row's
  `method` map and `defs[metric].method` say which. The other stats describe the rows passing the filters and keep
  their own keys (`<metric>.median`).

- `pct` is on the find_areas `ranges(scale: "percentile")` scale (ascending, 0 = lowest value), so a number means the
  same in both tools; `defs` says which end is better.
- `places` without `within_m` counts places inside the area's shape; with it, within that distance of the area's
  population centre. `category` is a key from `describe_data(kind: "place")`; `brand` matches `place.tags->>'brand'`
  case-insensitively.
- `best10` is the mean standing of the group's best tenth of carrier rows (find-areas-levels §3); `fit_share` is the
  share of the group's carrier rows that pass every row filter (each group row carries `"fit": "112/191"`).

School filters: `{"phase": "primary" | "secondary"}`, `{"ofsted": [grades]}`, `{"measure": id, "min" | "max" | "pct_min"}`,
`{"near": typed id, "within_m": n}`, scope by area id. They translate to `school_rank.validate_rank_request` payloads and
run through `school_rank.rank`, so `query(kind: "school")` and `rank_schools` give the same order.

### 7.3 Sort

```
sort := {"metric": id, "dir"?: "asc" | "desc"}          default dir: better end first
      | {"stat": stat, "metric": id, "dir"?: ...}       groups only
      | {"deviation": id, "dir"?: ...}                   value minus the scope median, in the metric's unit
      | {"standing": [ids], "dir"?: ...}                 mean rating over these metrics, better ends applied
```

Ties break on id, so pages are stable. Ranks are competition ranks: tied values share a rank, as in
`rank_areas_by_metric` (#220).

### 7.4 Answer

```json
{"value": {"level": "lad", "scope": "england", "total": 41,
  "items": [{"id": "uk:lad:E06000057", "name": "Northumberland", "rank": 1,
             "f": {"typical-price-terraced": [148000], "crime": [52, 8]}, "fit": "112/191",
             "best": {"id": "uk:lsoa:E01027…", "name": "…"}}],
  "standouts": [{"id": "uk:lsoa:…", "name": "…", "parent": {"id": "uk:lad:…", "name": "…"}}]},
 "defs": {}, "page": [1, 10], "next": {"page": 2, "release": "…"},
 "download": "https://getcloseknit.com/api/v2/query.csv?q=…"}
```

### 7.5 Compilation (`data_query_sql.py`)

1. **Validate** with pydantic (`StrictInput`), then resolve every metric id against the cached catalogue
   (`unknown-field` with `didYouMean` otherwise), the scope against `area_geography`, the period against `periods`.
2. **Guard** before any SQL: people (§12), coverage (below), level at or above the carrier.
3. **Build** with `psycopg.sql`: identifiers come only from a fixed map in the module; every value is a `%(name)s`
   parameter. Request text never reaches the SQL string.
4. **Run** in a read-only transaction: `SET TRANSACTION READ ONLY; SET LOCAL statement_timeout = '8s'`.

Tables read (nothing else):

| Table | For |
|---|---|
| `active_product_release`, `product_release_member` | the served release |
| `metric_value` (`value`, `region_percentile`, `country_percentile`, `london_percentile`, `quality`, `period`) | values and stored percentiles |
| `area_geography` (`kind`, `parent_id`, `region_id`, `country_id`, `geometry`) | rows, scope, the parent chain |
| `area_label` | names (`friendly_name`, `postcode_district`) |
| `place` (`category`, `tags->>'brand'`, `location`, `confidence`) | place filters (indexes `place_geog_gix`, `place_category`) |
| `area_population` | population centres for `within_m` |
| `school`, `school_observation` and the other tables `school_rank` reads | `kind: "school"`, through `school_rank` |

Shape of the compiled SQL (area, level above the carrier):

```sql
WITH rel AS (SELECT source_release_id FROM product_release_member WHERE release_id = %(release)s),
rows AS (
  SELECT g.id, anc.id AS group_id, v1.value AS m1, v1.region_percentile AS p1, v2.value AS m2
  FROM area_geography g
  JOIN area_geography anc ON anc.id = <g's ancestor at the level: parent chain, or region_id>
  JOIN metric_value v1 ON v1.geography_id = g.id AND v1.metric_id = %(m1)s AND v1.period = %(p1)s
   AND v1.source_release_id IN (SELECT source_release_id FROM rel)
  LEFT JOIN metric_value v2 ON ...
  WHERE g.kind = %(carrier)s AND <scope predicate>
),
fits AS (SELECT * FROM rows WHERE <row filters>)
SELECT group_id, count(*) AS fits, max(coalesce(official2, weighted2)) AS m2, ...
FROM fits GROUP BY group_id HAVING <group filters>
ORDER BY <sort>, group_id LIMIT %(limit)s OFFSET %(offset)s
```

- Percentile in scope: the stored column when the scope is what it ranks within (`region_percentile` for one region,
  `country_percentile` for England); otherwise `round(100 * percent_rank() OVER (ORDER BY value))` over the scope's
  rows, the migration 124 rule.
- `lad`-carrier metrics (7 on prod) are read at their own level; nothing is pushed down to LSOAs.
- `change` joins the same metric at the period N years before the newest; when there is none, `no-period`.
- `total` comes from `count(*) OVER ()` on the final set, not a second query.

**Coverage guard.** Each metric's share for the scope from the catalogue `coverage[]` (a region, nation or country;
a smaller scope uses its region). Below 0.9 → `coverage` error naming the widest covered scope. A London-only metric
with `scope: "england"` is always an error, never a silent London-only answer.

### 7.6 Limits

| Limit | Value | Over it |
|---|---|---|
| statement timeout | 8 s per query (the pool default is 20 s, `CLOSE_KNIT_DB_STATEMENT_TIMEOUT_MS`) | `timeout`, with a hint to narrow the scope or drop a place filter |
| candidate rows | ≤ 40,000 carrier rows (England has 33,755 LSOAs) | not reached in England |
| place filters | run last, on ≤ 5,000 candidate areas | `too-broad` |
| group rows | ≤ 400 (296 LADs) | — |
| page size | default 10, max 50 | clamped, with a caveat |
| tool time | p95 < 3 s warm, < 15 s cold (mcp-first) | the prod check fails |

Results are cached per (release, normalised query) for 600 s, like value packs.

### 7.7 Pages and download

- `next` carries only `page` and `release`; the agent resends the same call with them.
- `download` is a link for people and code agents: `/api/v2/query.csv?q=<base64url of the normalised query>`
  (≤ 2 KB, else no link and a caveat). The CSV route runs the same compiler with up to 50,000 rows and a 20 s timeout,
  adds the licence notice as `downloads.notice` does, and is cached per (release, query hash). A query holds no
  personal data.
- JSON pages stay the main path for assistants.

### 7.8 Named queries

| Name | Expands to | Today |
|---|---|---|
| `metric:<id>` | `{sort: {metric: id}, level: carrier}` | `rank_areas_by_metric` |
| `lens:<preset>` | `custom_criteria.lens_pack(preset, carrier)` as rows | `/api/v1/area-values/lens/{preset}` |
| `school:<axis>` | `reader.school_ranking(axis, phase)` | `/api/v1/school-rankings/{axis}` |
| `custom:<preset>` | `{filters: [{custom: preset}], sort: by it}` | `evaluate_custom_criterion` |

`describe_data(kind: "ranking")` lists them.

## 8. get_places(near | area, category, brand?, radius_m?, page)

| Param | Type | Default | Meaning |
|---|---|---|---|
| `near` | a typed id (area kinds, `pc:`, `uprn:`, `school:`, `place:`) or `{lat, lon}` from `search_places` | — | distance from this point |
| `area` | a typed area id | — | places inside its shape (one of `near` or `area`) |
| `category` | a key from `describe_data(kind: "place")` | — | `unknown-field` with `didYouMean` otherwise |
| `brand` | text | — | case-insensitive on `tags->>'brand'` |
| `radius_m` | 100–3,000 | 1,000 | with `near` |
| `page`, `page_size` | int, ≤ 50 | 1, 10 | nearest first |

Item: `{id, name, category, brand?, line_m, walk_m?, walk_min, walk_range?, walk, lsoa: {id, name}, source: ["OSM", "Overture"], hygiene?}`.
No bare distance: `line_m` is the straight line. `walk: "streets"` = `walk_m` along OS Open Roads (`road_link`, London;
footpaths not in it) ÷ 80 m per minute, `modelled`; `walk: "straight-line"` (off the road graph, or over 2 km) =
line × 1.3 ÷ 80 with `walk_range` for a 1.1-1.6 detour, `estimate`, and a caveat. Closed places (OSM lifecycle tags,
NHS ODS inactive surgeries: `place_closed`) are never listed.
The envelope adds `licence: "ODbL 1.0 · © OpenStreetMap contributors"` (plus the Overture and FSA attributions when
those sources appear, `attribution.py`) and `download: /api/v2/downloads/places.csv`. Only places with
`confidence ≥ 0.6`, as on the map tiles. `data_places.get_place(id)` serves `get(["place:…"])`.

## 9. nav and related

**nav** (per `get` item, ≤ 3 per relation, each `{id, name}` or `{call: {tool, args}, label}`):

| Relation | Entries |
|---|---|
| `up` | the parent chain: lsoa → msoa → lad → rgn; pc → lsoa; uprn → pc; school, place → lsoa |
| `inside` | lad → MSOAs (a count and the `query` call that lists all); msoa → LSOAs; lsoa → postcodes, schools, places (counts); pc → homes |
| `nearby` | `similar` areas; same-level neighbours; the item's ranking (a `query` call around it) |
| `act` | compare (`get` with these ids), `build_watch_spec`, `get_listing_search_links`, `get_commute` |

**related** (per answer, ≤ 3): facts about the asked ids that the user did not select, where the id is in its scope's
best or worst tenth (rating 1 or 10), in a fixed priority (safety, schools, flood, noise, price trend, green). Never
people metrics, never commands, never advice. Each is `{key, id, fact}`, the fact in plain words with a `defs` entry.
Built by `data_related.py` (W3); W1 and W2 return `related: []`.

**alsoAvailable** (MCP answers only, ≤ 3, `also_available.py`): facts about other calls that fit the answer and that the request did not use, e.g. after a `find_areas` without `custom`, that custom criteria can weigh it. Facts, never commands, never about people; error answers carry none. From the depth experiment (`docs/research/mcp-depth-experiment.md`), where such facts halved wrong-shape calls.

## 10. Size budgets

Measured as compact JSON (`separators=(",", ":")`) of `structuredContent`.

| Answer | Budget | Cut order when over |
|---|---|---|
| `describe_data()` | 4 KB | `top` per theme down to 1 |
| `describe_data`, other levels | §4 table | rows past the budget move to `next` |
| `get`, 1 id, summary + index | 8 KB | index down to section names |
| `get`, 1 id, `sections: "all"` | 24 KB | list items down to 1 (`<path>.total` keeps the length); then sections in reverse card order, named in `caveats` |
| `get`, 1 id, `detail: "full"` | 60 KB | series to the last 10 years; lists paged |
| `get`, 10 ids with `select` | 30 KB | `nav` down to `up`; then compare rows past 20 |
| `query`, a page of 10 | 12 KB | `f` keys outside filters and sort; standouts down to 1 |
| `get_places`, a page of 10 | 6 KB | `source` and `hygiene` |
| `get`, many ids with `sections: "all"` or `detail: "full"` | ≤ 40 section reads in all (`MAX_SECTION_READS`; one area's `all` is 32) | before any read: select's sections first, then listed sections, then card order; a section is read for every id or none; the rest named in `caveats` |
| `get`, any call | 10 s of section reads (`DEADLINE_S`; the cold limit is 15 s) | sections and summaries not started by then are left out and named per id in `caveats`; every id still answers with its name, url and nav |

The text block must be compact JSON too (find-areas-levels PR 0, in review as #517). The tool tests keep every answer
under 512 KB, as today.

## 11. Old tools → new calls

| Old tool | New call |
|---|---|
| `get_area_overview` | `get([id])` |
| `get_area_evidence_pack` | `get([id], sections: ["pack"])` |
| `get_area_metric` | `get([id], select: ["layers.<metric>"])` |
| `get_flood_risk` | `get([pc \| uprn \| id], select: ["flood"])` |
| `get_rent_levels` | `get([id], select: ["rents"])` |
| `get_market_depth` | `get([id], select: ["market"])` |
| `get_nearby_sales_summary` | `get(["uprn:…"], select: ["nearby-sales"])` |
| `get_home_prices` | `get(["uprn:…"])` |
| `get_address_history` | `get(["uprn:…"], select: ["history"])` |
| `rank_areas_by_metric` | `query(saved: "metric:<id>")` |
| `rank_schools` | `query(kind: "school")` |
| `list_metrics` | `describe_data()` |
| `list_school_measures` | `describe_data(kind: "school")` |
| `evaluate_custom_criterion` | `query(saved: "custom:<preset>")` or `filters: [{custom: …}]` |
| `list_custom_presets` | `describe_data(kind: "custom")` |
| `find_similar_areas`, `match_areas` | `find_areas(like: id)` |
| `search_areas` | `search_places` |

- **Alias behaviour** (`tool_aliases.py`): for 30 days after W3 deploys, the old handler keeps answering unchanged,
  plus `moved: {to: {tool, args}, until: "YYYY-MM-DD"}` in the envelope and one caveat. The old tool stays listed with
  the one-line description "Moved: use get(…). Answers until <date>." and its old schema, so cached client tool lists
  keep working. After the date it answers `moved` with the new call and no data; it is removed one release later.
- `find_areas(like:)` does not exist yet: `find_similar_areas` and `match_areas` keep answering, without a sunset date,
  until it does.
- Calls to each alias are counted (`usage.py`, by tool name), so the sunset can be checked against live use.

## 12. Flags and rules

| Rule | How |
|---|---|
| flags | every data call runs under `feature_flags.public_call()`, as `/mcp` does now (preview flags withheld). Withheld keys stay, with null values, and the flag goes in `withheld`. |
| people | metrics with `descriptiveOnly` or `evidence.is_never_ranked`: no filter, sort, group stat, standout, related fact or compare leader. With `CLOSE_KNIT_CENSUS_RANKED` on, Census ranks as `/layers` does; the ethnicity, religion, language, birth-country, identity and passport tables stay out of `query` until the planned `CLOSE_KNIT_PEOPLE_CRITERIA` exists. |
| valuation | no per-home value anywhere; the `uprn` summary holds recorded facts only (`CLOSE_KNIT_PER_HOME_VALUATION` and `CLOSE_KNIT_HOME_VALUE` unchanged) |
| deprivation, income, social housing | ranked as on the site (owner, 2026-10-17 and 2026-10-18) |
| our traffic | tests and checks against prod send `X-Close-Knit-Team: 1` and a `ck-<what>` client name |

This design adds no FLAGS.md row: the new tools restrict nothing. A rollout switch, if W3 wants one, is not a
restriction and gets no row.

## 13. Tests

| Layer | File | What |
|---|---|---|
| unit | `test_data_ids.py` | every id form, bare codes, old aliases, errors, the names batch |
| unit | `test_data_catalogue.py` | each describe_data level, sizes, counts read from the catalogue, Census tables, place categories |
| contract | `test_data_sections.py` | each registry call equals the HTTP route body on fixtures (FastAPI TestClient); kinds per section; a flag off keeps the key with null |
| unit | `test_data_select.py` | paths, list mapping, `layers.<id>`, unknown path → `didYouMean` |
| unit | `test_data_get.py` | summary + index, sections all, full, layers with Census only via theme, compare rows and leaders, nav caps, the 10-id cap, budgets |
| unit | `test_data_query.py` | grammar validation, people and coverage guards, stable pages, `next.release`, named queries, school order equals `rank_schools` |
| SQL | `test_data_query_sql.py` | compiled SQL per grammar form (golden); no request text in SQL (ids with quotes, `;`, `--`); runs on the PostGIS harness `test_evidence_sql.py` uses |
| unit | `test_data_places.py` | category, brand, radius, the walk estimate label, licence, `get_place` |
| unit (W3) | `test_tools.py`, `test_tool_aliases.py`, `test_data_related.py`, `test_guidance.py`, `test_mcp_server.py` | 13 tools listed plus aliases, alias `moved` before and after the sunset, related never people, the catalogue lines in the instructions match the catalogue |
| prod (W3) | `agents/persona_checks.py` | `DA-describe` (≤ 4 KB), `DA-get-parity` (`get` `safety.crime` equals `/api/v1/areas/{id}/safety`), `DA-get-select`, `DA-compare`, `DA-unknown-path`, `DA-coverage` (air-no2 with england → error), `DA-query-lad` (England LADs, gigabit ≥ 90, sorted by price), `DA-query-school`, `DA-places` (PureGym near E17), `DA-alias`; each timed: p95 of a burst of 10 under 3 s warm and 15 s cold; sizes against §10 |

A persona-run finding about these tools becomes one of these checks before its fix (AGENTS.md).

## 14. File plan

Order: **W1a** (ids + envelope, a small PR) → **W1** and **W2** in parallel → **W3**. W1 and W2 add new files only;
W3 is the only workstream that edits existing files.

### W1: describe_data + get (new modules, no tool registration)

| File | Content |
|---|---|
| `api/area_api/data_ids.py` (W1a) | `Ref`, `parse`, `public_id`, `names`, id errors |
| `api/area_api/data_envelope.py` (W1a) | `DataError`, `wrap_v2`, defs merge, fact helpers (find_areas shape), the size budget cutter, sources per release |
| `api/area_api/data_catalogue.py` | `DescribeDataInput`, `describe_data(context, args)`, metric defs, coverage in words, Census tables, place categories and brands, the kinds and sections listing |
| `api/area_api/data_sections.py` | the section registry, the `scoped()` wrapper, headline and full projections, `register_provider()` for W2 and W3 |
| `api/area_api/data_select.py` | path parsing, extractors, list mapping, `didYouMean` |
| `api/area_api/data_get.py` | `GetInput`, `get(context, args, related=None)`, summary + index, sections, layers with theme/query, the compare view |
| `api/area_api/data_nav.py` | nav up, inside, nearby, act |
| `api/tests/test_data_ids.py`, `test_data_catalogue.py`, `test_data_sections.py`, `test_data_select.py`, `test_data_get.py` | §13 |

### W2: query + get_places (new modules, no tool registration)

| File | Content |
|---|---|
| `api/area_api/data_query.py` | `QueryInput`, `query(context, args)`, validation, guards, pages, standouts, the download URL, the `group_row()` provider for rgn layers |
| `api/area_api/data_query_sql.py` | grammar → `psycopg.sql` compiler, percentile in scope, coverage guard, timeout, caps |
| `api/area_api/data_query_schools.py` | school grammar → `school_rank` payloads |
| `api/area_api/data_saved.py` | named queries (§7.8) |
| `api/area_api/data_places.py` | `GetPlacesInput`, `get_places(context, args)`, `get_place(id)` |
| `api/area_api/data_csv.py` | CSV rows and the licence notice for a normalised query (the route is W3's) |
| `api/tests/test_data_query.py`, `test_data_query_sql.py`, `test_data_query_schools.py`, `test_data_saved.py`, `test_data_places.py` | §13 |

### W3: registration, aliases, related, prompts, docs

| File | Change |
|---|---|
| `api/area_api/tools.py` | register `describe_data`, `get`, `query`, `get_places`; wire the providers (`place`, rgn layers) and `related`; schema versions |
| `api/area_api/mcp_server.py` | `DataError` → MCP error result; an `explore-data` prompt next to `find-a-home`; widget tools unchanged |
| `api/area_api/tool_aliases.py` (new) | §11 alias wrapper, sunset date, `moved` |
| `api/area_api/data_related.py` (new) | §9 related facts |
| `api/area_api/guidance.py` | server instructions: the 13 tools, a 3-line catalogue (metrics by theme, Census, places, kinds) read from `describe_data` at startup, "call describe_data when unsure of a name" |
| `api/area_api/app.py` | `GET /api/v2/query.csv`; `/api/v2/tools` serves the new tools through `tools.py` |
| `api/area_api/tool_links.py` | `links.page` for the new tools |
| `api/area_api/home_search.py` | the `search_places` description points to `get`; nothing else |
| `agents/claude/plugin/skills/find-a-home/SKILL.md` | the new tool names in the journey |
| `agents/claude/plugin/skills/explore-places/SKILL.md` (new) | the explorer journey: describe_data → query → get → get_places |
| `agents/persona_checks.py` | the `DA-*` checks (§13) |
| `api/tests/test_tools.py`, `test_guidance.py`, `test_mcp_server.py`, new `test_tool_aliases.py`, `test_data_related.py` | §13 |
| `docs/mcp-first.md`, this page, `agents/README.md`, `server.json` (if it lists tools), the public repo sync | the tool list and status |

### Status (2026-10-31)

W1 (#522) and W2 (#521) are on main; W3 (#523) builds on main's modules (`data_places.area_names`, `data_ids.Named`;
`DataError.payload()` drops null fields). W3 built: `get`'s work limits (§10: 40 section reads, 10 s), a region's layers as medians of every covered, non-descriptive layer (12 per group query; 35 for London, ~1 s cold on the local copy), the four tools in `tools.py` (tag `data`, no old-field aliases), the place, rgn layers and saved
rankings providers, `tool_aliases.py` (16 aliases, `DEPLOY_DATE = 2026-10-31`, `SUNSET` = deploy + 30 days = 2026-11-30),
`data_related.py` (`get` only, when it has `select` or `sections`), DataError as an MCP error result whose whole
text is the JSON and as the REST 400/404 body, `GET /api/v2/query.csv` (`data_query.query(..., export=True)`:
up to 50,000 rows, 20 s, no budget or cache; rate class default at cost 10), `query` at cost 5 for page 1 and 2 for each later page, the catalogue
lines in the instructions (read from `describe_data()` at startup, a fallback line without a database), four
prompts beside `find-a-home`, the skills, the `DA-*` checks, the explorers. Not built: `related` on `query` and
`get_places`, a `get` rate class for `uprn:` reads, `find_areas(like:)`, the public repo sync.

## 15. Open risks

| Risk | Note |
|---|---|
| Census tables | the catalogue groups Census into 11 tables, not 52 as the board says; describe_data shows the real count |
| region ids | the board writes `uk:rgn:`, the database `uk:region:`; `data_ids` maps them in one place. Regions hold no metric rows, so rgn values are group figures from `query`: official where published, else weighted means |
| tool list size during the alias window | 13 new tools plus up to 17 listed aliases for 30 days; one-line alias descriptions keep the list small |
| `find_areas(like:)` | not built; two aliases have no sunset until it is |
| compact text block | the budgets assume #517's compact JSON text block; until it merges, answers cost about 2.7× in tokens |
| place filters at England scope | spatial counts over 2.58 m places can hit the 8 s timeout; `too-broad` caps them; a per-release `place_area_count` table (a new migration) is the fix if the `DA-*` p95 fails |
| section parity | the registry repeats the route wrappers; the contract test is what keeps them equal |
