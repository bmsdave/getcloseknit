# Routing: what is left (2026-10-30)

Decision on 2026-10-30: England-wide routing was over-engineered, so it was reverted. The removed work was:
- regional R5 and OSRM runs, about 23k hubs, rail_approx, and migration 144 `travel_time_hub`;
- the `CLOSE_KNIT_ROUTING_ENGLAND` flag;
- the DfT JTS calibration.

Even after many fixes, our own times outside London were 1.4–2.8× DfT's. The full pipeline is on the local branch `claude/transport-routes-full-backup` (1f090dc6).

Rule from now on: don't build what we can't do well. Use an open dataset or an external API instead.

Shipped in PR #503 (live on prod 720dbbec):
- the 2 h cap;
- Flights to, behind migration 146 and `CLOSE_KNIT_FLIGHTS_CAA`;
- an "Exact route in Google" link, plus an embed behind `CLOSE_KNIT_GOOGLE_ROUTE_EMBED`;
- R5 walking at 4.8 km/h.

## Left to do

| # | What | Who | Notes |
|---|---|---|---|
| 1 | Check the Google route link and embed in the Day and Night themes | us | Not yet looked at. Places: trip rows on the area page, and the #1 place in the area popup. |
| 2 | Rank areas outside London from TTM 2023 | us, board first | See below. Today those places have no minutes or a straight-line estimate. |
| 3 | Load flights data on prod | us, when the owner turns the flag on | Tables are empty. On the host, in the api image: `etl_flights.py download <dir>`, then `load "$CLOSE_KNIT_DATABASE_URL" <dir>`. |
| 4 | Google Maps Embed key | owner | Google Cloud project, billing account, and a key restricted to getcloseknit.com. Set it as `CLOSE_KNIT_GOOGLE_EMBED_KEY`. The plain link works without it. |
| 5 | Car times and fresh timetables outside London | owner, only if needed | TravelTime API: a fixed annual licence, with caching rights set in the order. Ask for a quote. |

## TTM 2023 (item 2)

- **Source:** Urban Big Data Centre, Zenodo record 14778674 (version 2023.1), DOI 10.20394/bhdac1b2.
- **Licence:** Open Government Licence v3.0. Commercial use is allowed with attribution; add a DATA-LICENCES row.
- **Contents:** `ttm2023_lsoa.zip` (1.2 GB). It holds LSOA→LSOA travel times across Great Britain, capped at 150 min:
  - public transport, leaving at 07:00 and at 21:00;
  - bicycle;
  - walking.
- **Gaps:** LSOA 2011 codes, so map them to 2021. No car.
- **Fit:** area → the LSOA of a pinned place. This gives minutes for ranking only. Mark them "≈", and the Google link shows the exact trip.
- **Keep it small:** one loader and one table, no routing of our own.

## No longer needed

- Rail Data Marketplace sign-up: it was only for our own rail times.
- DfT JTS calibration.
- Rerunning the regional matrices.
