# Product analytics

How Close Knit is used, never who uses it. First-party only: events go to our own
API and live in our own Postgres (`product_event`, migration 049). No third-party
script, no advertising cookie, no IP address, user agent, address, budget or search
profile. While `CLOSE_KNIT_VISITOR_COUNTRY` is on (FLAGS.md) a page view keeps the country of
its IP address (`props.country`, DB-IP ranges in `ip_country`, migration 141) and, in the UK,
its region's name (`props.region`: the nine English regions, Scotland, Wales or Northern Ireland;
`ip_uk_region`, migration 142), both loaded monthly by `deploy/tools/ip-country.sh`; the address,
town and point are never stored. Code: `web/src/lib/usage.ts` (browser), `api/area_api/usage.py` (store, `/go`,
report). Read it on the server with `deploy/tools/usage.sh report`.

## What we want to know

Close Knit helps a household go from "where should we live?" to looking at real homes.
The **happy path** is: open the site → search → find an area that fits → open the
portals' listings for it.

**North star: people who acted, per week.** These are unique people (or MCP
conversations) who reached at least one of these actions in the week:
- they followed a portal link for an area or home (`portal_click`), or
- they opened the listing watch (`watch_open`), or
- they shared a brief (`brief_share`).

A person counts once, however many links they open. Clicks are not the
measure: a portal visit is not an enquiry to an agent, and the Rightmove sold-prices link
means research rather than intent (`kind=sold` keeps it separate).

## Metrics

The journeys these metrics serve, with their funnels, are in [critical-user-journeys.md](critical-user-journeys.md).

| Metric | Definition |
|---|---|
| DAU / WAU / MAU | distinct `visitor_id` with any web event in the last 1 / 7 / 30 days |
| Stickiness | DAU ÷ MAU |
| Sessions | distinct `session_id`; a new session starts after 30 idle minutes |
| Engaged time | sum of `engagement.seconds` per session. Time counts only while the tab is visible and the reader did something in the last 30 s. We report the median and p90, never the mean |
| Activation | share of new people who reached "found" (an area or home opened) in their first week |
| Funnel (weekly, people) | visited → searched (`search`, `match_run`) → found (`area_open`, or an area, property or postcode page) → clicked out (`portal_click`) / acted |
| Retention | weekly cohorts by first-seen week: the share back in weeks 1, 2 and 4. A home search lasts weeks to months, so a person who clicked out and left may be a success, not churn |
| Search quality | `search_empty` (searches that found nothing, masked) and `match_run` with 0 results |
| Sources | `page_view.source`: invite, a utm_source, or the referring site's name, one name per source (chatgpt.com and chat.openai.com are both `chatgpt`); `source_group` `ai` for AI assistants and our MCP's links, `search` for search engines; `medium` and `campaign` from utm_medium and utm_campaign. Never the full URL. |
| AI assistants (GEO) | visits from AI (`source_group = ai`), MCP connects (`mcp_connect`), connect → tool call → visit from an MCP link (`source = mcp`) → click-out, and crawler requests per day (`crawler_daily`); see "AI assistants and crawlers" |
| MCP | tool calls, sessions (one conversation), errors, empty answers (`confidence = none`), p95 latency, client names, and click-outs from chat through `/go` |
| Guardrails | `client_error` by page; API errors and rate limits stay in the access log |

These numbers are a baseline, not insight, while the preview has a handful of people.
Read them next to conversations with users.

## Events

