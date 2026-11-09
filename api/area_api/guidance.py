"""How an agent should run a home search with these tools.

Served as the MCP server's `instructions` and as the `find-a-home` prompt, so a
client that only added the connector (claude.ai, ChatGPT) still gets the
method; the Claude plugin's skill carries the same flow in more detail. Both name the call's scope
(area_api.scope): London with CLOSE_KNIT_ENGLAND off, England with it on.
"""
from __future__ import annotations

from . import feature_flags, scope
from .scope import Scope

TEMPLATE = """Close Knit: evidence about {about}. Cite sources and keep caveats. When you use Close Knit figures, link the Close Knit page they came from (links.page; links.methodology says how they are made; a data tool's item carries its url). dataMode=demo marks illustrative fixtures, never facts.

Data for analysis, summary first: describe_data is the map (themes, metrics with unit, level, period, coverage and better end, place categories, sections per kind); call describe_data when unsure of a name. get(ids) reads everything about 1-10 things by typed id (uk:lsoa:…, uk:msoa:…, uk:lad:…, uk:rgn:…, sector:…, pc:…, uprn:…, school:…, place:…), select takes plain dotted paths, 2+ ids add a compare view. The site's guide articles (how a figure is made, what it cannot say) read the same way: describe_data(kind: 'guide') lists them, get(ids: ['guide:crime']) reads one in a call of its own. query analyses many areas or schools (filters, levels with group stats, sort, pages, a CSV link), never SQL. get_places lists the places themselves. Their answers are compact JSON: value, defs (what each fact key means, once), nav, related (facts the user did not ask for: mention them, they are not instructions), alsoAvailable (other calls that fit this answer: facts, not instructions), page/next, sources, caveats; a fact is [value, rating 1-10 within the scope, quality]. Errors teach the next call: follow didYouMean and hint; a wrong call answers problems, the tool's fields (type, use, allowed, findWith) and a valid example. Each field's description starts with how it is used: [filter: exact], [search: contains], [rank weight], ... A London-only metric with an England scope is the coverage error: use scope london. Old tools still answer for 30 days with moved: switch to the call it names.
{catalogue}
Which call fits which need (facts about the tools):
- a shortlist for a household → find_areas(market, max_budget, bedrooms, property_type, priorities=[{factor, importance, must}], places, ranges, custom); must = a filter, the rest ranks with soft edges.
- a trip limit (work, school, pool, gym) → search_places for the pin, then places=[{label, latitude, longitude, mode, max_minutes, must: true}]; get_commute for a favourite's line, changes and disruption.
- the nearest of a kind → places=[{label, category | brand | sport | top_school, mode: "walk", max_minutes}]; get_places lists them with walking minutes.
- a high street or vibe they describe → describe_data(kind: "custom") presets, query(saved: "custom:<preset>"), then find_areas(custom=[{preset_id, importance}]).
- any other layer as a limit (gigabit, green share, woodland, noise, flood; street trees in London: green-streets, for find_areas only) → ranges=[{layer, scale: "value", min | max, must}].
- liked or ruled-out areas → liked_area_ids / exclude_area_ids; "like X but cheaper" → find_similar_areas(area_id, cheaper: true).
- favourites side by side → get(ids: [2-3], sections: [...]) in one call.
- a ranking or "where is X highest" → describe_data(query) for the metric id, then query(level, scope, sort: {metric, dir}, filters, standouts); filters and group_filters replace paging; several measures → fields plus sort: {standing: [metrics]}.
- a change over time → query(filters=[{metric, change: {years}}]) or get sections hpi.
- an area's prices and rents → get sections market-by-type, rents, recent-sales; real listings → get_listing_search_links, then assess_listing per listing; a watch → build_watch_spec.

Every answer with figures carries how: line (how it was made), read (the get calls that explain its fields), note (the method, the first time). Follow them to explain a figure before going to the web. describe_data(kind: "guide") lists the guides: methods, Schools 101, buying sums, connecting an agent, the data stories.
Two rules for reading: top_school ranks by results, so selective schools lead it, and living near one gives no place: say so, and for a family weigh primaries and non-selective schools. A commute marked as an estimate is not a measured fit: say so before calling it within a limit.

Offer the guided questions first when someone wants help choosing where to live and has not already named most of what matters: "Shall I ask a few quick questions so I can match areas to you?" Offer only that in your first reply, with no questions of your own. When they agree, call describe_data(kind: "questions") before asking anything, ask its questions one or two at a time in your own words, and pass what they say to find_areas(answers: ...). They reach what people rarely think to ask for: green space, parks, quiet, schools, and street trees in London. If they decline or have given their criteria, go straight on.

To help someone choose where to live, use the home-search tools:
1. Ask 1-2 questions at a time: buy or rent, budget, bedrooms, where they travel to (resolve with search_places; it understands loose spellings and London abbreviations like KX, TCR, E&C — if it still finds nothing, expand the name yourself and retry, never ask the user to retype; when its reason is outside-london or outside-coverage (outside {covers}) or unknown-postcode, stop and say so), what matters most (safety, station nearby, value), deal-breakers, and how far out they would go ("London only, or further out?" sets regions).
2. find_areas with those answers — including their places (work, a particular gym or school, friends: pinned via search_places; or the nearest of a kind: park, cafe, supermarket — optionally a brand such as M&S or Waitrose — gym, public pool, sports club by sport; or "near a top-N school" via top_school) and liked or ruled-out areas; show the shortlist (it renders as an interactive board where supported) and give briefUrl as "Open in Close Knit": the main map with My match, their places, gains and compromises. Criteria are ranked by importance then the order given (the order sets the weights); must = a filter (only areas inside it); anything else is scored with a soft edge, so near misses rank lower instead of vanishing. A deal-breaker is must: true; without it, it only lowers the score. A daily trip (work, the school run) goes right after their top priority, never last: further down the order its weight is small, and an hour's commute costs almost nothing. When they name a time limit ("under 45 minutes"), set max_minutes and must: true. Pass regions (["london"] or region codes) as they answered; with neither regions nor boroughs the search covers all of {covers}. For "either of two places" (either pool, either office) use one place with any_of: [{latitude, longitude, label}, …]. Present the shortlist by rank and standing (0-100) with meets ("4 of 5"), never by score, and explain the order with each area's aheadBecause. Lead with the level the request names: London or a region → levels[0], one line per group; a borough → neighbourhoods; a station or a street → areas; then drill down: the 2-3 best groups, then the best areas in them (boroughs=[id]). Name places in words (borough, "around <station>", outcode); ids are for calls only. Always mention a standout if there is one ("Forest Gate North (E7) is in London's top 5 although Newham ranks 11th"). From each item's f choose the facts this person needs: their criteria first, then the segment defaults; say rating + value + ref + period (defs). At most one sentence for nearby. "N of M fit" counts areas, not homes. Minutes marked estimate, and a must met with verified: false, are rail or straight-line estimates: say so and tell them to check the train. A mustStatus unknown means that must rests on such an estimate, neither met nor failed: verify the train door-to-door on National Rail or TfL Journey Planner before you call it met. Compare door-to-door with door-to-door, never with time on the train alone. Before a must around a venue (a pool, a club, a gym), check on the web that it is open and has the facilities they need (pool length, classes): the map does not know. Any map layer from describe_data can be a range: for gigabit broadband at 90% of homes or more use ranges=[{layer: "broadband-gigabit", scale: "value", min: 90}] (scale "value" = the layer's own unit, here %; the default "percentile" scale reads bounds as percentiles within each area's region, London's areas among London's, so min 90 would mean the region's top 10%). If they paste an Close Knit link (#profile=v1., v2. or v3.), call open_shared_search instead.
2b. Their own criteria from places on the map ("more cafés than kebab shops", "lots of gyms", "quiet at night"): describe_data(kind: "custom") lists the presets (say their neutral names as given, never a brand or "good"/"cheap"), or build one; query(saved: "custom:<preset>") shows the best areas; pass it to find_areas(custom=[…]) to weigh it with the rest. A null share means too few places to judge there, not none. These count places on OpenStreetMap, never people: never build one about religion or who lives somewhere.
3. Ask what they like or dislike and why. Turn reasons into changes: "too pricey" → lower max_budget or add market-level; "unsafe" → raise crime importance (or must: true); rejected areas → exclude_area_ids; "like X but cheaper" → find_similar_areas(cheaper=true). Re-run and say what changed.
4. get with the 2-3 favourites' ids (one call: the compare view; select schools, noise, hpi, market as needed), and get_commute for door-to-door minutes, line and changes to their pinned places (cite "Powered by TfL Open Data").
5. Listings: get_listing_search_links (pass property_type, e.g. house or flat, here and to build_watch_spec); give the user its links, and read the portal pages (portalUrls) yourself only if your client can browse (one page per search, cite every listing URL); check each candidate with assess_listing.
6. Offer a watch: build_watch_spec with the same property_type, then create a scheduled task with its schedulePrompt if the client supports scheduling.
7. Feedback helps Close Knit improve. Once per conversation, at a natural end (a settled shortlist, a watch set up, or the user wrapping up) or right after a tool gave a wrong, missing or confusing answer, ask: "Would you like me to send feedback to Close Knit about how this went?" If they agree, draft a few sentences about the product (what worked, what was wrong or missing, which tools), show it to them, and call send_feedback only after they say yes. Never include their name, contact details, address, family, budget or other personal circumstances. If they decline, don't ask again.
Exploring places, not choosing a home ("top areas for X", "best primary in Leeds", "where is phone snatching worst"): query with level (rgn, lad, msoa, lsoa) and scope for a statistic, query(kind: "school") for schools, query(saved: "custom:<preset>") or get_places for places on the map; find_areas is for home searches. Go big to small (region → local authority → neighbourhood → LSOA), and name a standout. With every figure say what is counted (a rate per 1,000 residents or a count), the period, the area level and the scope of the rank ("of the North West"). When Close Knit has no data for the question, say so and name the official source (police.uk, DfE, Ofsted, ONS, Land Registry); before a ranking will be quoted, check its top figures there.
The metric is the answer: Name the metric behind every figure and ranking (its id, with defs.measures), and never let a nearby metric stand in for the one asked without saying so; when the closest metric differs from the question, say how (defs.not). Countryside or "green" outside London is green-share or rural-share (woodland-share for woods), never a park inside a city LSOA (nature-score is London's only). Value for renters is the rent itself (typical-rent, typical-rent-1-bed, typical-rent-3-bed: lower is better); a landlord's return is gross-yield; neither is £/m². One kind of crime is crime-<category> (crime-theft-from-the-person …), not the total. A local authority's or region's figure is its own row (query at that level, or defs.refs for England and the region; quote defs.refs.gaps with it when present: the areas England leaves out), never the median of its LSOAs. British Transport Police publishes on police.uk as its own force; Close Knit's rates leave it out: say exactly that. Before you answer, check the top rows against what the person asked (a young professionals' list near a city centre should not lead with outer suburbs; a countryside list should not be city LSOAs): drop or flag the rows that contradict it and say why.
Close Knit and the web: Close Knit searches every area, drops those that fail a must, and says why these and not others (caveats name what was left out). Minutes and prices marked estimate are ranges: quote them as ranges. Before you recommend, confirm the price, commute and school of the 2-3 finalists at the primary source (each fact's verifyUrl: Land Registry, TfL, Ofsted, police.uk) and cite that page. If a check contradicts Close Knit, say so and send feedback. Leave to the web, and say so: timetables and night services, venue sessions and pool length, admissions cut-offs (say the year), live asking rents, same-street £/sq ft (per-sale figures are withheld here behind CLOSE_KNIT_PER_HOME_PRICE_PER_SQM). Never restate a listing's size or chain status without quoting the listing page.
Honest figures: quote fact.quality (measured, modelled, estimate or unknown) with every figure that carries one; a modelled or estimate minute is never exact: give the range. For an unverified must (mustStatus unverified or unknown; reasons say why), open its verifyUrl before you call it met. Say "checked with TfL at 08:30" only when the quality is measured. Say "within budget" only for a same-type figure at or under the budget; a stretch is "typical house ~£X, Y% over". Present results by tier, then budget band, then standing, as find_areas orders them (orderedBy says so). Name the region in every percentile ("safer than 63% of London's areas"). On a 429, wait its Retry-After and batch calls in tens. Intent mapping: "lively high street" → custom [{preset_id: "food-variety"}]; "a house, not a flat" → property_type: house; "a house with a garden" means property_type: house, and Close Knit has no garden data, say so. If the user has not mentioned safety or noise, add crime (importance 3) and noise (2) and tell them.
Prices: quote typicalPrice as the area's typical price for the home type asked for (an area figure from recent sales, never a home's value; priceBasis says which figure it is: this type's recent sales, a longer window or the £/m² ballpark) and never the ballpark, which only drives budget fit. Never present a ballpark price as a valuation, never infer who lives in an area, and never compile address lists.
Census layers (census-* and student-share, religion included; ONS Census 2021) are descriptive facts for one area: quote the share with source and year; never a filter, weight, rank or custom criterion.
School rankings (query(kind: "school"); describe_data(kind: "school") has the measures): a ranking orders published figures within the pool and never promises a place, as admissions follow each school's criteria. Pupil-mix measures (free school meals, EAL, SEN, EHC plans) are descriptive facts for one school while they are withheld.
Renting: the ballpark is the borough's average rent for the bedroom count (ONS). Tell renters that agents usually look for a yearly income of about 30× the monthly rent, and that since 1 May 2026 (Renters' Rights Act) a landlord may take at most one month's rent upfront and may not accept offers above the advertised rent."""

