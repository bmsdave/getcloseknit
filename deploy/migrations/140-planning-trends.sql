-- 140: home works and refusals from planning decisions, per area and year, loaded by
-- deploy/tools/etl_planning_trends.py. Safe to run again; apply with psql --single-transaction -v ON_ERROR_STOP=1.
--
--   area_planning_year     householder applications decided (granted or refused) and refused, per area and
--                          calendar year of the decision. LADs: MHCLG PS2 (OGL v3), every English council, with the
--                          quarters it reported (a council formed mid-year has fewer). London LSOAs: the GLA Planning
--                          London Datahub, by the site's centroid; MSOAs are sums of their LSOAs. datahub_share (London
--                          LADs): the datahub's count over the council's PS2 count that year; under 0.7 the borough's
--                          LSOAs and MSOAs are not used for that year.
--   planning_trend_stage   the datahub decisions of one load (year, refused, centroid) while it runs; emptied by
--                          rebuild_planning_trends(), so no application, address or point outlives the load.
--   planning-home-works    map metric: householder decisions a year per 1,000 homes on the VOA list (migration 139).
--   planning-refusal-rate  map metric: % of householder decisions refused.
--
-- Both over the window p_first_year..p_last_year. A London LSOA in a borough whose datahub share is 0.7 or more in two
-- years of the window or more reads its own value over those years only (10 decisions for home works, 30 for
-- refusals), else its MSOA's; failing both, and for every LSOA outside London, its LAD's PS2 value over the window
-- (quality fallback, carrier_geography_id naming the area).

CREATE TABLE IF NOT EXISTS area_planning_year (
    geography_id text NOT NULL REFERENCES area_geography(id),
    year smallint NOT NULL CHECK (year BETWEEN 1979 AND 2100),
    decided integer NOT NULL CHECK (decided >= 0),
    refused integer NOT NULL CHECK (refused >= 0 AND refused <= decided),
    quarters smallint NOT NULL DEFAULT 4 CHECK (quarters BETWEEN 1 AND 4),
    source text NOT NULL CHECK (source IN ('pld', 'ps2')),
    datahub_share real CHECK (datahub_share >= 0),
    source_release_id text NOT NULL REFERENCES source_release(id),
    PRIMARY KEY (geography_id, year)
);

CREATE UNLOGGED TABLE IF NOT EXISTS planning_trend_stage (
    year smallint NOT NULL,
    refused boolean NOT NULL,
    lat double precision NOT NULL,
    lon double precision NOT NULL
);

CREATE OR REPLACE FUNCTION public.rebuild_planning_trends(p_ps2_release_id text, p_pld_release_id text,
                                                          p_first_year integer, p_last_year integer)
RETURNS integer
LANGUAGE plpgsql
AS $$
DECLARE
    n integer;
    v_period date := make_date(p_last_year, 12, 1);
    v_from integer;
    v_to integer;
