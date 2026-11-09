# Page cache

Rendering a page reads the database about 25 times, and nearly every page is the same for everyone. So nginx sits
between Caddy and the web app and keeps what it rendered: `deploy/edge-cache/nginx.conf`. Caddy still does TLS, access,
crawler refusals, logging and compression. `/mcp`, `/api/v2` and the map's PMTiles do not pass through it.

| Zone | Limit | What | Kept |
|---|---|---|---|
| `pages` | 7 GB | HTML and in-app navigation data | a 200, 30 days, whatever the app's `Cache-Control` says |
| `data` | 3 GB | `/_next/static`, public files, sitemaps | a 200, 30 days |
| `data` | | `/api/v1/areas/*`, `/api/v1/value-packs/*`, `/api/v1/tiles/*` | a 200, 30 days |
| `data` | | the rest of `/api` | only what the API marks public, for as long as it says; unmarked answers never |
| | | not kept | anything but a 200, any `no-store` or `private` API answer, a POST (Caddy sends those straight to the web), pages marked "didn't load" (`X-Close-Knit-Unavailable: 1`), our own requests (`X-Close-Knit-Team: 1`) |

Two zones, so a deploy that re-renders pages can never push the map's data out. Entries are stored gzipped (72 KB against
320 KB for a page): Next gzips pages, and API answers, which it does not, pass a second nginx server on the way in. Caddy
passes them through untouched, and a client that cannot take gzip gets them unpacked by nginx. A burst for one page renders it once.

**Never an error.** If the web is down or answers 5xx, the last good copy is served. If the web is being replaced and
nginx holds no copy, nginx answers 502 or 504 and Caddy sends the read to the web itself, which waits up to 30 s as any
upstream does. If nginx is down, Caddy goes straight to the web app. Each costs speed and never a 502.

**The disk.** 10 GB in all, on a disk with 29 GB free. If the disk runs short, this is the first thing to cut: lower
`max_size` in `nginx.conf`, ship, and nginx trims the zones itself. Nothing else depends on what is in it.

**The rule that keeps this safe:** a page's HTML never depends on who is looking. Anything personal (My match, a badge
on an area) is an API call marked `no-store`, made by the browser after the page loads, and nginx never keeps such an
answer, wherever it lives. A new personal feature follows the same rule.

## Versions, not deletes

Nothing is deleted on a deploy or a release. A key carries a version, a change moves the version, and an entry nothing
asks for any more ages out. `tools/edge_versions.py` writes both as nginx maps beside `nginx.conf` (not in git):

- **A route version** (`route-versions.conf`) is a hash of the code that renders the route: its `page.js` or `route.js`,
  its client manifest and each server file its trace names, with the build id taken out. `ship.sh` computes them from the
  running web container once the new web answers, and reloads nginx. A deploy misses only the routes it changed: two builds of
  the same code differ in 0 of 66 routes, an edit to one page in exactly 1. Anything without a route takes the default,
  a hash of all routes. A public file has a hash of its bytes; `/_next/static` needs none, as its names are their bytes.
- **A data version** (`data-versions.conf`, from `data-versions.json`) is a counter per group of URLs: `area`, `school`,
  `postcode`, `property`, `value-packs`, one per tile layer (`tile-canopy`, ...) and `other` for the rest. The groups are
  `GROUPS` in `edge_versions.py`.

The map adds `?release=` to its URLs for the browser's cache alone, so nginx leaves it out of the key, or each release
would throw away every tile whatever it changed. `?v=` stays in: with it the API answers `immutable`, so a URL naming a
new release must never get the old one's answer. A file's query is not in its key either: its bytes do not depend on one,
and these paths skip the limiter.

**A kept page of an older build.** Its files exist in the new build by construction, since a route whose hash did not
change has the same chunks, and a kept copy of them stays in `data`. Next's build id is a hash of `web/src`, so a deploy
that changed no web code keeps in-app navigation. After one that did, an old page's next in-app click finds another build
id in the answer and does a full page load, which Next does by itself. Seen in a real browser, with no error.

**If a file is gone anyway**, the page recovers by itself (`web/src/lib/chunk-recovery-boot.ts`): it reloads once with
`?ck_fresh=1`, which makes nginx replace the kept copy (`proxy_cache_bypass`). The parameter is taken out of the key,
out of what the app sees and out of the address bar; `sessionStorage` allows one such reload per URL in 5 minutes, so it
cannot loop. If the web is away at that moment, nginx serves the copy it holds (`location @kept`) instead of the error.

