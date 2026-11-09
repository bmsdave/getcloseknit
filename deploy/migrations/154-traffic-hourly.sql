-- Requests, outcomes and response times per hour by group of visitors (docs/product-analytics.md "Health by group"), for
-- the top row of the Grafana "Close Knit · Traffic and bots" dashboard: are people and good bots being served?
-- deploy/tools/crawler-daily.sh counts them from the Caddy access log (crawler_daily.py count_traffic), our own
-- requests left out.
--
-- audience: people (a browser that ran the page that day), good-bots (search, AI search, assistants, link previews, MCP
-- directories), bad-bots (training, SEO, refused search and any other named bot) or unknown (scripts, MCP clients and
-- browsers that never ran the page). target: the kind of page, as in crawler_daily. ok: answered 1xx to 3xx and not a
-- shell. shells: data pages that are the "didn't load" page, inside failed. failed: shells, 5xx and clients that gave up
-- after 10 s. refused: 403 or 429. not_found: 404. Any other 4xx and a quick cancel are in requests only. ms_100 to ms_over: requests
-- by response time, each bucket up to its limit in milliseconds. Only these counts: no address, user agent or URL. A
-- day is replaced as a whole, never by fewer rows or requests than are stored for it unless asked
-- (tools/crawler-daily.sh --force). Production-only like crawler_daily. A second run changes nothing.
CREATE TABLE IF NOT EXISTS traffic_hourly (
    hour timestamptz NOT NULL,
    audience text NOT NULL CHECK (audience IN ('people', 'good-bots', 'bad-bots', 'unknown')),
    target text NOT NULL CHECK (target ~ '^[a-z0-9-]{2,20}$'),
    requests integer NOT NULL CHECK (requests > 0),
    ok integer NOT NULL DEFAULT 0,
    shells integer NOT NULL DEFAULT 0,
    failed integer NOT NULL DEFAULT 0,
    refused integer NOT NULL DEFAULT 0,
    not_found integer NOT NULL DEFAULT 0,
    ms_100 integer NOT NULL DEFAULT 0,
    ms_300 integer NOT NULL DEFAULT 0,
    ms_1000 integer NOT NULL DEFAULT 0,
    ms_3000 integer NOT NULL DEFAULT 0,
    ms_10000 integer NOT NULL DEFAULT 0,
    ms_over integer NOT NULL DEFAULT 0,
    PRIMARY KEY (hour, audience, target)
);

GRANT SELECT ON traffic_hourly TO close_knit_analytics;
