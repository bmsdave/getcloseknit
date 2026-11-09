-- 139: when homes were built, per area, loaded by deploy/tools/etl_build_age.py. Safe to run again; apply with
-- psql --single-transaction -v ON_ERROR_STOP=1.
--
--   area_build_period  homes on the VOA valuation list by build period (CTSOP4.1, OGL v3), grouped into six eras,
--                      per LSOA as published (rounded to 10), then MSOAs and LADs as sums of their LSOAs
--                      (roll_up_area_home, migration 063). unknown: no build period recorded. total = all seven.
--   build-age          map metric: each LSOA's era with the most homes of known period, 1 = before 1900 ...
--                      6 = 2000 onwards (a tie names the older era); categorical, so no percentile; suppressed
--                      under 50 homes of known period (rebuild_build_period()).
--
-- Eras (VOA's bins have no 1940-1944): 1 before 1900 (Georgian and Victorian; VOA has one class for both),
-- 2 1900-1918 (Edwardian), 3 1919-1939 (interwar), 4 1945-1972 (postwar), 5 1973-1999, 6 2000 onwards.
-- The legend's colours are web/src/lib/build-age.ts's (web/tests/build-age.test.ts checks they agree).

CREATE TABLE IF NOT EXISTS area_build_period (
    geography_id text PRIMARY KEY REFERENCES area_geography(id),
    pre_1900 integer NOT NULL CHECK (pre_1900 >= 0),
    from_1900 integer NOT NULL CHECK (from_1900 >= 0),
    from_1919 integer NOT NULL CHECK (from_1919 >= 0),
    from_1945 integer NOT NULL CHECK (from_1945 >= 0),
    from_1973 integer NOT NULL CHECK (from_1973 >= 0),
    from_2000 integer NOT NULL CHECK (from_2000 >= 0),
    unknown integer NOT NULL CHECK (unknown >= 0),
    total integer NOT NULL CHECK (total >= 0),       -- the six eras + unknown
    period date NOT NULL,                            -- the valuation list date's month: 2025-03-01
    source_release_id text NOT NULL REFERENCES source_release(id)
);

-- Sum the LSOAs up to MSOAs and LADs, then write the build-age metric for the LSOAs. Each row keeps its own
-- release, so a London-only reload leaves the rest of England's rows and values as they were.
CREATE OR REPLACE FUNCTION public.rebuild_build_period(p_source_release_id text)
RETURNS integer
LANGUAGE plpgsql
AS $$
DECLARE
    n integer;
    latest date;
BEGIN
    DELETE FROM area_build_period t USING area_geography g WHERE g.id = t.geography_id AND g.kind <> 'lsoa';
    PERFORM roll_up_area_home('area_build_period',
        ARRAY['pre_1900', 'from_1900', 'from_1919', 'from_1945', 'from_1973', 'from_2000', 'unknown', 'total'],
        ARRAY['period', 'source_release_id']);
    SELECT max(period) INTO latest FROM area_build_period;

    INSERT INTO metric_definition (id, carrier, unit, direction, definition, source_release_id)
    VALUES ('build-age', 'lsoa', 'era', 'neutral', jsonb_build_object(
        'label', 'Building age', 'shortLabel', 'Building age',
        'description', 'When most of the area''s homes were built, by era (VOA valuation list, '
            || to_char(latest, 'FMMonth YYYY') || '). Georgian and Victorian homes share one class: before 1900.',
        'legend', '[{"value": 1, "colour": "#c2453a", "label": "Before 1900"},
                    {"value": 2, "colour": "#e06a10", "label": "1900–1918"},
                    {"value": 3, "colour": "#d23d8a", "label": "1919–1939"},
                    {"value": 4, "colour": "#8e5ae0", "label": "1945–1972"},
                    {"value": 5, "colour": "#1f78b6", "label": "1973–1999"},
                    {"value": 6, "colour": "#1696a8", "label": "2000 on"}]'::jsonb,
        'sourceId', 'voa-ctsop', 'sourceName', 'VOA Council Tax: stock of properties',
        'methodologyPath', '/guide/people-and-homes', 'freshness', to_char(latest, 'YYYY-MM'),
        'caveats', jsonb_build_array(
            'Homes on the valuation list by the build period VOA records, rounded by VOA to the nearest 10.',
            'One class for every home built before 1900: Georgian and Victorian are not told apart.',
            'A rebuilt or converted home can carry its later period.',
            'Areas with fewer than 50 homes of known period show no era.',
            'VOA Council Tax: stock of properties, Open Government Licence v3.0.')),
        p_source_release_id)
    ON CONFLICT (id) DO UPDATE SET definition = EXCLUDED.definition, source_release_id = EXCLUDED.source_release_id;

    DELETE FROM metric_value WHERE metric_id = 'build-age';
    INSERT INTO metric_value (geography_id, metric_id, period, value, region_percentile, sample_count, quality,
        source_release_id)
    WITH known AS (
        SELECT t.*, t.total - t.unknown AS dated,
               greatest(t.pre_1900, t.from_1900, t.from_1919, t.from_1945, t.from_1973, t.from_2000) AS top
        FROM area_build_period t JOIN area_geography g ON g.id = t.geography_id AND g.kind = 'lsoa'
    )
    SELECT k.geography_id, 'build-age', k.period,
           CASE WHEN k.dated >= 50 THEN CASE k.top WHEN k.pre_1900 THEN 1 WHEN k.from_1900 THEN 2 WHEN k.from_1919 THEN 3
               WHEN k.from_1945 THEN 4 WHEN k.from_1973 THEN 5 ELSE 6 END END::float8,
           NULL, k.dated, CASE WHEN k.dated >= 50 THEN 'observed' ELSE 'suppressed' END::metric_quality,
           k.source_release_id
    FROM known k;

    SELECT count(*) INTO n FROM area_build_period;
    RETURN n;
END;
$$;
