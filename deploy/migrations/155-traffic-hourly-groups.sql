-- traffic_hourly (migration 154) gains mcp-clients, so that unknown holds only what the log cannot place, and a section
-- inside each group, so that 175,000 bad-bot requests can be read apart.
--
-- people: a browser address whose page sent a usage batch that day. mcp-clients: scripts naming no bot on /mcp and its
-- discovery files, which may be real users. good-bots also takes monitors (a user agent naming a probe, a monitor or a
-- health check). bad-bots also takes scanners (over 20% 404s), browsers that never ran the page and scripts anywhere
-- else. unknown: browsers that loaded the assets and sent no batch, perhaps a person with analytics off.
-- section: for bad-bots training, seo, refused-search, other-bots, scanners, disguised-browsers or scripts; for good-bots
-- search, ai-search, assistant, preview, mcp-registry or monitors; else the group's own name. A second run changes
-- nothing. Rows counted before this hold the old groups and no section until tools/crawler-daily.sh --days 30 counts them.
ALTER TABLE traffic_hourly DROP CONSTRAINT IF EXISTS traffic_hourly_audience_check;
ALTER TABLE traffic_hourly ADD CONSTRAINT traffic_hourly_audience_check
    CHECK (audience IN ('people', 'mcp-clients', 'good-bots', 'bad-bots', 'unknown'));
ALTER TABLE traffic_hourly ADD COLUMN IF NOT EXISTS section text NOT NULL DEFAULT '';
ALTER TABLE traffic_hourly DROP CONSTRAINT IF EXISTS traffic_hourly_pkey;
ALTER TABLE traffic_hourly ADD CONSTRAINT traffic_hourly_pkey PRIMARY KEY (hour, audience, section, target);
