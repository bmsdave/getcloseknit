# New-user feedback fixes (2026-11-08 chat) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix the two bugs and five UX problems a first-time user (house buyer, office on Clifton St EC2A, home search from East Village E20) hit on 2026-11-05 and 2026-11-08.

**Architecture:** Two server/client bugs first (pin commute minutes, search Enter race), then four web UI changes on the map (My match feedback, FAB labels and contrast, reach panel collapse, price drill-down). Each task is one PR-sized change with its own failing test first (AGENTS.md: a persona finding becomes a failing test before its fix).

**Tech Stack:** Python API (`api/area_api`, pytest), Next.js web (`web/src`, `tsx --test tests/*.test.ts`, Playwright `web/e2e`).

**Spec:** the feedback itself, summarised here (no separate spec):

| # | What the user said | Verified | Task |
|---|---|---|---|
| F1 | Travel-to pin East Village → Clifton St picked a bus, 48 min; Central line is ~33-40. The area fell out of a ≤45 Must. | `get_commute` on prod now says 40 (range 32-40) via TfL live; pin scoring uses a different path (R5 hub matrix + walk leg, `personal_places.py:410-470`, no TfL check), not yet checked | 1 |
| F2 | Typed "clifton street", landed in Clifton South NG11 | API is right (`/api/v1/search?q=clifton%20street` → EC2A addresses). Client bug: `submit()` in `site-search.tsx` takes `results[0]` from the previous query ("clifton" → NG11 MSOAs) while the new one loads | 2 |
| F3 | Pressed the top button (My match), nothing happened; it "goes inactive" after tapping areas | Button never shows busy; `styles/layout.css:246-255` restyles it as a plain chip when an area is open | 3 |
| F4 | Unclear what the yellow sparkle and wand buttons do; the blue locate button blends into the hatched dark map | Only native `title`s (`map-layers.tsx:166-209`, `~407`) | 4 |
| F5 | TTM disclaimer takes half the reach panel; two scenarios (reach + My match) on screen at once, reach cannot be hidden | `reach-panel.tsx:311-356`, caveats from `api/area_api/reach.py:93-100`; both panels mount independently (`close-knit.tsx:570`, `:881-884`) | 5 |
| F6 | Clicks a price, wants the sales behind it, no obvious way | `PriceTypes` (`area-price.tsx:25-77`) only filters the chart | 6 |

## Global Constraints

