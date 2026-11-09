-- A bot whose operator publishes its addresses and that names itself from outside them is a spoofer
-- (api/area_api/crawler_ranges.py BOT_RANGES, deploy/tools/crawler_daily.py): crawler_daily keeps it under the name it
-- claims with kind spoofed-bots, and traffic_hourly counts it in bad-bots with section spoofed-bots (a section has no
-- check to widen). Days counted before this hold spoofers under the bot they claimed until tools/crawler-daily.sh
-- --days 30 counts them again. A second run changes nothing.
ALTER TABLE crawler_daily DROP CONSTRAINT IF EXISTS crawler_daily_kind_check;
ALTER TABLE crawler_daily ADD CONSTRAINT crawler_daily_kind_check
    CHECK (kind IN ('training', 'seo', 'search', 'ai-search', 'assistant', 'preview', 'mcp-registry', 'other', 'unnamed',
                    'spoofed-bots'));
