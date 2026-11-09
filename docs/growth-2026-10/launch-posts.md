# Launch posts (drafts for the owner's review, 2026-10-27, updated 2026-10-30)

Nothing here is posted yet. Each block names the place, its rule, which story it tells and the text. Links go to https://getcloseknit.com.

Two stories ([build-in-public.md](build-in-public.md#две-истории)): **A, the map** (official data, every number sourced) and **B, ask your assistant** (a sourced shortlist from Claude, ChatGPT or Gemini). The B numbers come from a real MCP run on 2026-10-30 (release `rel-202610291438-planning-trends`). Rerun the same query before posting.

## 1. Hacker News: Show HN

Rule: a working product people can try without sign-up; don't ask for votes. One shot: post once multi-criteria shortlisting scores well in the persona runs (5.9/10 on 2026-10-30, docs/mcp-first.md).

### Variant A (map)

**Title:** Show HN: Close Knit – choose a London neighbourhood on official data, every number sourced

**Text:**
I built Close Knit, a free map of London's neighbourhoods (and area data across England) for people deciding where to live. It brings together HM Land Registry sale prices, ONS rents, police.uk crime, Ofsted and DfE schools, Environment Agency flood bands, road and rail noise, street trees and door-to-door commute times on TfL timetables. Every figure links to its source and release. There are no ads and no sign-in.

Two things I'd love feedback on:
- the "My match" ranking, where you put criteria in order and must-haves become filters;
- the MCP server (https://getcloseknit.com/mcp, no auth), which lets Claude, ChatGPT, Gemini or Cursor answer "where should we live?" with cited evidence instead of vibes.

Stack: FastAPI + PostGIS, Next.js, vector tiles. Happy to answer anything about the data joins (LSOA/MSOA, small samples, why there is no per-home valuation).

### Variant B (assistant)

**Title:** Show HN: Ask Claude or ChatGPT where to live in London and get a sourced shortlist

**Text:**
Close Knit is a free MCP server (https://getcloseknit.com/mcp, no auth) and map for people deciding where to live in London and England. Ask "2-bed under £600k, 30 minutes door to door to King's Cross, somewhere calm" and the assistant gets a ranked shortlist: of 618 neighbourhoods within 30 minutes on TfL timetables, 228 have 2-beds around that budget, and each pick comes with its HM Land Registry price evidence, police.uk crime rate and route (Homerton, E9: ~£490k ballpark, 27 min via Mildmay + Victoria). A web-search agent can find any single fact; the hard part is ranking thousands of areas on several criteria at once, with sources and caveats kept. Every shortlist opens on the map. I'd love feedback on where the ranking gets it wrong.

## 2. TfL Tech Forum: Show TfL

Story: A.

Rule: no spam; projects on TfL Open Data are welcome in this category.

**Title:** Door-to-door journey times from every London neighbourhood, on TfL timetables

**Text:**
Close Knit (https://getcloseknit.com) shows, for each London neighbourhood, door-to-door weekday-morning minutes to the places someone travels to: by public transport (R5 routing on TfL GTFS), by bike, by car and on foot. It is free, needs no sign-in, and sits next to prices, crime, schools and flood data so people can choose where to live. Powered by TfL Open Data. I'd welcome corrections from anyone who knows the edge cases (night services, interchanges, step-free access).

## 3. OpenStreetMap UK forum

Story: A.

Rule: OSM etiquette, no grandstanding; give attribution.

**Title:** Using OSM places to compare London neighbourhoods (and what we learned about tag coverage)

**Text:**
Close Knit (https://getcloseknit.com) lets people compare London neighbourhoods with criteria they build from OSM places: "more cafés than kebab shops", the nearest public pool or sports club by sport, playgrounds, EV chargers. © OpenStreetMap contributors, credited on the map. While building it we noticed gaps, for example in `sport=*` on leisure centres and in `access=*` on pools. I'm happy to share per-borough counts if that helps mappers. Feedback on how we read the tags is welcome.

## 4. weeklyOSM link suggestion (form)

One line: Close Knit: a London neighbourhood map where OSM places (cafés, pools, parks, EV chargers) become personal criteria – https://getcloseknit.com

## 5. Reddit r/dataisbeautiful [OC]

Story: A.

Rule: [OC] posts state the data source and tools in the first top-level comment.

**Title:** [OC] Median sale price vs minutes to central London, every London neighbourhood

The image is a scatter plot of LSOA median price per m² (HM Land Registry, last 36 months) against public-transport minutes to Bank (TfL timetables). Before posting I'll make it from our own release.

**First comment:** Sources: HM Land Registry Price Paid (OGL), ONS LSOA boundaries, TfL timetables via R5. Tools: PostGIS, Python, matplotlib. Interactive version with sources for every point: https://getcloseknit.com (free, no sign-in; I built it).

## 6. Reddit r/HousingUK, r/london, r/UKPersonalFinance (answers only)

Story: A.

Rule: no excessive self-promotion (r/UKPFF uses a 90/10 rule). Only answer real "which area?" questions, with facts first and the link last.

**Template:** [a 3–4 line answer with the specific prices, crime rate, schools and commute for the areas asked about, each with its source]
Disclosure: I built a free tool with these figures for every London neighbourhood, no sign-in: https://getcloseknit.com/area/…

## 7. Product Hunt

Story: A + B (after Show HN).

Rule: free; personal maker account; don't ask for upvotes.

**Name:** Close Knit
**Tagline:** Ask your assistant where to live and get a sourced shortlist
**Description:** A free map of London's neighbourhoods built on official open data: prices, rents, crime, schools, flood, noise, trees and commute times, every number with its source. No ads and no sign-in. It also works inside Claude, ChatGPT, Gemini and Cursor through its MCP server.
**Gallery:** the map, an area card, a "My match" shortlist and an assistant answer with sources.

## 8. PyData London: lightning talk (5 min, no product pitch)

Story: A.

**Title:** Joining HM Land Registry, police.uk and TfL on one neighbourhood grid: the traps
**Abstract:** Small samples, boundary changes (LSOA 2011 to 2021), deprivation deciles that cannot be compared across nations, and why we publish ranges instead of per-home valuations. Five minutes of lessons from building an open-data neighbourhood map.

## 9. Reddit r/ClaudeAI and r/mcp

Story: B. Rule: show the thing working; disclose that you built it; one post per sub, not cross-posted on the same day.

**Title:** I built a free MCP server that answers "where should we live?" with sourced shortlists (London + England)

**Text:** A 20–30 second screen recording in Claude: the King's Cross query → shortlist → "Open in Close Knit" on the map. Then: what the tools are (find_areas, get_area_overview, get_commute, assess_listing), that it needs no sign-in, how to add it (https://getcloseknit.com/agents), and one thing it still gets wrong. Disclosure: I built it; it's free.