- Base: `origin/main` at a3de2f72 (branch `claude/new-user-feedback-fixes`). Line numbers above are from that commit.
- UI work follows [DESIGN.md](../../../DESIGN.md) and [web/AGENTS.md](../../../web/AGENTS.md); both themes (Day red `--primary` #c0352c, Night yellow #f6c445) must pass.
- Attribution stays visible: "Travel times: TTM 2023, Urban Big Data Centre, University of Glasgow (Verduzco Torres and McArthur), Open Government Licence" and "Powered by TfL Open Data" are shown with every minute (DATA-LICENCES.md). Only the methodology text may collapse.
- Any check against production sends `X-Close-Knit-Team: 1`.
- No data is withheld by these changes, so no new flag. If a task ends up hiding data, add a FLAGS.md row.
- MCP first (docs/mcp-first.md): Tasks 1-2 also change what agents get; run `test_commute.py`, `test_personal_places.py`, `test_site_search.py` with every API change.

## Review Focus

1. A pin far from any of the 32 hubs (> `HUB_SNAP_KM` 1.5 km): Task 1's fix must not make the straight-line fallback the faster, lower answer. Test in Task 1.
2. Typing fast then tapping a stale row on mobile (not Enter): it must take the row the user saw, but Enter must never take a stale list. Test in Task 2.
3. My match pressed twice while computing: one job, not two. Test in Task 3.
4. Reach panel collapsed, then the user changes minutes from the URL (`reachMinutes=`): the summary chip shows the new value. Test in Task 5.
5. Area with no sales of the chosen type: the drill-down link is hidden, not "See 0 sales". Test in Task 6.

---

### Task 1: Pin commute minutes agree with get_commute (F1)

**Files:**
- Modify: `api/area_api/personal_places.py:410-470` (`_place_rows`), `api/area_api/commute.py:348` (`routed_minutes`)
- Modify: `agents/golden_facts.json` (add the pair)
- Test: `api/tests/test_personal_places.py`, `api/tests/test_commute.py`

**Interfaces:**
- Produces: no new names. The pin row's `raw_value` for transit must be ≤ the top of `get_commute`'s `modes.transit.range` for the same area and point.

- [ ] **Step 1: Write the failing test** `test_pin_minutes_match_commute_east_village_clifton_st` in `test_personal_places.py`: area `uk:lsoa:E01034213`, point (51.524001, -0.081165), mode `transit`. Assert the place row's `raw_value <= 45` and `raw_value <= get_commute(...)["value"][0]["modes"]["transit"]["range"][1]`. Use the same fixture DB the existing `test_personal_places.py` tests use. Also add the pair to `agents/golden_facts.json` (TfL said 40, range 32-40 on 2026-11-09, departing Wed 08:30).
- [ ] **Step 2: Run** `cd api && pytest tests/test_personal_places.py -k east_village -v`. Expected: FAIL with the value it computes now (record it in the commit message; it is the number the user saw).
- [ ] **Step 3: Diagnose with superpowers:systematic-debugging.** Compare `routed_minutes` (R5 median to hub `shoreditch-high-street` + 8 min walk) against the get_commute path. The likely causes are the hub chosen, the median instead of the range low, or the walk leg counted twice. Write the cause in one line in the commit.
- [ ] **Step 4: Fix it at the cause** in `commute.py`/`personal_places.py`. If the cause is the hub snap, try every hub within `HUB_SNAP_KM` and keep the smallest total. Do not add live TfL calls to scoring (quota; DATA-LICENCES TfL row).
- [ ] **Step 5: Add Review Focus 1 test** `test_pin_beyond_hub_snap_keeps_lower_bound`: a point 3 km from every hub still returns `lowerBound: True`, `quality: "fallback"`.
- [ ] **Step 6: Run** `cd api && pytest tests/test_personal_places.py tests/test_commute.py -q`. Expected: all pass.
- [ ] **Step 7: Commit** `git commit -m "Pin commute: East Village to Clifton St matches get_commute"`.

### Task 2: Search Enter never takes a stale list; streets rank first (F2)

**Files:**
- Create: `web/src/lib/search-submit.ts`
- Modify: `web/src/components/site-search.tsx:190-260` (hook state and `submit`)
- Modify: `api/area_api/evidence.py` (`search_site` ~l.1060, `_street_results` ~l.2840)
- Test: `web/tests/search-submit.test.ts`, `web/e2e/site-search-race.spec.ts`, `api/tests/test_street_search.py`

**Interfaces:**
- Produces: `pickOnSubmit(results: SearchResult[], resultsFor: string, query: string, activeIndex: number): SearchResult | "wait"`, which returns `"wait"` when `resultsFor !== query`. The hook keeps a `resultsFor` string set together with `results` in the `debounceSearch` callback.

- [ ] **Step 1: Write the failing unit test** `web/tests/search-submit.test.ts`: (a) `pickOnSubmit([ncl], "clifton", "clifton street", 0) === "wait"`; (b) `pickOnSubmit([ec2a], "clifton street", "clifton street", 0) === ec2a`; (c) `activeIndex` 2 picks `results[2]`.
- [ ] **Step 2: Run** `cd web && npx tsx --test tests/search-submit.test.ts`. Expected: FAIL, module not found.
- [ ] **Step 3: Implement** `pickOnSubmit` in `search-submit.ts`. In `site-search.tsx`: store `resultsFor` beside `results`, and `submit()` sets `submitted.current = query` on `"wait"`. A tap on a visible row still calls `choose(row)` directly (Review Focus 2).
- [ ] **Step 4: Write the e2e test** `site-search-race.spec.ts`: route `/api/v1/search?q=clifton*` with "clifton" answering at once (NG11 rows) and "clifton street" after 600 ms (EC2A rows). Type "clifton", wait for the list, type " street", press Enter at once. Expect the map URL or the pin label to contain "EC2A", never "NG11".
- [ ] **Step 5: Run** `cd web && npx tsx --test tests/search-submit.test.ts && npx playwright test e2e/site-search-race.spec.ts`. Expected: PASS.
- [ ] **Step 6: Write the failing API test** `test_exact_street_name_returns_street_row_first` in `test_street_search.py`: `search_site("clifton street")` → `results[0]["kind"] == "street"`, label "Clifton Street", secondary label contains "EC2A". Today street rows only appear when nothing else matches, so the user's office pin is labelled "Eighth Floor Premises, Quick House…".
- [ ] **Step 7: Implement** in `evidence.py`: when the query ends in a street word (street, st, road, rd, …; reuse the normaliser in `test_search_normalisation.py`'s module) and OS Open Names has an exact match, put street rows before address rows. Among several exact streets of that name, London first, then most recorded sales.
- [ ] **Step 8: Run** `cd api && pytest tests/test_street_search.py tests/test_site_search.py tests/test_search_ranking.py -q`. Expected: all pass.
- [ ] **Step 9: Commit** `git commit -m "Search: Enter waits for the current query; exact streets lead"`.

### Task 3: My match always answers the tap (F3)

**Files:**
- Modify: `web/src/components/map-layers.tsx:166-209`, `web/src/components/close-knit.tsx:238` (`findMyArea`), `web/src/styles/layout.css:246-255`, `web/src/components/personal-match-panel.tsx:219-222`
- Test: `web/e2e/match-button-feedback.spec.ts`

**Interfaces:**
- Consumes: the existing match job state that drives `match-busy` in `personal-match-panel.tsx`.
- Produces: `.find-my-area[aria-busy="true"]` while a job runs.

- [ ] **Step 1: Write the failing e2e test** `match-button-feedback.spec.ts`: delay the match route by 5 s, open an area (tap the map), click My match. Within 300 ms expect the My match panel to be visible with the `match-busy` text, and the button to have `aria-busy="true"`. Click again: assert exactly one match request was sent (Review Focus 3).
- [ ] **Step 2: Run** `cd web && npx playwright test e2e/match-button-feedback.spec.ts`. Expected: FAIL.
- [ ] **Step 3: Implement.** The click opens the panel first, then starts the job. A second click while busy only focuses the panel. The button shows a spinner ring (reuse the `locate` spin from `map-layers.tsx:~407`) with `aria-busy`. Remove the "plain chip" restyle in `layout.css:246-255` when an area is open; the button keeps its look and stays usable.
- [ ] **Step 4: Run** the spec plus `e2e/cuj-01-my-match.spec.ts` and `e2e/match-polish.spec.ts`. Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "My match: open the panel at once and show it is working"`.

### Task 4: Map buttons say what they do and stand out (F4)

**Files:**
- Modify: `web/src/components/map-layers.tsx:166-209` and `~407`, `web/src/styles/knit-ui.css:66-69`, `web/src/components/guided-search.css:2`
- Test: `web/e2e/map-rail-labels.spec.ts`

**Interfaces:**
- Produces: visible text "My match" and "Help me choose" on the two primary map buttons.

- [ ] **Step 1: Write the failing e2e test** `map-rail-labels.spec.ts` at 1280×800 and 375×812, both themes. `getByRole('button', { name: 'My match' })` and `{ name: 'Help me choose' }` have visible text (not only `title`). The locate button's background differs from the map's: compute contrast of its border/background against the Night map background token from `app/globals.css` (read with `getComputedStyle`), ≥ 3:1 (WCAG non-text).
- [ ] **Step 2: Run** `cd web && npx playwright test e2e/map-rail-labels.spec.ts`. Expected: FAIL.
- [ ] **Step 3: Implement.** Desktop: the two primary buttons become extended FABs (icon + label). Mobile: the label shows until the first use of that button, then collapses to the icon; remember it in `localStorage` inside try/catch (the page must work without it). Locate: neutral surface (`--surface`) with a 1 px `--border` and a cobalt icon, the same as layers/pin. Choose exact tokens from DESIGN.md.
- [ ] **Step 4: Run** the spec plus `e2e/guided-search.spec.ts`. Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Map rail: labelled primary buttons, visible locate button"`.

### Task 5: Reach panel collapses; one scenario at a time (F5)

**Files:**
- Modify: `web/src/components/reach-panel.tsx:311-356`, `web/src/components/close-knit.tsx:570,881-884`, `web/src/components/map-layers.tsx:245`
- Test: `web/e2e/reach-panel-collapse.spec.ts`

**Interfaces:**
- Produces: `ReachPanel` prop `collapsed: boolean` plus `onToggle()`; `close-knit.tsx` sets `collapsed=true` when the My match panel opens on viewports ≥ 768 px.

- [ ] **Step 1: Write the failing e2e test** `reach-panel-collapse.spec.ts` with `?reach=E01000001&reachMinutes=45`: (a) the methodology text "Minutes come from TTM 2023…" is hidden behind an "About these minutes" disclosure, and the one-line attribution stays visible; (b) the panel has a collapse button, and collapsed it shows one line "≤45 min · Public transport · Weekday morning"; (c) opening My match collapses the reach panel; (d) after navigating to `reachMinutes=30` the line says "≤30 min" (Review Focus 4).
- [ ] **Step 2: Run** `cd web && npx playwright test e2e/reach-panel-collapse.spec.ts`. Expected: FAIL.
- [ ] **Step 3: Implement.** A `<details>` for the API caveats (`CAVEAT_MODEL_TTM`, `CAVEAT_WALK_TTM`); `ATTRIBUTION_TTM` stays as a single line outside it. Add a collapse toggle and summary line. Closing the panel turns the overlay off, which is the existing way.
- [ ] **Step 4: Run** the spec plus `npx tsx --test tests/reach.test.ts tests/reach-route.test.ts`. Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Reach panel: collapsible, methodology folded, yields to My match"`.

### Task 6: A price leads to the sales behind it (F6)

**Files:**
- Modify: `web/src/components/area-price.tsx:25-77`, `web/src/components/market-section.tsx:490`, `web/src/components/area-full-page.tsx:685`
- Test: `web/e2e/price-drilldown.spec.ts`

**Interfaces:**
- Consumes: `app/api/v1/areas/[id]/recent-sales`.
- Produces: area page anchor `#recent-sales` that reads `?salesType=flat|terraced|semi|detached` and opens the fold filtered.

- [ ] **Step 1: Write the failing e2e test** `price-drilldown.spec.ts`: on an area card, click the "Flats" price, then a "See N flat sales" link appears; following it opens the area page with the Recent sales fold open and only flats listed. For a type with 0 sales there is no link (Review Focus 5).
- [ ] **Step 2: Run** `cd web && npx playwright test e2e/price-drilldown.spec.ts`. Expected: FAIL.
- [ ] **Step 3: Implement** the link under the selected type in `PriceTypes`, and the `salesType` filter and auto-open in the Recent sales fold.
- [ ] **Step 4: Run** the spec plus `npx tsx --test tests/price-history.test.ts`. Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Prices: link each type to its recent sales"`.

### Task 7: Whole-branch check

- [ ] `cd api && pytest -q`, `cd web && npm test && npx playwright test`, `./gate.sh`. All pass.
- [ ] On a local build, repeat the user's path at 375×812 in Night: search "clifton street", pin it as Travel to, Must ≤45, transit. East Village (E20) is in the result. Screenshot once for the PR.

## Not in this plan (owner actions or separate projects)

- Match computation takes minutes; this is the root of F3. Task 3 only makes the wait visible. Speed is its own perf project (see `web/tests/match-jobs.test.ts`).
- Owner promises: send the user a preview link with flags on, and the Chrome extension for Rightmove/Zoopla.
- Product ideas from the chat (new-builds layer and developer referrals, content and infographics for organic reach): roadmap notes, not fixes.
