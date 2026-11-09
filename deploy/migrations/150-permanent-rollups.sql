-- Anonymous daily counts kept for good (docs/product-analytics.md "Daily counts kept for good").
--
-- Raw rows keep their retention: product_event 180 days (area_api.usage), mcp_call_note 90 (area_api.call_notes),
-- mcp_feedback and site_feedback 365 (area_api.feedback, area_api.site_feedback). Before a raw row is purged its
-- UTC day is counted here by area_api.rollups, and these tables are never purged. They hold only dimensions and
-- counts: no visitor or session id, call or client id, client name, address, user agent, path beyond the page
-- kind, search, intent or other free text. A country, UK region, page kind or unknown referring site that fewer
-- than 3 people (visitor id, else session) used on a day is counted as "other". A day is replaced as a whole, never
-- by fewer rows or events than are stored for it unless asked (python -m area_api.rollups run --force).
-- Production-only like their raw tables; read on the Grafana dashboards. A second run changes nothing.

-- product_event per day, one slice per row: all (channel and traffic only), event (name), device, source
-- (source, source_group), country, region, page, tool, tool_code (tool, ok, code) and client (name, family).
-- A dimension a slice does not use is NULL. visitors = distinct visitor ids, sessions = distinct session tags,
-- people = distinct visitor ids else session tags; distinct counts add up only within one day and slice.
CREATE TABLE IF NOT EXISTS usage_daily (
    day date NOT NULL,
    slice text NOT NULL CHECK (slice IN ('all', 'event', 'device', 'source', 'country', 'region', 'page', 'tool',
                                         'tool_code', 'client')),
    channel text NOT NULL CHECK (channel IN ('web', 'mcp', 'api')),
    traffic text NOT NULL CHECK (traffic IN ('live', 'team', 'tech')),
    name text CHECK (name ~ '^[a-z_]{2,40}$'),
    page text CHECK (page ~ '^[a-z0-9-]{1,30}$'),
    source text CHECK (source ~ '^[a-z0-9][a-z0-9.-]{0,39}$'),
    source_group text CHECK (source_group IN ('ai', 'search')),
    device text CHECK (device IN ('mobile', 'tablet', 'desktop')),
    country text CHECK (country ~ '^([A-Z]{2}|other)$'),
    region text CHECK (char_length(region) BETWEEN 2 AND 40),
    tool text CHECK (tool ~ '^[a-z_]{2,40}$'),
    family text CHECK (family ~ '^[a-z-]{2,20}$'),
    ok boolean,
    code text CHECK (char_length(code) <= 60),
    events integer NOT NULL CHECK (events > 0),
    visitors integer NOT NULL CHECK (visitors >= 0),
    sessions integer NOT NULL CHECK (sessions >= 0),
    people integer NOT NULL CHECK (people >= 0),
    ms_p50 integer CHECK (ms_p50 >= 0),
    ms_p95 integer CHECK (ms_p95 >= 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS usage_daily_key ON usage_daily
    (day, slice, channel, traffic, name, page, source, source_group, device, country, region, tool, family, ok, code)
    NULLS NOT DISTINCT;

-- mcp_call_note per day: calls, conversations (distinct session tags) and calls that carried an intent, which is
-- counted, never kept. family is area_api.usage.client_family of the client name.
CREATE TABLE IF NOT EXISTS mcp_call_daily (
    day date NOT NULL,
    traffic text NOT NULL CHECK (traffic IN ('live', 'team', 'tech')),
    tool text NOT NULL CHECK (tool ~ '^[a-z_]{2,40}$'),
    family text NOT NULL CHECK (family ~ '^[a-z-]{2,20}$'),
    ok boolean NOT NULL,
    code text CHECK (char_length(code) <= 60),
    rating smallint CHECK (rating BETWEEN 1 AND 5),
    calls integer NOT NULL CHECK (calls > 0),
    sessions integer NOT NULL CHECK (sessions >= 0),
    intents integer NOT NULL CHECK (intents >= 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS mcp_call_daily_key ON mcp_call_daily (day, traffic, tool, family, ok, code, rating)
    NULLS NOT DISTINCT;

-- mcp_feedback (channel mcp: kind, rating) and site_feedback (channel web: vote or review, surface, target,
-- rating, vote) per day: items, never their text, reasons, area or path.
CREATE TABLE IF NOT EXISTS feedback_daily (
    day date NOT NULL,
    channel text NOT NULL CHECK (channel IN ('mcp', 'web')),
    traffic text NOT NULL CHECK (traffic IN ('live', 'team', 'tech')),
    kind text NOT NULL CHECK (kind ~ '^[a-z-]{2,20}$'),
    surface text CHECK (surface ~ '^[a-z_]{2,30}$'),
    target text CHECK (target ~ '^[a-z_]{2,30}$'),
    rating smallint CHECK (rating BETWEEN 1 AND 5),
    vote smallint CHECK (vote IN (-1, 1)),
    items integer NOT NULL CHECK (items > 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS feedback_daily_key ON feedback_daily (day, channel, traffic, kind, surface, target, rating, vote)
    NULLS NOT DISTINCT;

GRANT SELECT ON usage_daily, mcp_call_daily, feedback_daily TO close_knit_analytics;
