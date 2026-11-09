-- 143: kinds of home works, the Renovation score and the planning-controls map tiles, loaded by
-- deploy/tools/etl_planning_trends.py after migration 140. Safe to run again; apply with
-- psql --single-transaction -v ON_ERROR_STOP=1.
--
--   planning_trend_stage.kinds  the kinds of works an application's description names (the ETL reads them and
--                               drops the description): loft, rear, side, basement, outbuilding, front, windows.
--   area_planning_kind_year     London householder decisions (GLA Planning London Datahub, OGL v3) per area, kind
--                               of works and decision year: LSOAs by site centroid, MSOAs and boroughs as their
--                               sums. An application naming several works counts under each; "windows" is the one
--                               whose works are windows and doors alone. Counts only.
--   planning-renovation         map metric, 0-100, higher is easier: 60% the share of householder decisions
--                               granted (100 - planning-refusal-rate, with its fallbacks), 30% the share of land
--                               outside conservation areas and householder Article 4 directions (area_restriction,
--                               migration 063), 10% the homes not matched by a listed building (listed buildings
--                               per 100 homes on the VOA list, capped at 100).
--   planning_control_tile()     vector tiles of conservation areas and householder Article 4 directions (outlines,
--                               names only), drawn over the Renovation layer from zoom 10.

ALTER TABLE planning_trend_stage ADD COLUMN IF NOT EXISTS kinds text[] NOT NULL DEFAULT '{}';

CREATE TABLE IF NOT EXISTS area_planning_kind_year (
    geography_id text NOT NULL REFERENCES area_geography(id),
    kind text NOT NULL CHECK (kind IN ('loft', 'rear', 'side', 'basement', 'outbuilding', 'front', 'windows')),
    year smallint NOT NULL CHECK (year BETWEEN 2000 AND 2100),
    decided integer NOT NULL CHECK (decided >= 0),
    refused integer NOT NULL CHECK (refused >= 0 AND refused <= decided),
    source_release_id text NOT NULL REFERENCES source_release(id),
    PRIMARY KEY (geography_id, kind, year)
);

-- The stage's kinds into London LSOAs, MSOAs and boroughs. Runs before rebuild_planning_trends(), which empties
-- the stage; which borough-years are complete enough is read from area_planning_year.datahub_share at query time.
CREATE OR REPLACE FUNCTION public.rebuild_planning_kinds(p_pld_release_id text)
RETURNS integer
LANGUAGE plpgsql
AS $$
DECLARE
    n integer;
BEGIN
    TRUNCATE area_planning_kind_year;
    INSERT INTO area_planning_kind_year (geography_id, kind, year, decided, refused, source_release_id)
    SELECT g.id, k.kind, s.year, count(*), count(*) FILTER (WHERE s.refused), p_pld_release_id
    FROM planning_trend_stage s
    CROSS JOIN LATERAL unnest(s.kinds) k(kind)
    CROSS JOIN LATERAL (
        SELECT a.id FROM area_geography a
        WHERE a.kind = 'lsoa' AND ST_Intersects(a.geometry, ST_SetSRID(ST_MakePoint(s.lon, s.lat), 4326))
        ORDER BY a.id LIMIT 1) g
    WHERE cardinality(s.kinds) > 0 AND NOT EXISTS (SELECT 1 FROM outside_london_area o WHERE o.area_id = g.id)
    GROUP BY g.id, k.kind, s.year;
    -- MSOAs, then boroughs, as sums of the level below.
    INSERT INTO area_planning_kind_year (geography_id, kind, year, decided, refused, source_release_id)
    SELECT g.parent_id, t.kind, t.year, sum(t.decided), sum(t.refused), p_pld_release_id
    FROM area_planning_kind_year t JOIN area_geography g ON g.id = t.geography_id AND g.kind = 'lsoa'
    WHERE g.parent_id IS NOT NULL
    GROUP BY g.parent_id, t.kind, t.year;
    INSERT INTO area_planning_kind_year (geography_id, kind, year, decided, refused, source_release_id)
    SELECT g.parent_id, t.kind, t.year, sum(t.decided), sum(t.refused), p_pld_release_id
    FROM area_planning_kind_year t JOIN area_geography g ON g.id = t.geography_id AND g.kind = 'msoa'
    WHERE g.parent_id IS NOT NULL
    GROUP BY g.parent_id, t.kind, t.year;
    SELECT count(*) INTO n FROM area_planning_kind_year;
    RETURN n;
END;
$$;

-- The Renovation score per LSOA from planning-refusal-rate (migration 140, so after rebuild_planning_trends()),
-- the LSOA's own land under conservation areas or householder Article 4 and its listed buildings per 100 homes.
CREATE OR REPLACE FUNCTION public.rebuild_planning_renovation(p_ps2_release_id text, p_first_year integer,
                                                              p_last_year integer)
RETURNS integer
LANGUAGE plpgsql
AS $$
DECLARE
    n integer;
