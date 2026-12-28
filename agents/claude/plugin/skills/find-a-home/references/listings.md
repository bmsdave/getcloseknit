# Finding real listings

`get_listing_search_links` gives links to portal searches already filtered to the user's areas, price, bedrooms, home
type and amenities. It gives no listings itself: find them on the portal pages and use Close Knit to judge them. Its
description in your tool list says which inputs it takes and what it returns; if that differs from this page, follow
the description.

## Steps

1. `get_listing_search_links(area_ids=[favourites], market, max_price, min_bedrooms, property_type, must_have)`, in
   one call. For places the user named, pass `area_names` instead ("Walthamstow", "Chiswick", "E17", up to 8);
   `resolved` says what each became (a town, a borough, a neighbourhood or a postcode district) and the districts
   searched. A town (Ealing, Walthamstow) is its neighbourhoods; when a borough has the same name,
   `resolved[].alternatives` offers it: tell the user, and pass its `areaId` if they meant the borough.
   Pass `property_type` (house, flat, bungalow) whenever the user named one. Put the home's own deal-breakers in
   `must_have` (e.g. `washing_machine`, `outdoor_space`, `parking:off_street`, `lift`, `furnished:furnished`, `pets`,
   `tenure:freehold`). Shared ownership, retirement, auctions, student lets, short lets and house shares are left out
   where the portal can, unless the user wants them (`include`).
2. `amenityFilters` says what each portal does with each must. "filter": the portal filters on it. "keyword, sorts
   only": the portal's keyword box orders the results but removes none. "keyword, filters": only adverts that mention
   the words are kept, so a home that has it but does not say so is missed. "not available": the user checks it in
   each advert. Tell the user which of their musts are not filtered.
3. `searches` has one entry per postcode district: Rightmove, Zoopla, OnTheMarket (and OpenRent for rentals). If you
   can fetch public web pages, open each search page once (`portalUrls`) and read the listings on it. One page per
   search; no crawling through pagination unless the user asks; no logging in; respect a site that blocks you and
   tell the user. If you cannot browse, give the user the `links` as a short list and ask them to paste the listings
   they like. An advert that does not state a must is not a no: make it a question for the agent.
4. A postcode district (e.g. W13) is wider than the shortlisted neighbourhood. Keep listings whose
   postcode or map position is in or next to the favourite areas; note the others as "nearby".
5. For each promising listing with a full postcode: `assess_listing(postcode, asking_price,
   bedrooms, floor_area_sqm if stated, tenure, listing_url)`. Present a compact table: price,
   beds, postcode, verdict (below / in line / above local prices), one line of why, and the link.
6. Share the `questions` from `assess_listing` for the user's favourite — those are what to ask
   the estate agent (lease length, service charge, EWS1, EPC).

## Also check estate agents directly

Local agents often list homes before (or instead of) the portals. If the user wants more reach,
search the web for "estate agents <postcode district>" or "letting agents <neighbourhood>", and
look at the agents' own "for sale"/"to let" pages the same way: one page each, cite the URL.

## What to say about prices

- "Below local prices" can mean a bargain or a problem (short lease, ground floor on a main road,
  needs work). Say both.
- Asking prices are not achieved prices; the evidence is recorded sales.
- Quote `typicalPrice` as the area's typical price (same type, recent Land Registry sales, an area
  figure, never the home's value). Never quote the ballpark (`estimatedPrice`): it only drives
  budget fit.
- Rentals: the rent figure is the borough's average for the bedroom count (ONS), the same across
  the borough. Compare listings with it and with each other; never call it this home's rent.