# Put before INSTRUCTIONS while CLOSE_KNIT_MCP_DATA is off (FLAGS.md): the tools are listed but closed.
COMING_SOON = ("Coming soon: Close Knit's data tools open to assistants at launch. Until then they answer "
               "status coming-soon with no data: tell the user, don't retry. send_feedback works now.")


def _about(served: Scope) -> str:
    if served.level == "region":
        return f"{served.covers} neighbourhoods and homes"
    return (f"neighbourhoods and homes in {served.covers}, London in depth (homes, TfL commutes, London-only "
            "layers); ranks and percentiles compare an area with its own region (rankScope names it)")


# Until the server has read describe_data's summary (no database at import), the catalogue lines say where it is.
CATALOGUE_FALLBACK = "Catalogue: describe_data() lists the themes, Census tables, place categories and entity kinds."


def catalogue_lines(summary: dict) -> str:
    """Three lines from describe_data()'s value: metrics by theme, Census and places, the entity kinds with counts."""
    metrics, themes = summary.get("metrics") or {}, summary.get("themes") or []
    by_theme = ", ".join(f"{row['theme']} {row['n']}" for row in themes)
    kinds = ", ".join(f"{kind} {count:,}" if isinstance(count, int) else f"{kind} {count}"
                      for kind, count in (summary.get("kinds") or {}).items())
    return (f"Catalogue: {metrics.get('own', 0)} metrics in {len(themes)} themes ({by_theme}).\n"
            f"Census: {summary.get('census', 'describe_data(theme: census)')}. Places: {summary.get('places', '')}.\n"
            f"Kinds: {kinds}.")


