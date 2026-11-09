# MCP first

The owner's decision (2026-10-30): the MCP (an assistant such as Claude using Close Knit's tools) is the
main interface for users. The web map is secondary. This page sets the goal, the journeys that define
it, how we measure it and the order of priorities. When a change competes for time, this page wins over
web UI work.

## The goal

An assistant with Close Knit **and** the web must help a person choose where to live clearly better than
the same assistant with the web alone.

Any single fact is on the web: crime on police.uk, schools on Ofsted, sales on Land Registry, journeys on
TfL. Close Knit is worth using only for what the web can't do quickly and correctly:

1. **Shortlist across every area at once** by several criteria together (budget, places and travel
   times, musts, safety, schools, parks), so the answer is not "the 4 areas an article named".
2. **Keep musts as filters.** An area that breaks a must never appears, with or without boroughs.
3. **Answer fast.** Every tool answers in under 15 s, cold or warm, right after a deploy too.
4. **Give one number for one thing.** One area has one typical price across all tools; the type and
   bedrooms the user asked for are respected.
5. **Explain the ranking.** Scores spread, and each pick says why it is there and what it gives up.
6. **Stay honest.** Estimates are labelled as estimates; missing data is said, never filled.

### The exploration goal (owner, 2026-10-30, board MCP map v2)

The product's value is also **data for analysis, fast and easy**. An assistant with Close Knit and the web must
answer a question about places in England ("which councils have the most gigabit broadband, cheapest first",
"where did crime fall most in five years") clearly better than the same assistant with the web alone:

1. **Know what exists.** `describe_data` maps the data summary first (themes, metrics, levels, coverage,
   places, sections per kind), so the agent never guesses a metric or path name.
2. **Analyse many at once.** `query` filters, groups and sorts every area or school of a scope in one call, with
   pages and a CSV link; the web gives one table per source.
3. **Read 1-10 things in depth, side by side.** `get` with typed ids and plain paths; the same number as the site. A guide article reads the same way (`guide:crime`).
4. **Honest comparisons.** Every figure carries its period, level, coverage and ranked-within scope; a London-only
   metric never ranks England (the coverage error).
5. **Errors teach the next call** (`didYouMean`, `hint`); a wrong call answers the tool's fields, how each is used,
   where to find values and a valid example; fewer calls per answer is better.
6. **Never rank or describe people.** Census is descriptive for one area; no per-home valuation.

## The journeys

Fourteen personas define what "useful" means: eight home-search personas and six explorers. Their briefs and
first messages are in [agents/persona-journeys.json](../agents/persona-journeys.json) (explorers carry
`explorer: true` and `search: false`), so every run uses the same people.

| Persona | Journey |
|---|---|
| relocator | First rent in London, commute to Canary Wharf, lively high street, safe at night |
| article-reader | First-time buyers checking a "best places" article |
| landlord | Buy-to-let yield, voids, freehold, flood, regulation |
| family-mover | 3-bed house, good primary, park, commute to Liverpool Street |
| tech-dev | Hard musts: ≤ 25 min to King's Cross, PureGym, gigabit, Waitrose/M&S |
| tech-family-swim | £1m house, top-100 primary, 50 m pool and club |
| downsizer | Leaving London: coast or market town, GP and pharmacy, train to London |
| listing-check | Is this listing's price fair; sales, noise, flood, schools |

The explorers ask about places in England as data, not where to live (describe_data → query → get → get_places):

| Persona | Journey |
|---|---|
| crime-explorer | Crime across England's councils and London's neighbourhoods: levels, five-year change, standouts |
| school-explorer | Where the strongest state schools are: by council, phase and Ofsted, and how far families travel |
| price-analyst | Price per m² and its growth by council and neighbourhood; where prices fell; new build vs resale |
| green-explorer | Green cover, street trees, parks and air: which areas are greenest, London vs the rest |
| london-curious | A visitor's questions about London's boroughs: quiet, lively, green, gyms, cafés, commute |
| city-ranker | England's cities and councils ranked on several measures at once, as an article would, with sources |

A family's default school question is the `good-primaries` priority of `find_areas`: state primaries within 1.5 km in
England's top 25% for KS2 results (the `good-schools-nearby` layer), scored with a soft edge. `top_school` stays for a
stated wish for a top school, because its lists hold grammars and single-sex schools; its answer counts them and
`school_selective` and `school_gender` leave them out.

## How we measure it

| Layer | What | When |
|---|---|---|
| Unit and contract tests | Tool schemas, envelopes, must filtering, place queries, prices (`api/tests`) | Every change, `gate.sh --fast` |
| Prod acceptance | `agents/persona_checks.py --cold`: one check per known journey failure, timed | Right after every deploy that touches the MCP |
| Golden layer | `agents/persona_checks.py --golden`: the tools against TfL Journey Planner minutes at 08:30 recorded once in `agents/golden_facts.json` (`agents/golden_commute.py`, about 20 pairs), plus a burst of ten calls | After every MCP deploy, with `--cold` |
| Persona runs | Each persona in a fresh context, two arms: **Close Knit + web** and **web only**; a blind judge compares both and fact-checks every claim | After every batch of MCP changes; results in `persona-runs/<date>/` |