**A hidden home.** /privacy says a home goes as soon as its confirmation link is opened, and an address sits in a
postcode's page, a home's page, an area's recent sales and the `properties` and `sales` tiles. So `edge_versions.py hidden`
runs every minute: when `property_objection` moves it bumps `HOME_GROUPS` and warms nothing, as objections are rare and
those pages come back as people ask for them. If it fails the 30-day limit still holds, which /privacy names too.

**What is not automatic.** Versions follow the web's code and the data's sources. Two other things change a page, and
each needs a bump by hand (`bump` below): an API change that alters an answer, and a change to a flag in `.env`
(FLAGS.md), as a page or answer with the flag's old value stays kept. `bump all` if in doubt.

## After a data release

    cd /srv/close-knit/deploy
    python3 tools/edge_versions.py sync             # bump what the active release changed, then re-warm those groups
    python3 tools/edge_versions.py sync --dry-run   # which groups it would bump
    python3 tools/edge_versions.py bump school tile-canopy   # or name them
    python3 tools/edge_versions.py bump all         # everything: the same as emptying it, but nothing is lost if it fails
    python3 tools/edge_versions.py show             # the live versions

`sync` compares the active release's members (`product_release_member`) with the ones it saw last, and `SOURCE_GROUPS`
says which groups a source reaches; a source no rule names bumps everything, so name a new one. Every rule reaches
`other`, which holds the home page's release, the stories' figures and `/civic`. The server runs it daily at 04:50, so new
data shows within a day even if nobody runs it. Street trees, canopy and the place points are not release members: after
one of those loads, bump `tile-street-trees`, `tile-canopy`, `tile-green-streets` or `tile-places` by hand.

## Warming it

`deploy/tools/warm-cache.py`, standard library only, on the server. One worker by default, two at most. Rendering is what
costs: a `HIT` costs nothing and the next URL follows at once; after a render it rests as long as the render took. It backs
off when a response takes over 4 s, or over 1 s and three times its recent median, waits while the load is over 0.6 per CPU, and stops
when the disk has under 10 GB free. A stopped run picks up where it was. A fill (`--tier all`, or one tier) leaves a tier
once it has written 97% of that tier's zone, as more would only push out what it wrote; what bots or older versions left
there does not count, since eviction takes that first. Key and group runs never stop for a full zone.

| Tier | What | Size |
|---|---|---|
| `key` | text pages, `/guide`, `/agents`, `/tools`, `/stories`, every ranking, every local authority, what the rankings link to | 1,381 pages |
| `layers` | each metric's value pack, the URL the map paints first | 691 packs |
| `tiles` | London tiles of the place, canopy, tree, green street, cycle lane, collision and planning layers, at the map's zooms | 94,874 tiles |
| `pages` | every area, sector and school page | 70,000 pages, about 12 hours |
| `postcodes` | London's postcodes and their home lists | 288,000 pages, about 3.4 days |

Estimated 9 GB. Home pages (1.28M, 107 GB) are not warmed. `ship.sh` runs `--tier key` in the background after a deploy,
the server daily after `sync`, so bot pages cannot push the key pages out (a read keeps an entry recent). A full run
(`--tier all`) follows a data change that touched everything; `bump` and `sync` run `--groups` for what they changed.
Output: `/srv/backups/warm-cache.out`. `--dry-run` counts the URLs.

It reaches nginx on a loopback port (`127.0.0.1:4181`) as user agent `ck-warm` with the team key: `X-Close-Knit-Team: 1`
would bypass the cache, and through Caddy the key would land in its access log. As run `ck-warm` the API does not limit
it (`ratelimit.py` "Team runs"): one person's budget is 3,000 pages a day. So warm-up runs are in no traffic count.

## Reading it

Every response carries `X-Cache`: `HIT`, `MISS`, `STALE`, `UPDATING` or `BYPASS`.

    sudo tools/cache-report.sh        # hit rate by group and page type, the last 24 hours; disk per zone; live versions
    sudo tools/cache-report.sh 168    # the last week

Grafana: **Page cache hit rate by group** in the Health row of Close Knit · Traffic and bots (`traffic_hourly.cache_hits`).

**What it changes.** A kept page does not reach the web app, so it does not pass the crawler trap's ban check or count
in the limiter. It costs nothing to serve, but a banned address can read every kept page without limit, and a warmed page
never meets a visitor's first request: after a full run that is about 360,000 pages. Named crawler refusals are not
affected, as Caddy matches them before the cache.