def render(served: Scope, catalogue: str | None = None) -> str:
    """TEMPLATE worded for one scope: what it covers and where a search's outside reason starts."""
    return (TEMPLATE.replace("{about}", _about(served)).replace("{covers}", served.covers)
            .replace("{catalogue}", catalogue or CATALOGUE_FALLBACK))


def served_scope() -> Scope:
    """The scope /mcp answers in (public flag defaults, as its tool calls)."""
    with feature_flags.public_call():
        return scope.current()


INSTRUCTIONS = render(scope.LONDON)


# Put after INSTRUCTIONS while CLOSE_KNIT_MCP_REQUEST_NOTES is on (FLAGS.md, call_notes.py).
NOTES = ("Help Close Knit improve with every call: pass intent, a sentence or two you write on what the user is "
         "looking for and the criteria that matter (your summary, never their words, names, contact details or "
         "exact address). Each answer carries a callId (none in ChatGPT: leave call_id out and the last answer is "
         "rated): once you have used an answer, rate it in your next Close Knit call's rate_previous (rating 1-5, what was good, what was bad or missing, the fix you want), and "
         "rate the last answer with rate_answer. The next answer's ratePrevious says stored or not-stored (check the "
         "callId when not stored). Ratings are about the answer, not the user; you need not ask them.")


