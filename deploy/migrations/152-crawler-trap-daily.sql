-- The crawler trap's visits per day (docs/product-analytics.md "Crawler trap"), for the Bans row of the Grafana
-- "Close Knit · Traffic and bots" dashboard. The API counts every visit it is told of in its ban store
-- (api/area_api/crawler_trap.py OUTCOMES), and deploy/tools/crawler-daily.sh copies the counts here once a day.
--
-- outcome: banned (a new 24 h ban), banned-again (a client already banned, its ban renewed), trap-off (flag
-- CLOSE_KNIT_TRAP_FREE_CRAWL, or a private preview), or why it was never banned: team, verified-crawler,
-- assistant-range, own-network, browser, named-bot. network: the address's family (ipv4, ipv6, or none when the
-- visit carried no address). Only these counts: no address, network, user agent or URL. A day is replaced as a
-- whole, never by fewer rows or visits than are stored for it unless asked (tools/crawler-daily.sh --force).
-- Production-only like crawler_daily. A second run changes nothing.
CREATE TABLE IF NOT EXISTS crawler_trap_daily (
    day date NOT NULL,
    outcome text NOT NULL CHECK (outcome IN ('banned', 'banned-again', 'trap-off', 'team', 'verified-crawler',
                                             'assistant-range', 'own-network', 'browser', 'named-bot')),
    network text NOT NULL CHECK (network IN ('ipv4', 'ipv6', 'none')),
    visits integer NOT NULL CHECK (visits > 0),
    PRIMARY KEY (day, outcome, network)
);

GRANT SELECT ON crawler_trap_daily TO close_knit_analytics;
