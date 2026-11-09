-- 153: HM Land Registry's own 12-month change in borough_hpi, and the price-change layers on the unrounded index.
--
-- The full file rounds its index to one decimal, so a change computed from it can miss HMLR's published figure
-- (Kensington and Chelsea over a year: 94.7 -> 81.7 reads -13.7, HMLR publishes -13.8). change_12m is the file's
-- 12m%Change for the row's type (etl_uk_hpi.py); area_api.uk_hpi reads it for the 1-year change. The average price
-- is the unrounded index times a fixed base price, so the 5- and 10-year layers below divide average prices.
-- An existing database keeps change_12m empty until etl_uk_hpi.py load runs again. Safe to run again.

ALTER TABLE borough_hpi ADD COLUMN IF NOT EXISTS change_12m real;

-- The live definition (080 as rewritten by 103 and 121), with average prices in place of the rounded index.
CREATE OR REPLACE FUNCTION public.rebuild_hpi_layers(p_source_release_id text)
RETURNS integer
LANGUAGE plpgsql
AS $$
DECLARE
    latest date;
    written integer;
BEGIN
    SELECT max(month) INTO latest FROM borough_hpi WHERE property_type = 'all';
    DELETE FROM metric_value WHERE metric_id IN ('hpi-change-5y', 'hpi-change-10y');
    IF latest IS NULL THEN
        RETURN 0;
    END IF;
    INSERT INTO metric_definition (id, carrier, unit, direction, definition, source_release_id)
    SELECT k.metric_id, 'lsoa', '%', 'neutral', jsonb_build_object(
               'label', 'Price change over ' || k.years || ' years',
               'shortLabel', 'Price change ' || k.years || 'y',
               'description', 'Change in the borough''s official house price index (all homes) over ' || k.years
                   || ' years to ' || to_char(latest, 'Mon YYYY') || ' (HM Land Registry UK HPI). Borough-wide.',
               'sourceId', 'hmlr-uk-hpi', 'sourceName', 'HM Land Registry UK House Price Index',
               'methodologyPath', '/guide/local-market', 'freshness', to_char(latest, 'YYYY-MM'),
               'legend', jsonb_build_array(
                   jsonb_build_object('value', k.step * -1, 'colour', '#b2182b', 'label', (k.step * -1) || '%'),
                   jsonb_build_object('value', 0, 'colour', '#f4a582', 'label', '0%'),
                   jsonb_build_object('value', k.step, 'colour', '#d1e5f0', 'label', '+' || k.step || '%'),
                   jsonb_build_object('value', k.step * 2, 'colour', '#67a9cf', 'label', '+' || k.step * 2 || '%'),
                   jsonb_build_object('value', k.step * 4, 'colour', '#2166ac', 'label', '+' || k.step * 4 || '%+')),
               'caveats', jsonb_build_array(
                   'Borough-wide: every neighbourhood in a borough shows the same figure.',
                   'The official mix-adjusted index, not our own £/m², which stays the local figure.',
                   'The latest months are first estimates and are revised as more sales are registered.',
                   'Contains HM Land Registry data © Crown copyright and database right. Licensed under the Open Government Licence v3.0.')),
           p_source_release_id
    FROM (VALUES ('hpi-change-5y', 5, 5), ('hpi-change-10y', 10, 10)) k(metric_id, years, step)
    ON CONFLICT (id) DO UPDATE SET definition = EXCLUDED.definition, unit = EXCLUDED.unit,
        direction = EXCLUDED.direction, carrier = EXCLUDED.carrier, source_release_id = EXCLUDED.source_release_id;
    INSERT INTO metric_value (geography_id, metric_id, period, value, region_percentile,
        country_percentile, sample_count, quality, source_release_id)
    WITH changes AS (
        SELECT 'uk:lad:' || cur.borough AS borough_id, k.metric_id,
               round((100 * (cur.average_price::double precision / past.average_price - 1))::numeric, 1)::double precision AS value
        FROM (VALUES ('hpi-change-5y', 5), ('hpi-change-10y', 10)) k(metric_id, years)
        JOIN borough_hpi cur ON cur.month = latest AND cur.property_type = 'all' AND cur.borough ~ '^E0[6-9]'
        JOIN borough_hpi past ON past.borough = cur.borough AND past.property_type = 'all'
         AND past.month = (latest - make_interval(years => k.years))::date
    ), ranked AS (
        SELECT *, round(100 * percent_rank() OVER (PARTITION BY metric_id, area_rank_region(borough_id) ORDER BY value))::smallint AS pct
        FROM changes
    ), geo AS (
        SELECT g.id, g.kind,
               CASE g.kind WHEN 'lad' THEN g.id WHEN 'msoa' THEN g.parent_id ELSE m.parent_id END AS borough_id
        FROM area_geography g LEFT JOIN area_geography m ON m.id = g.parent_id
    )
    SELECT geo.id, r.metric_id, latest, r.value, r.pct, NULL, NULL,
           CASE WHEN geo.kind = 'lad' THEN 'observed' ELSE 'fallback' END::metric_quality, p_source_release_id
    FROM ranked r JOIN geo ON geo.borough_id = r.borough_id;
    GET DIAGNOSTICS written = ROW_COUNT;
    RETURN written;
END;
$$;
