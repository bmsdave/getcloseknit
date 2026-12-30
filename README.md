# Close Knit

Close Knit helps people choose where to live in England and see how a home's price or rent compares locally.
It ranks areas for a budget, commute and schools, with London in depth. It is a map site ([getcloseknit.com](https://getcloseknit.com)), a public API and a
remote MCP server that AI assistants call: recorded sale prices, rents, crime, schools, flood risk, noise,
deprivation, broadband, planning and commute times, from official open data. It is free, with no account.

Every tool answer is an evidence envelope: `value`, `confidence` (high, medium, low or none), the
`evidence[]` behind it, its `sources[]` (named releases with licence and methodology) and `caveats[]`.
Ranks and percentiles compare an area with its own region (`rankScope` names it), so an area in the North
West is ranked among the North West's areas and a London area among London's.

## Coverage

- **England**: every neighbourhood (2021 LSOA and MSOA) and local authority. Sold prices and £/m², rents,
  street crime, state schools and their results, flood risk, road, rail and aircraft noise, deprivation
  (IMD 2025), household income, Census 2021 tables, broadband, council tax, planning, listed buildings,
  conservation areas, food hygiene, nature sites and places from OpenStreetMap.
- **London in depth**: address-level sale history matched to floor areas, door-to-door commute times on
  the TfL network, school admissions and feeder schools, air quality (LAEI), street trees, urban heat,
  ULEZ and the Planning London Datahub. Tools that cover London only say so in their descriptions.

A figure the sources do not publish for an area is `null` with a caveat, never a guess. Close Knit never
gives a valuation of one home: it shows recorded sales and the range of prices in the area.

## Use it from your assistant (MCP)

```
https://getcloseknit.com/mcp
```

Streamable HTTP, no authentication. MCP Registry name: `com.getcloseknit/close-knit`. Step-by-step setup for
every assistant, with screenshots of each dialog: [getcloseknit.com/agents](https://getcloseknit.com/agents).

| Assistant | How to add it |
| --- | --- |
| Claude (app or claude.ai) | Settings › Connectors › Add custom connector. Name `Close Knit`, URL above. |
| ChatGPT | Plugins › Add › Add custom MCP server. Name `Close Knit`, URL above, No authentication. |
| Claude Code | `claude mcp add --transport http close-knit https://getcloseknit.com/mcp`, or the plugin with the `find-a-home` skill: `/plugin marketplace add bmsdave/getcloseknit` then `/plugin install close-knit@close-knit` |
| Codex | Add `[mcp_servers.close_knit]` with `url = "https://getcloseknit.com/mcp"` to `~/.codex/config.toml`. |
| Cursor | `~/.cursor/mcp.json`: `{"mcpServers": {"close-knit": {"url": "https://getcloseknit.com/mcp"}}}` |
| VS Code (Copilot agent mode) | Command Palette › MCP: Add Server › HTTP, paste the URL. |
| Gemini CLI | `gemini extensions install https://github.com/bmsdave/getcloseknit` (connector and guide) |
| Gemini, Grok, Perplexity, Le Chat, Manus, Windsurf | Add a custom connector with the URL above: [getcloseknit.com/agents](https://getcloseknit.com/agents). |

Agents without MCP can call the same tools over HTTP: `POST https://getcloseknit.com/api/v2/tools/{name}`
with the arguments as a JSON body; the tool index with JSON schemas is `GET /api/v2/tools`. Also
[llms.txt](https://getcloseknit.com/llms.txt), the [OpenAPI document](https://getcloseknit.com/openapi.json)
and the [server card](https://getcloseknit.com/.well-known/mcp/server-card.json), which lists every tool.

The tools: `find_areas`, `match_areas`, `find_similar_areas`, `open_shared_search`, `search_places`,
`get_commute` (choose where to live); `assess_listing`, `check_area_rent` (check a price or a rent);
`get_listing_search_links`, `build_watch_spec` (listings); `describe_data`, `get`, `query`, `get_places`,
`search`, `fetch` (data); `send_feedback`, `rate_answer`.

## Example answers

Answers from the live server, December 2026. Figures change with each data release.

**"How much crime is there around Clapham Junction?"** `search_places` finds the neighbourhood
(Clapham Junction & East Hill, SW11) and `get` with its id answers: 74.4 recorded crimes per 1,000 residents in the
12 months to September 2026, a higher rate than 59% of London's neighbourhoods; violence and sexual offences and
anti-social behaviour are the largest categories. Source: police.uk street crime, Open Government Licence v3.0.

**"Where in the North West are homes cheapest per square metre?"** `query` with `scope: "North West"`, sorted by
`price-per-square-metre`, puts a central Blackpool neighbourhood first at £905/m² (12 months to October 2026), then
three on Blackpool's South Promenade at £987/m². Source: HM Land Registry Price Paid with EPC floor areas.

**"My landlord wants £2,100 for a 2-bed in E17, up from £1,900 last November. Is that fair?"** `check_area_rent`
answers: average 2-bed rents in Waltham Forest rose 4.2% from November 2025 to November 2026, which would make the rent
£1,980; the proposed rise is 10.5%, £120 a month above that. It adds the tenant's rights on a rise (gov.uk) and a page
to send the landlord. Source: ONS Price Index of Private Rents, borough-wide, so never one home's market rent.

**"Help me find a 2-bed flat to buy in London under £600k, within 30 minutes of King's Cross."**
`search_places` resolves King's Cross, `find_areas` returns a ranked shortlist with each area's standing,
what it meets ("4 of 5"), its commute and ballpark price, and an "Open in Close Knit" link to the same search
on the map; `get_listing_search_links` then opens pre-filtered searches on the property portals.

## Data sources and licences

The data comes from official open data, mostly under the
[Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/):

| Data | Publisher | Licence |
| --- | --- | --- |
| Price Paid Data, UK House Price Index, INSPIRE polygons | HM Land Registry | OGL v3.0 (+ Price Paid conditions) |
| Energy Performance Certificates (floor areas, address matching) | MHCLG | EPC open data terms |
| Street-level crime | police.uk (police forces in England) | OGL v3.0 |
| School register, results, admissions, inspections | Department for Education, Ofsted | OGL v3.0 |
| Census 2021, Price Index of Private Rents, small-area income, Postcode Directory, boundaries | Office for National Statistics | OGL v3.0 |
| English Indices of Deprivation 2025, council tax, planning data | MHCLG | OGL v3.0 |
| Flood risk (NaFRA2) | Environment Agency | OGL v3.0 |
| Strategic noise maps, background air pollution | Defra | OGL v3.0 |
| Open UPRN, Open Names, Open Roads | Ordnance Survey | OGL v3.0 (OS OpenData) |
| Broadband coverage (Connected Nations) | Ofcom | OGL v3.0 |
| Journey Planner timetables, stations, cycle hire | Transport for London | TfL open data terms ("Powered by TfL Open Data") |
| Street trees, urban heat, Planning London Datahub | Greater London Authority | OGL v3.0 |
| Air quality (LAEI 2022) | Greater London Authority and TfL | London Datastore terms |
| Roads, stations, places | OpenStreetMap contributors | ODbL 1.0 |

The full list, with every release, what it is used for and the attribution a deployment must show, is
[DATA-LICENCES.md](DATA-LICENCES.md). Each answer lists its own sources in `sources[]`: keep those
attributions when you reuse the data.

## Repository

- `web/`: the Next.js and MapLibre GL JS site.
- `api/`: the FastAPI service: REST API, the MCP server (`api/area_api/mcp_server.py`, tools in
  `api/area_api/tools.py`) and discovery files (`/llms.txt`, `/.well-known/mcp/*`).
- `pipelines/area-analytics-ingest/`: source adapters that build dated releases.
- `agents/`: the Claude plugin and skill, the ChatGPT plugin and the MCP smoke tests.
- `extension/`: the browser extension.
- `contracts/`, `deploy/`, `ios/`, `android/`: API and style contracts, deployment, native clients.

Feature restrictions are default-off flags, listed in [FLAGS.md](FLAGS.md). The design system is
[DESIGN.md](DESIGN.md).

## Develop

```sh
cd web
npm ci
npm test
npm run typecheck
npm run build
npm run test:e2e
```

```sh
python3 -m venv .ae-venv && .ae-venv/bin/pip install "./api[test]"
cd api && ../.ae-venv/bin/python -m unittest discover tests
```

The default basemap is OpenFreeMap. Browser tests inject the local deterministic style endpoint and never
require external tiles. `./gate.sh --fast` runs the checks the git hooks run.

## Licensing boundary

This repository's code is licensed under Apache-2.0 by the adjacent `LICENSE` and `NOTICE`. That licence
does not cover data: OSM remains ODbL and each analytics release carries its source licence and
attribution separately (see `DATA-LICENCES.md`).

## Privacy

- Per-home figures are public records (HM Land Registry) matched to a UPRN via EPC (matching only: no
  certificate fields are served; guarded by `api/tests/test_minimisation.py`).
- `/privacy` is the privacy notice; the legitimate-interests assessment and the ICO registration checklist
  live in `docs/legal/`.
- Owners and occupiers can hide a home: `POST /api/v1/corrections` with `kind: privacy-objection` (uprn or
  addressId + e-mail), confirmed through an e-mailed link; confirmed homes vanish from search, history,
  property reads and tiles. `python -m area_api.objections list|revoke <id>|activate <id>|purge`
  administers requests; requests never confirmed are deleted after 30 days (on each new request, or by
  `purge`, e.g. from a daily cron). Notifications: `CLOSE_KNIT_CORRECTIONS_WEBHOOK` and/or
  `CLOSE_KNIT_SMTP_*` (both optional; the confirmation e-mail needs SMTP).
- Public endpoints are rate limited (`CLOSE_KNIT_RATE_LIMIT`, default 120/minute per client; tiles
  600/minute; `/health` exempt).