BEGIN
    -- The datahub's decisions into London LSOAs (a point on a shared edge goes to one), then MSOAs as their sums.
    DELETE FROM area_planning_year t USING area_geography g
    WHERE g.id = t.geography_id AND g.kind IN ('lsoa', 'msoa');
    UPDATE area_planning_year SET datahub_share = NULL WHERE datahub_share IS NOT NULL;
    SELECT min(year), max(year) INTO v_from, v_to FROM planning_trend_stage;
    IF p_pld_release_id IS NOT NULL AND v_from IS NOT NULL THEN
        INSERT INTO area_planning_year (geography_id, year, decided, refused, source, source_release_id)
        SELECT g.id, s.year, count(*), count(*) FILTER (WHERE s.refused), 'pld', p_pld_release_id
        FROM planning_trend_stage s
        CROSS JOIN LATERAL (
            SELECT a.id FROM area_geography a
            WHERE a.kind = 'lsoa' AND ST_Intersects(a.geometry, ST_SetSRID(ST_MakePoint(s.lon, s.lat), 4326))
            ORDER BY a.id LIMIT 1) g
        WHERE NOT EXISTS (SELECT 1 FROM outside_london_area o WHERE o.area_id = g.id)
        GROUP BY g.id, s.year;
        INSERT INTO area_planning_year (geography_id, year, decided, refused, source, source_release_id)
        SELECT g.parent_id, t.year, sum(t.decided), sum(t.refused), 'pld', p_pld_release_id
        FROM area_planning_year t JOIN area_geography g ON g.id = t.geography_id AND g.kind = 'lsoa'
        WHERE g.parent_id IS NOT NULL
        GROUP BY g.parent_id, t.year;
        UPDATE area_planning_year p
           SET datahub_share = CASE WHEN p.decided = 0 THEN 1 ELSE round(coalesce((
                   SELECT sum(t.decided) FROM area_planning_year t JOIN area_geography m ON m.id = t.geography_id
                   WHERE m.kind = 'msoa' AND m.parent_id = p.geography_id AND t.year = p.year), 0)::numeric
                   / p.decided, 3) END
          FROM area_geography g
         WHERE g.id = p.geography_id AND g.kind = 'lad' AND p.source = 'ps2' AND p.year BETWEEN v_from AND v_to
           AND NOT EXISTS (SELECT 1 FROM outside_london_area o WHERE o.area_id = g.id);
    END IF;
    TRUNCATE planning_trend_stage;

    INSERT INTO metric_definition (id, carrier, unit, direction, definition, source_release_id)
    SELECT k.id, 'lsoa', k.unit, 'neutral', '{}'::jsonb, p_ps2_release_id
    FROM (VALUES ('planning-home-works', 'per 1,000 homes a year'), ('planning-refusal-rate', '%')) k(id, unit)
    ON CONFLICT (id) DO NOTHING;

    DELETE FROM metric_value WHERE metric_id IN ('planning-home-works', 'planning-refusal-rate');
    INSERT INTO metric_value (geography_id, metric_id, period, value, region_percentile, sample_count, quality,
        carrier_geography_id, carrier_sample_count, source_release_id)
    WITH usable AS (  -- London borough-years of the window the datahub covers (70% of the PS2 count or more)
        SELECT p.geography_id AS lad_id, p.year
        FROM area_planning_year p
        WHERE p.source = 'ps2' AND p.year BETWEEN p_first_year AND p_last_year AND p.datahub_share >= 0.7
    ), covered AS (  -- boroughs with two such years or more: their neighbourhoods use the datahub
        SELECT lad_id, count(*) AS years FROM usable GROUP BY lad_id HAVING count(*) >= 2
    ), win_pld AS (  -- LSOA and MSOA counts over the borough's usable years only
        SELECT t.geography_id, sum(t.decided) AS decided, sum(t.refused) AS refused,
               min(t.source_release_id) AS release
        FROM area_planning_year t
        JOIN area_geography g ON g.id = t.geography_id
        LEFT JOIN area_geography m ON m.id = g.parent_id
        JOIN usable u ON u.lad_id = CASE WHEN g.kind = 'lsoa' THEN m.parent_id ELSE g.parent_id END
                     AND u.year = t.year
        WHERE t.source = 'pld'
        GROUP BY t.geography_id
    ), win_ps2 AS (
        SELECT t.geography_id, sum(t.decided) AS decided, sum(t.refused) AS refused, sum(t.quarters) / 4.0 AS span,
               min(t.source_release_id) AS release
        FROM area_planning_year t
        WHERE t.source = 'ps2' AND t.year BETWEEN p_first_year AND p_last_year
        GROUP BY t.geography_id
    ), levels AS (
        -- Each LSOA's candidates, its own area first.
        SELECT l.id, c.rank, c.area_id, h.total AS homes,
               CASE WHEN c.rank = 3 THEN s.decided ELSE d.decided END AS decided,
               CASE WHEN c.rank = 3 THEN s.refused ELSE d.refused END AS refused,
               CASE WHEN c.rank = 3 THEN s.release ELSE d.release END AS release,
               CASE WHEN c.rank = 3 THEN s.span ELSE x.years END AS span
        FROM area_geography l
        JOIN area_geography m ON m.id = l.parent_id
        LEFT JOIN covered x ON x.lad_id = m.parent_id
        CROSS JOIN LATERAL (VALUES (1, l.id), (2, m.id), (3, m.parent_id)) c(rank, area_id)
        LEFT JOIN win_pld d ON d.geography_id = c.area_id AND c.rank < 3
        LEFT JOIN win_ps2 s ON s.geography_id = c.area_id AND c.rank = 3
        LEFT JOIN area_build_period h ON h.geography_id = c.area_id
        WHERE l.kind = 'lsoa' AND (c.rank = 3 OR x.lad_id IS NOT NULL)
    ), chosen AS (
        SELECT DISTINCT ON (v.id, k.metric_id) v.id, k.metric_id, v.rank, v.area_id, v.decided, v.release,
               CASE k.metric_id
                   WHEN 'planning-home-works' THEN round((v.decided / v.span / v.homes * 1000)::numeric, 1)::float8
                   ELSE round((100.0 * v.refused / v.decided)::numeric, 1)::float8 END AS value
        FROM levels v
        CROSS JOIN (VALUES ('planning-home-works', 10), ('planning-refusal-rate', 30)) k(metric_id, min_decided)
        WHERE v.decided >= k.min_decided AND v.span > 0
          AND (k.metric_id <> 'planning-home-works' OR coalesce(v.homes, 0) >= 50)
        ORDER BY v.id, k.metric_id, v.rank
    )
    SELECT c.id, c.metric_id, v_period, c.value,
           round(100 * percent_rank() OVER (PARTITION BY c.metric_id, area_rank_region(c.id) ORDER BY c.value))::smallint,
           c.decided, CASE WHEN c.rank = 1 THEN 'observed' ELSE 'fallback' END::metric_quality,
           CASE WHEN c.rank = 1 THEN NULL ELSE c.area_id END, CASE WHEN c.rank = 1 THEN NULL ELSE c.decided END,
           c.release
    FROM chosen c;

    -- Definitions: a five-step legend at the 10th-90th percentiles of the LSOA values.
    UPDATE metric_definition d
       SET definition = jsonb_build_object(
               'label', q.label, 'shortLabel', q.label, 'description', q.description,
               'sourceId', 'planning-decisions',
               'sourceName', 'MHCLG planning application statistics (PS2); GLA Planning London Datahub',
               'methodologyPath', '/guide/people-and-homes', 'freshness', p_last_year::text,
               'legend', CASE WHEN q.c1 IS NULL THEN '[]'::jsonb ELSE jsonb_build_array(
                   jsonb_build_object('value', q.c1, 'colour', q.k1, 'label', q.c1 || q.suffix),
                   jsonb_build_object('value', q.c2, 'colour', q.k2, 'label', q.c2 || q.suffix),
                   jsonb_build_object('value', q.c3, 'colour', q.k3, 'label', q.c3 || q.suffix),
                   jsonb_build_object('value', q.c4, 'colour', q.k4, 'label', q.c4 || q.suffix),
                   jsonb_build_object('value', q.c5, 'colour', q.k5, 'label', q.c5 || q.suffix || '+')) END,
               'caveats', jsonb_build_array(
                   'Householder applications only (extensions, lofts, alterations to a house), in the year the council '
                       || 'decided them; withdrawn and undetermined applications are left out.',
                   q.caveat,
                   'Outside London, and in a London borough whose datahub feed holds under 70% of what it reported to '
                       || 'MHCLG, every neighbourhood shows its council''s figure.',
                   'MHCLG, Live tables on planning application statistics (PS2); Planning London Datahub, Greater '
                       || 'London Authority. Both licensed under the Open Government Licence v3.0.')),
           source_release_id = p_ps2_release_id
      FROM (
        SELECT k.id, k.label, k.suffix, k.caveat, k.k1, k.k2, k.k3, k.k4, k.k5,
               replace(replace(k.description, '{first}', p_first_year::text), '{last}', p_last_year::text) AS description,
               round(percentile_cont(0.1) WITHIN GROUP (ORDER BY v.value)::numeric, k.digits) AS c1,
               round(percentile_cont(0.3) WITHIN GROUP (ORDER BY v.value)::numeric, k.digits) AS c2,
               round(percentile_cont(0.5) WITHIN GROUP (ORDER BY v.value)::numeric, k.digits) AS c3,
               round(percentile_cont(0.7) WITHIN GROUP (ORDER BY v.value)::numeric, k.digits) AS c4,
               round(percentile_cont(0.9) WITHIN GROUP (ORDER BY v.value)::numeric, k.digits) AS c5
        FROM (VALUES
            ('planning-home-works', 'Home works', '', 1,
             'Householder planning applications (extensions, lofts, alterations) decided a year per 1,000 homes, '
                 || '{first}–{last}.',
             'Per 1,000 homes on the VOA valuation list; an area with under 10 decisions shows its MSOA''s or '
                 || 'council''s rate.',
             '#c7e9b4', '#7fcdbb', '#41b6c4', '#1d91c0', '#225ea8'),
            ('planning-refusal-rate', 'Refusals', '%', 0,
             'Share of householder planning applications the council refused, {first}–{last}.',
             'An area needs 30 decisions in the window for its own share; else its MSOA''s, else its council''s.',
             '#2166ac', '#92c5de', '#f4a582', '#d6604d', '#b2182b')
        ) k(id, label, suffix, digits, description, caveat, k1, k2, k3, k4, k5)
        LEFT JOIN metric_value v ON v.metric_id = k.id
        GROUP BY k.id, k.label, k.suffix, k.digits, k.description, k.caveat, k.k1, k.k2, k.k3, k.k4, k.k5
      ) q
     WHERE d.id = q.id;

    SELECT count(*) INTO n FROM metric_value WHERE metric_id IN ('planning-home-works', 'planning-refusal-rate');
    RETURN n;
END;
$$;