BEGIN
    INSERT INTO metric_definition (id, carrier, unit, direction, definition, source_release_id)
    VALUES ('planning-renovation', 'lsoa', 'score', 'higher-is-better', '{}'::jsonb, p_ps2_release_id)
    ON CONFLICT (id) DO NOTHING;

    DELETE FROM metric_value WHERE metric_id = 'planning-renovation';
    INSERT INTO metric_value (geography_id, metric_id, period, value, region_percentile, sample_count, quality,
        carrier_geography_id, carrier_sample_count, source_release_id)
    WITH parts AS (
        SELECT v.geography_id, v.period, v.quality, v.sample_count, v.carrier_geography_id, v.carrier_sample_count,
               v.source_release_id, 100 - v.value AS approval,
               100 * r.restricted_m2 / r.area_m2 AS restricted,
               least(100, 100.0 * (r.listed_grade_i + r.listed_grade_ii_star + r.listed_grade_ii) / h.total) AS listed
        FROM metric_value v
        JOIN area_restriction r ON r.geography_id = v.geography_id AND r.area_m2 > 0
        JOIN area_build_period h ON h.geography_id = v.geography_id AND h.total >= 50
        WHERE v.metric_id = 'planning-refusal-rate' AND v.value IS NOT NULL
    ), scored AS (
        SELECT p.*, round((0.6 * p.approval + 0.3 * (100 - p.restricted) + 0.1 * (100 - p.listed))::numeric)::float8
                    AS score
        FROM parts p
    )
    SELECT s.geography_id, 'planning-renovation', s.period, s.score,
           round(100 * percent_rank() OVER (PARTITION BY area_rank_region(s.geography_id) ORDER BY s.score))::smallint,
           s.sample_count, s.quality, s.carrier_geography_id, s.carrier_sample_count, s.source_release_id
    FROM scored s;

    UPDATE metric_definition d
       SET definition = jsonb_build_object(
               'label', 'Renovation', 'shortLabel', 'Renovation',
               'description', 'How easy home works are here, 0-100: approval of householder planning applications '
                   || p_first_year || '–' || p_last_year || ', land outside conservation areas and Article 4 '
                   || 'directions, and few listed buildings.',
               'sourceId', 'planning-decisions',
               'sourceName', 'MHCLG planning statistics (PS2); GLA Planning London Datahub; planning.data.gov.uk; '
                   || 'Historic England',
               'methodologyPath', '/guide/people-and-homes', 'freshness', p_last_year::text,
               'legend', CASE WHEN q.c1 IS NULL THEN '[]'::jsonb ELSE jsonb_build_array(
                   jsonb_build_object('value', q.c1, 'colour', '#b2182b', 'label', q.c1::text),
                   jsonb_build_object('value', q.c2, 'colour', '#d6604d', 'label', q.c2::text),
                   jsonb_build_object('value', q.c3, 'colour', '#f4a582', 'label', q.c3::text),
                   jsonb_build_object('value', q.c4, 'colour', '#92c5de', 'label', q.c4::text),
                   jsonb_build_object('value', q.c5, 'colour', '#2166ac', 'label', q.c5 || '+')) END,
               'caveats', jsonb_build_array(
                   'A score, not a forecast for one home: 60% the share of householder applications granted (the '
                       || 'Refusals layer''s area, with its fallbacks), 30% the share of land outside conservation '
                       || 'areas and householder Article 4 directions, 10% listed buildings per 100 homes (capped).',
                   'Conservation areas and Article 4 directions are as councils publish them; a council that '
                       || 'publishes no Article 4 data counts as none.',
                   'Coloured by rank within the area''s region; the area card gives each part and the approval '
                       || 'rate by kind of works (London).',
                   'MHCLG PS2; Planning London Datahub (GLA); planning.data.gov.uk; Historic England. Open '
                       || 'Government Licence v3.0.')),
           source_release_id = p_ps2_release_id
      FROM (
        SELECT round(percentile_cont(0.1) WITHIN GROUP (ORDER BY v.value)::numeric) AS c1,
               round(percentile_cont(0.3) WITHIN GROUP (ORDER BY v.value)::numeric) AS c2,
               round(percentile_cont(0.5) WITHIN GROUP (ORDER BY v.value)::numeric) AS c3,
               round(percentile_cont(0.7) WITHIN GROUP (ORDER BY v.value)::numeric) AS c4,
               round(percentile_cont(0.9) WITHIN GROUP (ORDER BY v.value)::numeric) AS c5
        FROM metric_value v WHERE v.metric_id = 'planning-renovation'
      ) q
     WHERE d.id = 'planning-renovation';

    SELECT count(*) INTO n FROM metric_value WHERE metric_id = 'planning-renovation';
    RETURN n;
END;
$$;

-- Conservation areas (`conservation_areas`) and householder Article 4 directions (`article4_areas`) as outlines
-- with their names, from zoom 10; simplified to about a pixel. Empty below zoom 10.
CREATE OR REPLACE FUNCTION public.planning_control_tile(p_z integer, p_x integer, p_y integer)
RETURNS bytea
LANGUAGE sql STABLE
AS $$
    WITH tile AS (
        SELECT ST_TileEnvelope(p_z, p_x, p_y) AS bounds,
               ST_Transform(ST_TileEnvelope(p_z, p_x, p_y), 27700) AS box,
               40075016.0 / (256 * 2 ^ p_z) AS pixel
    ), conservation AS (
        SELECT ST_AsMVTGeom(ST_Transform(ST_Simplify(c.geom, tile.pixel), 3857), tile.bounds, 4096, 16, true) AS geom,
               c.name
        FROM conservation_area c, tile
        WHERE p_z >= 10 AND c.geom && tile.box
    ), article4 AS (
        SELECT ST_AsMVTGeom(ST_Transform(ST_Simplify(a.geom, tile.pixel), 3857), tile.bounds, 4096, 16, true) AS geom,
               a.name
        FROM article4_area a, tile
        WHERE p_z >= 10 AND a.householder AND a.geom && tile.box
    )
    SELECT coalesce((SELECT ST_AsMVT(f, 'conservation_areas', 4096, 'geom') FROM conservation f WHERE f.geom IS NOT NULL), '')
        || coalesce((SELECT ST_AsMVT(f, 'article4_areas', 4096, 'geom') FROM article4 f WHERE f.geom IS NOT NULL), '');
$$;