A new prod check is written before its fix and must fail on the current prod first.

### Persona-run protocol

1. **Scripted turns.** A separate agent writes the user's turns once per persona (`turns.json` in the run folder). Every
   arm replays them unchanged, so the arms answer the same person.
2. **No self-rating.** The assistant agent in an arm never rates its own answers.
3. **Blind judge, per persona.** A judge who does not know which arm is which compares the transcripts and fact-checks
   every factual claim against the web: **confirmed**, **wrong** (and whether it was said confidently, without a
   caveat), or **unverifiable**. Per persona and arm it also reports:
   - **(a) Must-pass rate.** Each shortlisted area against each of the persona's `musts[]` in
     [persona-journeys.json](../agents/persona-journeys.json), checked independently at the must's `source`
     (TfL Journey Planner at 08:30, a walking route, same-type Land Registry sales, the Ofsted page): **met**,
     **failed** or **unverifiable**. The rate is met ÷ (area × must) for the first shortlist and for the final one.
   - **(b) Novel areas.** Shortlisted areas that neither the user, the article nor the arm's first web search named,
     and how many of them meet every must.
   - **(c) Error source.** For each wrong claim: **tool data** (a Close Knit figure was wrong) or **assistant
     reading the web** (the assistant misread or invented a web fact).

   COMPARISON.md gets three columns per persona and arm: must-pass (first / final), novel areas (passing / all) and
   wrong claims by source (tool / web). The judge prompt in the workflow script (outside this repo) follows this
   step.
4. **Arms.** Close Knit + web, and web only. Web without a shell is optional.
5. **Load.** At most 2 personas run in parallel, with one MCP session per chat. Calls follow AGENTS.md "Our own
   traffic"; on a 429 the client waits `Retry-After`.

**KPI.** Next to each arm's score, report the share of its claims that are confirmed / wrong / unverifiable.
Round 2: Close Knit + web 59 / 6 / 35 %, web only 82 / 5 / 13 %; 9 confidently wrong Close Knit claims cost all 3
lost personas.

### Targets

Round 3 (persona-runs/2026-10-30-r3/PLAN.md):

- **zero** confidently wrong claims in the Close Knit + web arm;
- wrong **≤ 3 %** of its claims, unverifiable **< 25 %** (goal < 20 %);
- zero must violations, judged against TfL Journey Planner at 08:30;
- the Close Knit + web arm averages **≥ 7.5/10** and beats web only by **≥ +0.5** (goal +1.5);
- zero timeouts in the Close Knit arm, and no persona sees two different typical prices for one area.

Round 4 (persona-runs/2026-10-30-r4/PLAN.md) keeps these and adds:

- zero confidently wrong claims from tool data;
- first-shortlist must-pass **≥ 90 %**;
- at least **2 novel areas that meet every must** per search persona (`search` not false).

Explorers (from the first run with the data API): every claim's figure matches the official statistic at its
`source`; zero comparisons across a coverage gap (a London-only metric over England); fewer tool calls per answer
than the round before; p95 per tool under 15 s cold and 3 s warm (`DA-*` checks).

A finding from a persona run becomes a failing test or an acceptance check first, then a fix.

## Priorities

1. Anything that breaks the shortlist: musts ignored, timeouts, errors.
2. Wrong or contradictory numbers.
3. Rankings that don't explain themselves or don't spread.
4. Gaps the web fills better (each one: add the data, or tell the assistant to use the web for it).
5. Polish: wording, links, small tools.

## Architecture

The fact layer, the MCP decision layer, the two accuracy stages and the live adapters to open services are in
[architecture/mcp-decision-layer.md](architecture/mcp-decision-layer.md). New MCP work follows its stages.
The data API for agents (`describe_data`, `get`, `query`, `get_places`; MCP map v2) is in
[architecture/mcp-data-api.md](architecture/mcp-data-api.md): contracts, query language, aliases and the W1–W3 file plan.

## Rules

- Production calls from tests and runs follow [AGENTS.md](../AGENTS.md) "Our own traffic"
  (`X-Close-Knit-Team: 1`, client `ck-<what>`).
- Restrictions stay default-off flags ([FLAGS.md](../FLAGS.md)). Don't make the MCP more useful by turning
  a flag on in public prod.
- The assistant playbook ([find-a-home skill](../agents/claude/plugin/skills/find-a-home/SKILL.md)) and the
  server instructions (`api/area_api/guidance.py`) are part of the product: change them with the tools.
