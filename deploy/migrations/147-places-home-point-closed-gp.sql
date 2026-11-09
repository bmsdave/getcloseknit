-- 147: where an area's places are measured from, and GP surgeries the NHS has closed.
-- Safe to run again; apply with psql --single-transaction -v ON_ERROR_STOP=1.
--
--   area_home_point  each LSOA's home-weighted point: the mean of its homes' OS Open UPRN points (`property`), moved
--                    onto the LSOA's edge when the mean falls outside it; only LSOAs with HOME_POINT_MIN homes.
--                    personal_places.AREA_POINTS_SQL and get_places read it before ST_PointOnSurface, which can sit
--                    at the far end of an area from its homes (Tottenham Green West: 729 m to PureGym Seven
--                    Sisters, its homes 623 m on average). rebuild_area_home_point() after every property load.
--   nhs_gp_site      NHS ODS GP practices (role RO177 with RO76) and branch surgeries (RO96), active or inactive,
--                    at their postcode's centre (ONSPD); loaded by deploy/tools/etl_health.py load-gp-sites (OGL v3).
--   place_closed     places the API never lists or measures to: a doctors place (unified `place`, or `place_amenity`
--                    kind gp as osm:<id>) named like an inactive NHS site within 1 km, with no active NHS site of
--                    that name within 1 km, none at all within 100 m and none at the inactive site's postcode
--                    (Hardwick Surgery, Banbury: branch K84028001 inactive). rebuild_place_closed() after every
--                    places or ODS load.

CREATE TABLE IF NOT EXISTS area_home_point (
    geography_id text PRIMARY KEY REFERENCES area_geography(id) ON DELETE CASCADE,
    location geometry(Point, 4326) NOT NULL,
    homes integer NOT NULL CHECK (homes > 0)
);

CREATE OR REPLACE FUNCTION public.rebuild_area_home_point()
RETURNS integer
LANGUAGE plpgsql
AS $$
DECLARE
    built integer;
BEGIN
    DELETE FROM area_home_point;
    INSERT INTO area_home_point (geography_id, location, homes)
    SELECT m.geography_id,
           CASE WHEN ST_Contains(g.geometry, m.pt) THEN m.pt ELSE ST_ClosestPoint(g.geometry, m.pt) END, m.homes
    FROM (SELECT p.geography_id, ST_SetSRID(ST_MakePoint(avg(ST_X(p.location)), avg(ST_Y(p.location))), 4326) AS pt,
                 count(*)::integer AS homes
          FROM property p
          WHERE p.geography_id IS NOT NULL AND p.location IS NOT NULL
          GROUP BY p.geography_id
          HAVING count(*) >= 10) m  -- HOME_POINT_MIN: a mean of fewer homes would sit near one of them
    JOIN area_geography g ON g.id = m.geography_id AND g.kind = 'lsoa';
    GET DIAGNOSTICS built = ROW_COUNT;
    RETURN built;
END;
$$;

SELECT public.rebuild_area_home_point();

