-- 151: why an area has no crime figure, and the figures that stand in behind flags (FLAGS.md).
-- Written by deploy/tools/etl_crime_release.py with every crime load; metric_value keeps such areas suppressed.
-- Safe to run again; apply with psql --single-transaction -v ON_ERROR_STOP=1.
--
--   crime_gap   one row per area and 12-month window where the area's police force did not publish every month
--               (reason 'missing-force-month') or no force publishes at all ('no-force-data'): the police force
--               area, the police.uk force and the window's missing months. estimate is the rate over the months
--               present x 12 / months_present where at most 2 are missing (CLOSE_KNIT_CRIME_PARTIAL_YEAR);
--               last_known, only in the latest window and only without an estimate, is the area's last full
--               12-month window, last_known_from to last_known_to (CLOSE_KNIT_CRIME_LAST_KNOWN). Both are offences
--               per 1,000 residents a year, never ranked.

CREATE TABLE IF NOT EXISTS crime_gap (
    geography_id text NOT NULL,
    period date NOT NULL,
    reason text NOT NULL CHECK (reason IN ('missing-force-month', 'no-force-data')),
    police_area_code text,
    force text,
    force_name text,
    missing_months date[] NOT NULL DEFAULT '{}',
    estimate double precision CHECK (estimate >= 0),
    estimate_offences integer,
    months_present smallint NOT NULL CHECK (months_present BETWEEN 0 AND 12),
    last_known double precision CHECK (last_known >= 0),
    last_known_offences integer,
    last_known_from date,
    last_known_to date,
    source_release_id text NOT NULL REFERENCES source_release (id),
    PRIMARY KEY (geography_id, period, source_release_id),
    CHECK ((last_known IS NULL) = (last_known_to IS NULL))
);

CREATE INDEX IF NOT EXISTS crime_gap_period ON crime_gap (period, source_release_id);
