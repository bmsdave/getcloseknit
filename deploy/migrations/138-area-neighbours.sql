-- 138: neighbouring local authorities in the same region, the pairs behind the "<area> vs <area>" pages
-- (api/area_api/area_pairs.py, GET /api/v1/area-pairs). Safe to run again; apply with
-- psql --single-transaction -v ON_ERROR_STOP=1.
--
-- area_neighbour(a, b)       one row per pair, a < b, both LADs of the same region, when
--                            - their boundaries share a line (a corner point alone is not a border), or
--                            - they face each other across water: under 500 m apart, and the shortest line between
--                              them crosses no other LAD's interior (boundaries stop at the riverbank, so Lambeth
--                              and Westminster never touch across the Thames).
-- rebuild_area_neighbours()  fills it from area_geography (about 16 s for England's 296 LADs); its rows are
--                            immutable, so this runs once here and again only after new LADs are loaded.

CREATE TABLE IF NOT EXISTS area_neighbour (
    a text NOT NULL REFERENCES area_geography(id),
    b text NOT NULL REFERENCES area_geography(id),
    region_id text NOT NULL REFERENCES area_geography(id),
    across_water boolean NOT NULL,
    PRIMARY KEY (a, b),
    CHECK (a < b)
);

CREATE OR REPLACE FUNCTION rebuild_area_neighbours() RETURNS integer
LANGUAGE plpgsql AS $$
DECLARE
    written integer;
BEGIN
    DELETE FROM area_neighbour;
    INSERT INTO area_neighbour (a, b, region_id, across_water)
    WITH lad AS MATERIALIZED (
        SELECT id, region_id, geometry AS g, ST_SimplifyPreserveTopology(geometry, 0.0002) AS s
        FROM area_geography WHERE kind = 'lad' AND region_id IS NOT NULL),
    near AS MATERIALIZED (
        -- 0.0075 degrees: at least 500 m at England's latitudes, the candidates for either rule.
        SELECT x.id AS a, y.id AS b, x.region_id, ST_Intersects(x.g, y.g) AS touching,
               CASE WHEN ST_Intersects(x.g, y.g) THEN ST_Relate(x.g, y.g, 'FF*F0****') END AS corner_only,
               ST_ShortestLine(x.s, y.s) AS line
        FROM lad x JOIN lad y ON x.id < y.id AND y.region_id = x.region_id AND ST_DWithin(x.s, y.s, 0.0075))
    SELECT a, b, region_id, NOT touching FROM near
    WHERE CASE WHEN touching THEN NOT corner_only
        ELSE ST_Length(line::geography) <= 500 AND NOT EXISTS (
            SELECT 1 FROM area_geography o
            WHERE o.kind = 'lad' AND o.id <> near.a AND o.id <> near.b
              AND o.geometry && near.line AND ST_Relate(o.geometry, near.line, 'T********')) END;
    GET DIAGNOSTICS written = ROW_COUNT;
    RETURN written;
END;
$$;

SELECT rebuild_area_neighbours();