-- The distinctive words of a surgery's name: lower case, without the words every surgery shares, apostrophes
-- and a final s dropped (ST PAUL'S, St Pauls and ST.PAULS are one name).
CREATE OR REPLACE FUNCTION public.gp_name_words(name text)
RETURNS text[]
LANGUAGE sql
IMMUTABLE
AS $$
    SELECT coalesce(array_agg(DISTINCT regexp_replace(word, '^(.{3,})s$', '\1')
                              ORDER BY regexp_replace(word, '^(.{3,})s$', '\1')), '{}'::text[])
    FROM regexp_split_to_table(regexp_replace(lower(coalesce(name, '')), '[''’]', '', 'g'), '[^a-z0-9]+') AS word
    WHERE length(word) > 1 AND word <> ALL (ARRAY[
        'the', 'and', 'of', 'at', 'st', 'dr', 'drs', 'doctor', 'doctors', 'surgery', 'surgeries', 'medical', 'centre',
        'center', 'practice', 'health', 'healthcare', 'group', 'partnership', 'partners', 'clinic', 'gp', 'gps',
        'family', 'nhs', 'branch', 'site', 'primary', 'care', 'mc', 'hc', 'services', 'service'])
$$;

CREATE TABLE IF NOT EXISTS nhs_gp_site (
    code text PRIMARY KEY,                      -- ODS code: K84028 (a practice) or K84028001 (a branch)
    name text NOT NULL,
    role text NOT NULL CHECK (role IN ('practice', 'branch')),
    status text NOT NULL CHECK (status IN ('active', 'inactive')),
    postcode text NOT NULL,
    location geometry(Point, 4326) NOT NULL,    -- the postcode's centre
    last_change date,
    words text[] GENERATED ALWAYS AS (public.gp_name_words(name)) STORED,
    -- a vaccination or out-of-hours site named after its practice: its closing closes no surgery
    service boolean GENERATED ALWAYS AS (lower(name) ~ '(covid|\mvaccin|extended access|out of hours|\mpcn\M|\mhub\M)') STORED,
    source_release_id text NOT NULL REFERENCES source_release(id)
);
CREATE INDEX IF NOT EXISTS nhs_gp_site_location_idx ON nhs_gp_site USING gist (location);
CREATE INDEX IF NOT EXISTS nhs_gp_site_postcode_idx ON nhs_gp_site (postcode) WHERE status = 'active';

CREATE TABLE IF NOT EXISTS place_closed (
    place_id text PRIMARY KEY,                  -- the unified place id: osm:w955813334
    reason text NOT NULL CHECK (reason IN ('nhs-ods-inactive')),
    ods_code text,
    ods_name text
);

CREATE OR REPLACE FUNCTION public.rebuild_place_closed()
RETURNS integer
LANGUAGE plpgsql
AS $$
DECLARE
    closed integer;
BEGIN
    DELETE FROM place_closed WHERE reason = 'nhs-ods-inactive';
    WITH gp AS (
        SELECT p.id AS place_id, gp_name_words(p.name) AS words, p.location FROM place p WHERE p.category = 'doctors'
        UNION
        SELECT 'osm:' || a.id, gp_name_words(a.name), a.location FROM place_amenity a WHERE a.kind = 'gp'
    ), named AS (
        SELECT * FROM gp WHERE cardinality(words) > 0
    )
    INSERT INTO place_closed (place_id, reason, ods_code, ods_name)
    SELECT DISTINCT ON (n.place_id) n.place_id, 'nhs-ods-inactive', s.code, s.name
    FROM named n
    JOIN nhs_gp_site s ON s.status = 'inactive' AND NOT s.service AND cardinality(s.words) > 0
         AND (n.words <@ s.words OR s.words <@ n.words)
         AND s.location && ST_Expand(n.location, 0.02)
         AND ST_DWithin(s.location::geography, n.location::geography, 1000)
         -- an active practice at the closed site's own postcode: the building still has a GP (ST PAULS SURGERY,
         -- a closed branch at its open practice's address; Bulbanks, now another practice's branch)
         AND NOT EXISTS (SELECT 1 FROM nhs_gp_site o WHERE o.status = 'active' AND o.postcode = s.postcode)
    WHERE NOT EXISTS (
            SELECT 1 FROM nhs_gp_site a
            WHERE a.status = 'active' AND cardinality(a.words) > 0 AND (n.words <@ a.words OR a.words <@ n.words)
              AND a.location && ST_Expand(n.location, 0.02)
              AND ST_DWithin(a.location::geography, n.location::geography, 1000))
      AND NOT EXISTS (
            SELECT 1 FROM nhs_gp_site a
            WHERE a.status = 'active' AND a.location && ST_Expand(n.location, 0.01)
              AND ST_DWithin(a.location::geography, n.location::geography, 100))
    ORDER BY n.place_id, ST_Distance(s.location::geography, n.location::geography);
    GET DIAGNOSTICS closed = ROW_COUNT;
    RETURN closed;
END;
$$;