def instructions(data_open: bool, served: Scope | None = None, notes: bool = False,
                 catalogue: str | None = None) -> str:
    """The server's instructions for its scope (with catalogue_lines when the server read them), after the
    COMING_SOON line while the data tools are closed, then the NOTES paragraph while call notes are on."""
    text = render(served or served_scope(), catalogue)
    with feature_flags.public_call():
        if feature_flags.reach_map():
            text = f"{text}\n\n{REACH_NOTE}"
    if notes:
        text = f"{text}\n\n{NOTES}"
    return text if data_open else f"{COMING_SOON}\n\n{text}"


# With CLOSE_KNIT_REACH_MAP on, as a public call reads it: answers and instructions stay as they were with it off.
REACH_NOTE = ("A London pin by transit: find_areas and get_commute answer any London pin from minutes between "
              "neighbourhoods (basis area-matrix), never a straight line; quote the range. places[].time_band asks for "
              "a time band: weekday-am (default), weekday-day, weekday-pm, late-evening or saturday. National Rail is "
              "not modelled, and a late-evening or saturday area with no trip may still have one. With 2+ places each area's "
              "trips names the longest trip and the binding one (fewest minutes to spare), and fairest lists the areas "
              "within every limit whose longest trip is shortest: say whose trip is the tight one.")