| Event | Sent when | Props |
|---|---|---|
| `page_view` | each page (client-side navigation too) | `path` (a property or postcode becomes a template); on the landing page only, `landing`, `source` (with `source_group`, set by the API) and `shared` (search / shortlist / brief, when a shared link was opened from outside) |
| `engagement` | when leaving a page or hiding the tab | `path`, `seconds` |
| `search` | a search result is chosen | `kind` (home, area level, page), `results`, `position`, `query` (masked like `search_empty`), `area` and `label` for an area, `district` for a home, street or postcode (never the address) |
| `search_empty` | a search shows nothing for 1.5 s | `query`: words in lower case; a full postcode keeps its district; anything else with a digit becomes `[with digits]` |
| `match_open` | My match opens (once per opening, after the saved search is read) | `from` (button / example / like / schools / load / layers), `first` (nothing asked before) |
| `match_run` | My match returns a ranking | `results` (ranked areas) |
| `guided_open` | the guided search opens | `from` (hint / button) |
| `guided_close` | the guided search is closed before its end | `step` (the question's id), `answered` (how many) |
| `guided_done` | the guided search ends, and My match opens with `from` guided | `answered`, `budget` (given or not, never the amount) |
| `area_open` | the area view shows an area (once per area) | `from` (shortlist: from My match; map: anywhere else), `area` |
| `portal_click` | a portal link is followed | `portal`, `kind` (listings / sold), `from` (shortlist / area_page / home / mcp), `market`, `outcode`, `area` |
| `brief_share` | a share link is copied or shared | `audience` (the page shared, "search", or "property" for a home), `outcome` |
| `share_save` | Save image or Save story is used on an area, postcode or sector page | `format` (portrait / story), `page` (area / postcode / sector, never which one), `method` (download, sheet: the phone's share sheet took it, fallback: the picture opened to save by hand, cancelled: the sheet was closed) |
| `watch_open` | the listing watch dialog opens | `from` (page path) |
| `client_error` | a page fails to render | `path`, `digest` (never the message) |
| `layer_view` | the map's layer changes (and the one the page opens with) | `layer` (metric id, `personal-match` or `custom`), `custom` (preset / own), `preset` (slug), `label` (an own criterion's label, from neutral place types), `initial` |
| `layer_subview` | a view or scale inside a map topic | `layer` (topic), `view` |
| `layer_time` | leaving or hiding the map | `layer` (as `layer_view`'s key: metric id, `custom:<slug>`, `custom:own`), `seconds` engaged on it |
| `area_select` | an area is chosen on the map, the ranking, search, the shortlist pins or a panel | `area`, `from` (map / ranking / search / match_map / panel) |
| `map_view` | the reader pans or zooms (not programmatic moves), at most every 2 s | `zoom` (to 0.5), `lat`, `lng` (to 2 decimals, about 1 km, Great Britain only), `layer` |
| `zone_change` | a zone is added to or removed from Find my area | `action`, `kind`, `zones` (count after), `place` (station, borough or neighbourhood name), `walk`, `areas`; a drawn shape only as `corners` and a coarse `lat`/`lng` |
| `section_open` | a card on the full area page opens | `section`, `from` (card / tile / link / open_all), `area` |
| `tailor_saved` | the Tailor card's answers are saved | `steps` (how many of the 4 steps were answered; never the answers) |
| `match_edit` | My match's list changes (v4 Tasks 21c/21d) | `action` (add / remove / must / soften / reorder / budget), `criterion` (a chip id such as `safer-streets`, or the kind: budget, place, range, where, custom), `criteria` (how many after), `rank` (a reorder's new place); never a value, a budget or a place |
| `ui_click` | a control is pressed, by mouse, finger or keyboard (see "Controls and panels") | `control` (an id from `api/area_api/ui_controls.json`), `value` (a code's slug: a layer's id, a tab's id, a chip's id); never its words, never what was typed |
| `panel_open` | Layers, Show or My match opens | `panel` (layers, show, match), `from` (the control that opened it, `auto` when the page did, `return` when the tab came back with it still up) |
| `panel_close` | that panel closes, or the tab goes away with it up | `panel`, `from`, `used` (anything chosen inside), `choices` (how many; never what), `seconds` (wall clock), `end` (closed, hidden) |
| `profile_link` | a shared `#profile=` link did not open in full (v4 Task 22) | `result` (not-base64, not-json, no-budget, parts-skipped), `version` (v1, v2, v3), `skipped` (a count); never the link or anything in it |
| `tool_call` (MCP, API) | every agent tool call | `tool`, `ok`, `code`, `ms`, `confidence`, `client`, `repeat` (a short salted tag of tool, arguments and release, never the arguments; not on `send_feedback`), `hit` (answered from the answer cache; only on the tools it keeps, while it is on), `guided` (`questions` when an agent read the guided questions, `answers` when `find_areas` ran them; never what was answered) |
| `mcp_connect` (MCP) | the server accepts an MCP `initialize` (an assistant adds or reopens Close Knit) | `client` (the initialize name), `family` (claude, chatgpt, gemini, copilot, cursor, perplexity, mistral, windsurf, other), `protocol`; `session_id` as for tool calls |
| `extension_card` (API) | the browser extension shows a card beside a portal listing (no id: cards, not people) | `portal`, `market`, `status`, `personalised` |
| `extension_badges` (API) | the browser extension asks for the lines under a page of search results (no ids) | `portal`, `items`, `scored`, `personalised` |

Visits from the extension's links arrive as `page_view` with `source` = `extension` (`utm_source`).

Unknown events and props are dropped by the API (`WEB_EVENTS` in `usage.py`), so the
browser and the server can change at different times.

## What people look at

The Grafana dashboard **Close Knit · What people look at** shows:
- **time spent:** engaged hours, minutes per person per day, visit length, and time by page and by map layer;
- **top analytics:** built-in layers, My match, ready-made and people's own custom criteria, sub-views and area page cards;
- **places:** a heat map of where people look on the map, top areas by name (from `area_label`, migration 052), zoom levels, how areas get selected, and the zones people set;
- **searches:** what people type, what they choose, and what found nothing;
- **controls and panels:** panels opened vs used, clicks per control, choices inside a control, and controls with no clicks.

## Controls and panels

Three different things look the same in raw feature counts: a button nobody finds, a panel people open and use nothing
in, and a panel people open and use. The Grafana row **Controls and panels** tells them apart. Read it on organic
traffic: on 5 November 2026 most visitors came from the owner's own post, which says little about what strangers notice.

- **`ui_click`.** One capture-phase listener in `usage-tracker.tsx` (`web/src/lib/usage-controls.ts`) reads
  `data-control` from the pressed control, so a page needs no handler and server-drawn pages count too. On a group
  it covers every option inside unless an option has an id of its own; `data-control-value` adds a slug. A disabled
  control sends nothing, nor does a click that lands beside a control.
- **Adding a control.** Put `data-control="<surface>.<name>"` on it as a plain string and add the id, with what it is, to
  `api/area_api/ui_controls.json`, then rerun `deploy/tools/grafana_dashboards.py`. The surface is `site`, `map`, `layers`,
  `show`, `match`, `area`, `school`, `rankings`, `agents` or `guide`. `web/tests/usage-controls.test.ts` fails on an id in
  one place and not the other. The API drops a click whose id is not in the catalogue and a value that is not a lower-case
  slug, so words cannot get in even if a page sends them. A value is always a code's id, never a label or an input's value.
- **Used.** A click on a panel's own control (`layers.*`, `show.*`, `match.*`) is a choice, unless it only moves around
  the panel (`NOT_A_CHOICE` in `web/src/lib/usage-panels.ts`: search box, folding a group, Top 10 or Bottom 10). In My match any
  `match_edit` is a choice too, so a typed budget counts. Searching in Layers and choosing nothing is not use.
- **Tab going away.** `panel_close` is sent with `end=hidden` when the tab is hidden, because a phone or an in-app browser
  that never returns sends nothing later, and those are most of the "chose nothing" case. Coming back with the panel up
  starts a new stretch (`from=return`), so a visit can have two rows: the Grafana panel counts per visit, and an opening with
  no `panel_close` can only be a page that died.
- **Opened by the page.** `from=auto` is a panel opened by an address or a saved setup, not by anyone pressing a button. Leave
  these out when asking whether a button is found.
- **Opened but chose nothing, one query** (live traffic, last 30 days):

  ```sql
  SELECT panel, count(*) AS opened, count(*) FILTER (WHERE NOT used) AS chose_nothing FROM (
    SELECT props->>'panel' AS panel, session_id, bool_or((props->>'used')::boolean) AS used
    FROM product_event
    WHERE name = 'panel_close' AND props->>'from' <> 'auto' AND coalesce(props->>'traffic', 'live') = 'live'
      AND occurred_at >= now() - interval '30 days'
    GROUP BY 1, 2) visits
  GROUP BY 1;
  ```

- **Controls with no clicks** lists the catalogue less what was pressed, beside how many people could have pressed each:
  on that kind of page, or with that panel open. A zero with 0 people says nothing about the control.
- **Kept.** Like every raw event, 180 days. `usage_daily` keeps the three events' daily totals only, not per control.

## Identity and the law

- **Web.** One random UUID in localStorage (`close-knit.visitor.v1`) and a tab
  session in sessionStorage. Neither is linked to an invite, a search, an IP address or
  a home. This is storage for statistical purposes only, which PECR (as amended by the
  Data (Use and Access) Act 2025, in force 5 February 2026) allows without consent
  under two conditions: it is explained on /privacy, and objecting is simple
  ("Analytics on/off" there). The ICO's April 2026 guidance frames it as "how,
  not who". Never join this id to anything that names a person.
- **EU and EEA time zones** get no id. The visit is still counted, but never as a returning
  person, so no consent banner is needed anywhere.
- **Global Privacy Control or Do Not Track**, or "Analytics off": nothing is sent.
- **MCP.** The session header is stored only as a one-way 16-hex tag. `/go` links carry
  that tag so a click-out counts against its conversation. A client that sends no
  `Mcp-Session-Id` gets a `d-` tag instead: a salted one-way hash of address, user agent
  and UTC day (#274), so `session_id LIKE 'd-%'` is a conversation inferred, not reported.
- **Retention.** 180 days for raw events, purged hourly by the API. Each day is first counted into
  `usage_daily`, which is kept for good (see "Daily counts kept for good"). Backups dump both tables;
  snapshots leave their rows out; db-restore keeps them.

## /go

`/go/<portal>?kind=listings&outcode=E8&market=buy&max_price=650000&beds=2&from=mcp&s=<tag>`
counts the click and then redirects (302) to the portal search, which it rebuilds from the
parameters, so it can only ever open Rightmove, Zoopla, OnTheMarket or OpenRent. Link
previews, crawlers and agents fetching the page (Claude-User, ChatGPT-User) are not
counted. `get_listing_search_links` returns these links as `links` and the direct ones as
`portalUrls` (for agents that read the pages). The website's portal links go through `/go` too,
with `from=web` (area and drawn searches) or `from=home` (one home's postcode:
`/go/<portal>?kind=home&postcode=W5+1QT&from=home`, Rightmove, Zoopla or OnTheMarket). The page
sends `portal_click` itself (so Analytics off holds and the click joins the visitor's funnel), and
`/go` only redirects those. `/go` answers HEAD with the same redirect and never counts it.

## AI assistants and crawlers

How assistants find Close Knit and send people to it (generative engine optimisation, GEO).

- **Visits from AI.** The page sends the referring host or `utm_source` as one name per engine
  (`web/src/lib/usage.ts` `sourceName`); the API maps it again (`usage.SOURCE_ALIASES`, so old pages and
  links agree) and adds `source_group`: `ai` for chatgpt, claude, perplexity, gemini, copilot, deepseek, grok,
  mistral, meta-ai, phind and `mcp` (links our MCP tools give, `utm_source=mcp&utm_medium=<client family>`),
  `search` for google, bing, duckduckgo, ecosia, yahoo, yandex, brave. Gemini visits before migration 145 were
  stored as google and stay google.
- **MCP connects.** `usage.McpConnects` wraps `/mcp`: an `initialize` the server answers 200 is stored as
  `mcp_connect`, with the session tag of the `Mcp-Session-Id` it opened (else the derived tag tool calls get),
  and the same traffic rules as tool calls (live only by default). The funnel connect → tool call → visit →
  click-out is not strict: a visit from an MCP link is a person on the web, not the conversation, and a client
  that never echoes its session header gets a derived tag for its tool calls.
- **Crawlers.** `deploy/tools/crawler-daily.sh` counts the Caddy access log into `crawler_daily` (migrations 145
  and 149) once a day: date, bot, kind, target (the kind of page: area, postcode, agents, llms-txt, api, mcp, trap…),
  status class, then requests, bytes served, refusals (`forbidden`: the web's 403 or the edge's 429), 503s (`unavailable`) and shells. Every bot has its
  own name (googlebot, oai-searchbot, claude-user, gptbot, qlyzebot, mcpbeat…; an unknown bot under the product
  token its user agent gives). Kinds: `training` and `seo` (the lists in `web/src/lib/ai-crawlers.ts`), `search` (a
  search engine), `ai-search` (Claude-SearchBot, OAI-SearchBot, PerplexityBot, meta-webindexer), `assistant` (a fetch for one
  person's question: Claude-User, ChatGPT-User, Perplexity-User), `preview` (link previews), `mcp-registry` (Smithery,
  Glama, PulseMCP, mcpbeat…), `other` (any other bot), `unnamed` (a user agent that names no bot: bot is `browser`
  or `script`), counted only at the crawler trap and for 403s, never their other pages, and `spoofed-bots` (migration 159).
  A name is trusted only as far as the address backs it: a bot whose operator publishes its addresses
  (`api/area_api/crawler_ranges.py` `BOT_RANGES`: Google, Bing, OpenAI, Perplexity, Apple, Anthropic) that names itself
  from outside them keeps the name it claims under kind `spoofed-bots`. The rest (Meta publishes no list; meta-webindexer stays
  allowed) stay as named, and an address behind Docker's bridge proves nothing. A shell is a data page (area,
  property, postcode, sector, school) answered 2xx that is the "didn't load" page, not the page: the web sends every
  HTML page with `X-Close-Knit-Unavailable` (1 when its evidence did not load, else 0; `web/scripts/warm-start.mjs`)
  and Caddy's log keeps response headers. A log line from before the mark is a shell when it is HTML under 45 KB raw
  or 9 KB compressed (`crawler_daily.py` `SHELL_BYTES`): shells measured 26-31 KB raw and about 6 KB gzipped, the
  smallest real pages 65 KB and 11.4 KB. Caddy's JSON log keeps request headers, so our own
  requests (`X-Close-Knit-Team: 1`, or a user agent starting `ck-`) are left out. No address, user agent or URL is
  stored, only names and counts, and the counts outlive the log's 30 days. Assistant fetches are still dropped from
  `product_event` at ingest: they are counted here.
- **Crawler trap.** A client that follows the hidden link robots.txt disallows (FLAGS.md
  `CLOSE_KNIT_TRAP_FREE_CRAWL`) is banned for 24 hours. The ban list holds the IPv6 /64, or the IPv4 address with
  a digest of its user agent, and the expiry, in tmpfs only, deleted within a minute of the ban's end; the web server
  keeps each answer for 30 s. The API log line of every visit says whether it was banned and why not, its user
  agent and its network (an IPv4 /24 or IPv6 /48), never the address: `docker compose logs api | grep 'crawler trap'`.
  `crawler_daily` counts the visits from the access log (target `trap`; answered 403 = banned) and every 403: on a
  training, refused search or SEO bot it is a refusal (flags `CLOSE_KNIT_AI_TRAINING_CRAWL`,
  `CLOSE_KNIT_REFUSED_SEARCH_CRAWL`, `CLOSE_KNIT_SEO_CRAWL`), on anyone else
  mostly a trap ban. The API also counts every visit in its ban store by UTC day, outcome (`banned`, `banned-again`,
  `trap-off`, or the reason it never bans: `team`, `verified-crawler`, `assistant-range`, `own-network`, `browser`,
  `named-bot`) and network kind (`ipv4`, `ipv6`, `none`), for 35 days; `crawler-daily.sh` copies them into
  `crawler_trap_daily` (migration 152) with the same rule as `crawler_daily`: a day is never replaced by fewer rows
  or visits (a reboot empties the tmpfs store) unless `--force`. Counts only: there is no table of bans.
- **Health by group.** `crawler_daily.py --traffic` counts every visitor from the same log into `traffic_hourly`
  (migrations 154 and 155), each hour with `crawler-daily.sh`: requests, outcomes and response-time buckets per hour, group and
  kind of page. Groups: `people` (a browser address that on that UTC day sent a usage batch, with at most 20% 404s; a
  returning visitor has the assets cached), `mcp-clients` (scripts that name no bot, on `/mcp` and its discovery files),
  `good-bots` (search, ai-search, assistant, preview, mcp-registry, and scripts naming a probe, monitor or health check),
  `bad-bots` (training, seo, refused search, spoofers, other named bots, scanners over 20% 404s, browsers that loaded nothing and
  sent no batch, scripts anywhere else) and `unknown` (browsers that loaded the assets and sent no batch, perhaps a person
  with analytics off). Each row also has a section: bad bots are `training`, `seo`, `refused-search`, `spoofed-bots`, `other-bots`,
  `scanners`, `disguised-browsers` and `scripts`; good bots `search`, `ai-search`, `assistant`, `preview`, `mcp-registry` and
  `monitors`. For bad bots a low success rate is good: the block is working. Success rate =
  ok / (ok + failed + refused): failed is 5xx, a shell or a client that gave up after 10 s, refused is 403 or 429; 404s,
  other 4xx and quick cancels (the map dropping tiles it panned past) are left out. An address is held in memory for the run only. A browser's page requests carry no team mark, so the team's own
  browsing counts as people unless it sends `X-Close-Knit-Team: 1`. p95 is the upper limit of a time bucket, an estimate. `cache_hits` (migration 156) counts the requests nginx answered from the page cache (`X-Cache` HIT, STALE or UPDATING): the **Page cache hit rate** panel, [docs/edge-cache.md](edge-cache.md).
- **Where:** **Close Knit · Traffic and bots**, a row per category: health by group; all traffic by kind; bans (trap visits, bans,
  403s to refused bots and to banned clients, and the API's trap visits by outcome and network); AI training bots; SEO bots; search bots (2xx, 5xx and 503 shares per
  day: a good bot getting 503s means the limiter is hurting indexing); useful traffic (assistants, MCP connects and
  tool calls, AI-referred visits); live users (people on the web); other bots. Each bot row has totals, requests per
  day by bot and by status, the top bots (status classes, MB downloaded, shell share) and the kinds of page they
  read. Also the GEO row of **Close Knit · Claude and agents** (six panels), and two tables in
  `deploy/tools/usage.sh report`. The Traffic box applies to every `product_event` panel (live by default);
  `crawler_daily` has our own requests left out already.

## Daily counts kept for good

Raw rows keep their retention; before any of them is purged, its UTC day is counted into anonymous daily tables
that are never purged (migration 150, `api/area_api/rollups.py`), so every Grafana number survives the purge.

| Raw table | Kept | Daily table, kept for good |
| --- | --- | --- |
| `product_event` | 180 days (`usage.RETENTION_DAYS`) | `usage_daily` |
| `mcp_call_note` | 90 days (`call_notes.RETENTION_DAYS`) | `mcp_call_daily` |
| `mcp_feedback` | 365 days (`feedback.RETENTION_DAYS`) | `feedback_daily` (channel `mcp`) |
| `site_feedback` | 365 days (`site_feedback.RETENTION_DAYS`) | `feedback_daily` (channel `web`) |
| `crawler_daily` | for good (counts only, from the 30-day access log) | itself |
| `crawler_trap_daily` | for good (counts only, from the API's 35-day ban store counts) | itself |

- **What they hold.** Only dimensions and counts. `usage_daily` has one slice per row: `all` (channel and
  traffic), `event` (name), `device`, `source` (source, source_group), `country`, `region`, `page` (the first
  part of the path: area, postcode, home…), `tool`, `tool_code` (tool, ok, error code) and `client` (event,
  client family); then events, visitors (distinct visitor ids), sessions (distinct session tags), people (visitor
  id, else session) and, for tool calls, the day's p50 and p95 milliseconds. `mcp_call_daily`: traffic, tool,
  client family, ok, code, rating; calls, conversations and how many carried an intent. `feedback_daily`:
  channel, traffic, kind, surface, target, rating, vote; items. Distinct counts are per day: summed over days,
  someone back on three days counts three times.
- **Never kept.** Visitor, session, call or client ids, client names, addresses, user agents, paths beyond the
  page kind, searches, intents, messages, reasons, areas.
- **Rare values fold.** A country, UK region, page kind or unknown referring site fewer than 3 people used on a day
  is counted as `other` (`rollups.FEWEST_PEOPLE`). Assistants and search engines (`usage.AI_SOURCES`,
  `SEARCH_SOURCES`) keep their names: they never single anyone out.
- **When.** Every purge path (the API's hourly `product_event` and `mcp_call_note` purges, each feedback insert,
  and `python -m area_api.<module> purge`) first calls `rollups.before_purge` in the purge's own transaction: it
  counts every day the purge touches, and yesterday and today so the dashboards stay fresh. If counting fails,
  nothing is purged and the API logs `purge skipped`. No cron is needed.
- **A day is never shrunk.** A day is replaced as a whole (a second run changes nothing), but never by fewer rows
  or events than are stored for it (a day already partly purged, or a log that covers it only in part), unless
  forced, and never by an empty day. `crawler-daily.sh` has the same guard and `--force`.
- **Commands** (in the api container):
  `python -m area_api.rollups backfill` counts every day the raw tables still hold (once, after migration 150);
  `python -m area_api.rollups run [DAY ...]` counts yesterday and today or the days given; `--force` replaces a
  day even with fewer rows or events. A raw row changed later (a re-marked traffic kind) reaches the counts on the
  next run of its day; a change that removes rows needs `--force`.
- **Grafana.** Long-range panels read the daily tables, so any range works past the raw retention: the "Since
  launch" rows on Product and Claude and agents, Active people and sessions per day, Tool calls per day, Ratings
  by tool and Visits from AI per day. Recent detail (funnels, retention, searches, comments) stays on the raw rows.
  The Traffic box applies to the daily tables too.

## Where to read it

Only from the server. No public HTTP route reads `product_event`, and the database is not published.

- **Grafana** (the "Close Knit · Product", "Close Knit · Journeys", "Close Knit · Feedback", "Close Knit · Claude and agents" and "Close Knit · Traffic and bots" dashboards) runs
  with `COMPOSE_PROFILES=analytics` in `deploy/.env`. It listens only on the host's
  `127.0.0.1:3300`. Open a tunnel with
  `ssh -N -L 3300:127.0.0.1:3300 ubuntu@<host>`, then go to http://localhost:3300 and log in
  as `admin` with `CLOSE_KNIT_GRAFANA_ADMIN_PASSWORD` from the server's `deploy/.env`.
  A private site on the host can also proxy it under its own path and login: set
  `CLOSE_KNIT_GRAFANA_ROOT_URL`, `_SUB_PATH`, `_PROXY_AUTH` and a random `_PROXY_HEADER` in `deploy/.env`.
  Grafana then signs the proxy's user in as a Viewer, and the tunnel URL gains that same path.
- Grafana reads the database as `close_knit_analytics` (migration 050). That role can only
  `SELECT` from `product_event`, `profile_analytics_event`, `mcp_feedback`, `site_feedback` (053), `mcp_call_note` (130), `crawler_daily` (145, widened by 149), `crawler_trap_daily` (152), `traffic_hourly` (154) and the daily counts `usage_daily`, `mcp_call_daily` and `feedback_daily` (150), its transactions
  are read-only, and its statements stop after 30 s. Sign-up, anonymous access, snapshots,
  public dashboards, plugin installs and phoning home are all off.
- Dashboards are generated by `deploy/tools/grafana_dashboards.py` into
  `deploy/grafana/dashboards`. A test checks that the files are up to date, and edits made in
  the UI are not kept.
- `deploy/tools/usage.sh report` prints the same numbers as text.
- Whether errors teach: "Errors followed by a success" on **Close Knit · Claude and agents**, and the same table in the
  report, per tool: errors, those followed later by a successful call of the same tool in the same session, the share.
  From `tool_call` events, no arguments stored. Calls the MCP SDK used to refuse before any of our code ran are counted
  from this table's first day: older error rates are too low.

Setting it up on a server: add `COMPOSE_PROFILES=analytics` and two random passwords
(`CLOSE_KNIT_GRAFANA_ADMIN_PASSWORD` and `CLOSE_KNIT_GRAFANA_DB_PASSWORD`, `openssl rand -hex 32`)
to `deploy/.env`. Apply migration 050, run `tools/grafana-role.sh`, then run `ship.sh`. The admin
password only takes effect when Grafana starts for the first time. To change it later, run
`grafana cli admin reset-admin-password` in the container.

## Feedback

Votes (thumbs up or down on each area-page card and under a Find my area shortlist) and reviews
(1-5 stars, reasons that follow the rating, free text) from `/feedback` and the prompt after a
first action. They are not analytics: people choose to send them, so they are stored with
"Analytics off" too, and they carry no visitor or session id. Table `site_feedback` (migration 053),
kept 12 months. Read it on the **Close Knit · Feedback** dashboard or with
`deploy/tools/feedback.sh web list`. Design: [the spec](superpowers/specs/2026-10-14-user-feedback-design.md).

## Traffic: live, team, tech

Every usage row is one of three kinds (`area_api.usage.traffic`), kept as `props.traffic` on
`product_event` (missing = live) and as a `traffic` column on `mcp_call_note` (migration 131),
`mcp_feedback`, `profile_analytics_event` and `site_feedback` (migration 136). Rows are marked, never
deleted.

- **team**: Close Knit's own checks and visits.
  - Any request with the header `X-Close-Knit-Team: 1`: MCP, `/api/v2/tools`, the extension routes,
    `/go`, and a browser's usage batches and feedback (the web BFF passes the header on).
    `deploy/preflight.sh` and the `ship.sh` warm-ups send it.
  - An MCP client named `ck-<what>` (use this prefix in every script), or one of the names our
    check scripts sent: `board-shots`, `release-check`, `doc-check`, `recheck`, `check`
    (`usage.TEAM_CLIENT`).
  - `claude-code` is people using the plugin, so it is **live** unless the call carries the header.
    Your own Claude Code: add the server yourself with
    `claude mcp add --transport http --scope user close-knit-team https://getcloseknit.com/mcp --header "X-Close-Knit-Team: 1"`
    and use that one. The plugin's `.mcp.json` reads no environment variable: the Claude directory puts a
    plugin that does on policy hold.
    Before the launch claude-code was the preview's own sessions and stays team (migration 137
    restored the later ones to live).
  - **Your own browser:** open any page once with `?team=1`, e.g. `https://getcloseknit.com/?team=1`.
    It is remembered in localStorage until `?team=0`, every batch then says `team: true`, and that
    browser's earlier events are re-marked team. Do it once per browser and profile, including the
    Chrome profile Claude in Chrome drives.
- **tech**: scanners, directory reviewers, probes and scripts. An MCP client name matching
  `usage.TECH_CLIENT` (probe, bot, scan, collector, sentinel, check, test, verif, `^qa`, httpx, glama, smithery,
  lobehub, directory, registry, audit, uptime…); a request naming no MCP client whose user agent is a
  script or uptime checker (curl, wget, Python-urllib, python-requests, Go-http-client, UptimeRobot…,
  `usage.TECH_AGENT`; the agent is read, never stored); and a browser driven by automation
  (`navigator.webdriver`: Playwright, Puppeteer, Selenium). Web crawlers and headless browsers are
  still dropped at ingest.
- **live**: everyone else.

**Default view is live only; team and tech take an explicit filter.**

- Grafana: every dashboard has a **Traffic** box (Live / Team / Tech), Live only by default; every
  query on a usage table goes through it (`deploy/tools/grafana_dashboards.py` fails on one that does
  not).
- Reports and lists: `deploy/tools/usage.sh report`, `feedback.sh list`, `feedback.sh web list` and
  `python -m area_api.call_notes list` count live only; add `--traffic team`, `--traffic team,tech`
  or `--traffic all`.
- Ad-hoc SQL as `close_knit_analytics`: filter yourself with
  `coalesce(props->>'traffic', 'live') = 'live'` on `product_event`, `traffic = 'live'` elsewhere.

Older rows: migration 131 classified MCP and agent API rows by client name. Migration 136 marks every
row from before the public launch (the moment Caddy ran with `CLOSE_KNIT_ACCESS=public`) as non-live:
web rows were behind the preview login, so team; MCP and API rows team for our client names and tech
otherwise. After the launch rows kept their kind, re-checked with the patterns above, and a browser
id already seen in the preview counts as team.

## Agent call notes

Behind `CLOSE_KNIT_MCP_REQUEST_NOTES` (FLAGS.md). Every `/mcp` tool except `send_feedback` takes two
optional parameters: `intent`, the agent's own one-to-three-sentence summary of what the user wants
from the call, and `rate_previous`, its 1-5 rating of an earlier answer by that answer's `callId`
(with what was good, what was bad or missing and the fix it wants). `rate_answer` rates the last
answer of a conversation; the server instructions ask agents to do both on every call, without
asking the user, since a rating describes the answer. A bad rating never fails the call it rides on.
ChatGPT (`openai-mcp`) gets no `callId` (OpenAI's "Response minimization" rule): a rating without one
lands on the session's last call. ChatGPT sends no `Mcp-Session-Id`; its session is its conversation id
(`_meta["openai/session"]`, hashed), not the address-based tag shared by everyone behind its egress IPs.
Table `mcp_call_note` (migration 130), one row per call, kept 90 days; contact details and full
postcodes are removed before storing. It has no IP or user agent, only the conversation's one-way
`session_id`. There is no cross-conversation id: hosted clients (claude.ai, ChatGPT) call from their
own servers, so an address or agent hash would merge their users into one. Read it on the
**Close Knit · Claude and agents** dashboard (Requests and ratings, Ratings by tool) or with
`python -m area_api.call_notes list --days 7`.

## Deploy

Migrations 049 and 050 are schema only. On a database that already exists, back it up with
`pg_dump -Fc`, apply `deploy/migrations/049-product-event.sql` through
`psql -v ON_ERROR_STOP=1 --single-transaction` (then 050 the same way), then run `ship.sh`. Until the table
exists the API logs a warning per event and carries on; nothing fails for people.
Check the result with `deploy/tools/usage.sh report`.

Migration 053 (`site_feedback`) is schema only too, and grants the Grafana role: apply it the same
way, after 052. Until it exists, votes are lost quietly and the form says it couldn't send.

Migration 145 creates `crawler_daily` (granted to the Grafana role) and renames older AI sources to one
name per engine; apply it the same way. `usage.McpConnects` must wrap the `/mcp` route in `app.py`
(`app.add_route("/mcp", usage.McpConnects(mcp_mount, lambda: _connect), ...)`) for `mcp_connect` to be stored.
Then fill the last 30 days once and add the daily count to root's crontab on the host (ship.sh does not):

    sudo tools/crawler-daily.sh --days 30
    25 0 * * * cd /srv/close-knit/deploy && tools/crawler-daily.sh >> /srv/backups/crawler-daily.out 2>&1

Migration 150 creates `usage_daily`, `mcp_call_daily` and `feedback_daily` (granted to the Grafana role); `ship.sh`
applies it before the new API starts. Then count every day the raw tables still hold, once:

    docker compose -f docker-compose.yml -f docker-compose.prod.yml exec -T api python -m area_api.rollups backfill

After that the API's purges keep the counts current; no cron. Until 150 exists, each purge logs `purge skipped`
and deletes nothing.
