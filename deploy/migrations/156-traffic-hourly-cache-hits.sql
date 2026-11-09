-- traffic_hourly (migration 154) gains the requests nginx answered from the page cache (X-Cache HIT, STALE or UPDATING,
-- deploy/edge-cache/nginx.conf), for the hit rate on Close Knit · Traffic and bots. A second run changes nothing. Hours
-- counted before this hold 0 until tools/crawler-daily.sh counts them again.
ALTER TABLE traffic_hourly ADD COLUMN IF NOT EXISTS cache_hits integer NOT NULL DEFAULT 0;