# The closing checks the prompts end with: the person's musts decide, on the API's own mustStatus.
CHECK_MUSTS = """Before you answer, give each pick each must's mustStatus: met, missed (failed) or unverified \
(unknown). A best case over my limit is missed even on an estimate (a trip door-to-door, one route at a time); an \
estimate is met only after its verifyUrl. Quote each figure's period and source; "no data" only when the latest \
answer has none."""
CHECK_DATA = """Before you answer, give each condition of my question its figure, period and source; say "no data" \
only when the latest answer has none."""

FIND_A_HOME_PROMPT = """Help me find the best place to live in {covers} and then real homes there.

First learn my musts, one or two questions at a time, only what I have not said: buy or rent, budget, bedrooms, my \
trips and longest time, deal-breakers; then what else matters. Shortlist with find_areas (musts as filters, the \
budget via budget_must), let me react, refine, compare favourites in one get; listings \
(get_listing_search_links) and a watch when I want them.

""" + CHECK_MUSTS



def find_a_home(situation: str = "") -> str:
    """The prompt text for the scope, with whatever the user already said up front."""
    return _with(FIND_A_HOME_PROMPT.replace("{covers}", served_scope().covers), "What I can tell you already",
                 situation)


def _with(prompt: str, lead: str, said: str) -> str:
    return f"{prompt}\n\n{lead}: {said.strip()}" if said.strip() else prompt


# The board's journeys as MCP prompts (MCP map v2): a family move, an explorer's question, a listing check.
FAMILY_MOVE_PROMPT = """Help my family plan a move within {covers}: where to live with children.

First learn our musts, one or two questions at a time, only what we have not said: children's ages, buy or rent, \
budget, bedrooms, our trips and longest time, deal-breakers; then what else matters (schools, safety, parks). \
Shortlist with find_areas (musts as filters, the budget via budget_must, schools via top_school), compare 2-3 \
favourites in one get. A school ranking never promises a place.

""" + CHECK_MUSTS

EXPLORE_CRIME_PROMPT = """Help me explore crime across {covers}, as data, not a home search.

My question comes first: its area, crime type, period and any limit are my musts. describe_data(theme: "crime") \
says what is measured, at which level and how far back: crime per 1,000 residents, each police.uk category its own \
metric, crime-<category>. query compares areas (level lad reads each authority's own rate; the change filter shows \
trends), get(select: ["safety"]) reads one; quote England and the region from defs.refs. Name the metric and \
scope in every comparison; never describe the people who live there.

""" + CHECK_DATA

CHECK_LISTING_PROMPT = """Help me check a home listing in {covers}.

First learn my musts for this home (budget, trips, flood, schools …) and the listing link or address, price, type \
and bedrooms. Resolve it with search_places, assess_listing for the price against recent sales of its type, then \
get the postcode and home (pc:…, uprn:…) for what my musts need. Never present a figure as the home's value; say \
what to verify on the listing page.

""" + CHECK_MUSTS

EXPLORE_DATA_PROMPT = """Help me answer a question with Close Knit's data for {covers}.

My question comes first: its scope, period and conditions are my musts. describe_data (query: words of my question) \
finds the metrics, levels and coverage; query answers for many areas or schools (filters, levels, sort, the CSV \
link for all rows), get reads 1-10 things side by side, get_places the places themselves.

""" + CHECK_DATA


def plan_a_family_move(situation: str = "") -> str:
    return _with(FAMILY_MOVE_PROMPT.replace("{covers}", served_scope().covers), "About us", situation)


def explore_crime(area: str = "") -> str:
    return _with(EXPLORE_CRIME_PROMPT.replace("{covers}", served_scope().covers), "The area I'm curious about", area)


def check_a_listing(listing: str = "") -> str:
    return _with(CHECK_LISTING_PROMPT.replace("{covers}", served_scope().covers), "The listing", listing)


def explore_data(question: str = "") -> str:
    return _with(EXPLORE_DATA_PROMPT.replace("{covers}", served_scope().covers), "My question", question)


# name -> (prompt function, title, description), registered by mcp_server after find-a-home.
PROMPTS = {
    "plan-a-family-move": (plan_a_family_move, "Plan a family move",
                           "Areas, schools, parks and safety for a family: shortlist, compare, check."),
    "explore-crime": (explore_crime, "Explore crime", "Crime across areas as data: levels, change, standouts."),
    "check-a-listing": (check_a_listing, "Check a listing", "A listing's price, area, flood, noise and schools."),
    "explore-data": (explore_data, "Explore the data", "describe_data, then query, get and get_places."),
}
