-- 148: metrics read at the level asked, not a nearby one. New functions only: no table is created or changed.
-- Safe to run again; apply with psql --single-transaction -v ON_ERROR_STOP=1.
--
--   rebuild_crime_types()
--       One metric per police.uk category, crime-<category> (crime-theft-from-the-person, ...): offences in the
--       latest 12-month window per 1,000 residents, for every LSOA, MSOA and LAD with a crime figure, plus each
--       region and England (summed offences over summed residents of the LADs with a figure, never a median of
--       LSOAs). Read from the crime metric's own rows (metric_value: rate and offences) and its breakdown
--       (metric_value_breakdown), under the crime metric's source release, so it is live in the release crime is.
--       The residents of an area are its offences x 1,000 / its rate, the denominator the crime ETL used; an area
--       with no offences falls back to area_population. An LSOA marked fallback (its crime is its MSOA's rate) reads
--       its MSOA's rate of each type. Where a force did not publish every month its LADs have no figure: the
--       references' gaps says how many LADs England and the regions leave out. Anti-social behaviour (crime-anti-social-behaviour) is an
--       incident log, never part of the crime rate, and says so. The crime metric itself gets region and England
--       rows and the same storedLevels and references keys. etl_crime_release.py calls it after every crime load.
--   rebuild_gross_yield(p_source_release_id)
--       gross-yield and gross-yield-flat per LAD: the ONS mean private rent (all homes; flats and maisonettes)
--       x 12 over the median price of standard sales in the last 12 months (all homes; flats), from borough_rent
--       and area_type_price as the active release holds them. LAD only: the level both figures exist at. Written
--       under the rent's source release (etl_rents.py calls it after rebuild_typical_rent).
--
-- Definition keys the API reads (evidence._metric_definition): storedLevels (the kinds that hold their own rows:
-- query reads a LAD's own row at level lad instead of the median of its LSOAs) and references ({period, England,
-- regions: {E12...: value}}: the England and region figures to quote beside a ranking).

CREATE OR REPLACE FUNCTION public.crime_type_slug(p_category text)
RETURNS text
LANGUAGE sql
IMMUTABLE
AS $$ SELECT trim(both '-' from regexp_replace(lower(p_category), '[^a-z0-9]+', '-', 'g')) $$;

-- Five strictly ascending stops over the values (quintile cuts, as crime_rates.legend_stops), low = green.
CREATE OR REPLACE FUNCTION public.metric_quintile_legend(p_values double precision[], p_digits integer DEFAULT 1)
RETURNS jsonb
LANGUAGE plpgsql
IMMUTABLE
AS $$
DECLARE
    colours text[] := ARRAY['#3a7d44', '#7ba05b', '#f4d35e', '#c96a3b', '#b23a48'];
    cuts double precision[];
    step double precision := power(10, -p_digits);
    stops jsonb := '[]'::jsonb;
    previous double precision := NULL;
    v double precision;
BEGIN
    SELECT ARRAY[percentile_disc(0.2) WITHIN GROUP (ORDER BY x), percentile_disc(0.4) WITHIN GROUP (ORDER BY x),
                 percentile_disc(0.6) WITHIN GROUP (ORDER BY x), percentile_disc(0.8) WITHIN GROUP (ORDER BY x),
                 max(x)]
    INTO cuts FROM unnest(p_values) AS x WHERE x IS NOT NULL;
    IF cuts IS NULL OR cuts[5] IS NULL THEN
        RETURN '[]'::jsonb;
    END IF;
    FOR i IN 1..5 LOOP
        v := round(cuts[i]::numeric, p_digits)::float8;
        IF previous IS NOT NULL AND v <= previous THEN
            v := round((previous + step)::numeric, p_digits)::float8;
        END IF;
        stops := stops || jsonb_build_array(jsonb_build_object('value', v, 'colour', colours[i],
                                                               'label', v::text || CASE WHEN i = 5 THEN '+' ELSE '' END));
        previous := v;
    END LOOP;
    RETURN stops;
END;
$$;

CREATE OR REPLACE FUNCTION public.rebuild_crime_types()
RETURNS integer
LANGUAGE plpgsql
AS $$
DECLARE
    src text;
    crime_def jsonb;
    latest date;
    month_words text;
    cat text;
    metric text;
    refs jsonb;
    n integer;
    total integer := 0;
    gaps text;
    levels jsonb := '["lsoa", "msoa", "lad", "region", "nation"]'::jsonb;
BEGIN
    SELECT source_release_id, definition INTO src, crime_def FROM metric_definition WHERE id = 'crime';
    IF src IS NULL THEN
        RAISE EXCEPTION 'no crime metric: load crime first (deploy/tools/etl_crime_release.py)';
    END IF;
    SELECT max(period) INTO latest FROM metric_value WHERE metric_id = 'crime' AND source_release_id = src;
    month_words := to_char(latest, 'FMMonth YYYY');

    -- Every LSOA, MSOA and LAD row of the latest window, with its residents (null: suppressed, no figure).
    DROP TABLE IF EXISTS crime_type_area, crime_type_count;
    CREATE TEMP TABLE crime_type_area ON COMMIT DROP AS
    SELECT v.geography_id AS id, g.kind::text AS kind, g.parent_id AS parent, g.region_id AS region, v.quality,
           v.sample_count AS offences,
           CASE WHEN v.value IS NULL THEN NULL
                WHEN v.value > 0 AND v.sample_count > 0 THEN v.sample_count * 1000.0 / v.value
                ELSE nullif(p.population, 0) END AS residents
    FROM metric_value v
    JOIN area_geography g ON g.id = v.geography_id
    LEFT JOIN area_population p ON p.geography_id = v.geography_id
    WHERE v.metric_id = 'crime' AND v.period = latest AND v.source_release_id = src
      AND g.kind IN ('lsoa', 'msoa', 'lad');

    CREATE TEMP TABLE crime_type_count ON COMMIT DROP AS
    SELECT b.geography_id AS id, b.category, b.offence_count AS n
    FROM metric_value_breakdown b
    WHERE b.metric_id = 'crime' AND b.period = latest AND b.source_release_id = src;

    -- The LADs England and the regions sum: those without a figure (their force did not publish every month) are
    -- named in the references, so a partial England never passes for all of it.
    SELECT CASE WHEN count(*) FILTER (WHERE residents IS NULL) > 0 THEN
               format('%s of %s local authorities have no figure (their police force did not publish every month): '
                      'England and their regions sum the rest', count(*) FILTER (WHERE residents IS NULL), count(*))
           END
    INTO gaps FROM crime_type_area WHERE kind = 'lad';

    -- The crime metric's own region and England rows: the LADs with a figure, summed.
    DELETE FROM metric_value v USING area_geography g
    WHERE v.metric_id = 'crime' AND g.id = v.geography_id AND g.kind IN ('region', 'nation');
    INSERT INTO metric_value (geography_id, metric_id, period, value, sample_count, quality, source_release_id)
    SELECT t.id, 'crime', latest, round((1000.0 * t.offences / t.residents)::numeric, 1)::float8, t.offences,
           'observed', src
    FROM (SELECT a.region AS id, sum(a.offences)::bigint AS offences, sum(a.residents) AS residents
          FROM crime_type_area a WHERE a.kind = 'lad' AND a.residents > 0 AND a.region IS NOT NULL GROUP BY 1
          UNION ALL
          SELECT 'uk:nation:E92000001', sum(a.offences)::bigint, sum(a.residents)
          FROM crime_type_area a WHERE a.kind = 'lad' AND a.residents > 0) t
    WHERE t.residents > 0 AND EXISTS (SELECT 1 FROM area_geography g WHERE g.id = t.id);
    SELECT jsonb_build_object('period', to_char(latest, 'YYYY-MM'), 'basis', 'offences over residents', 'gaps', gaps,
             'England', (SELECT value FROM metric_value WHERE metric_id = 'crime' AND period = latest
                           AND geography_id = 'uk:nation:E92000001'),
             'regions', coalesce((SELECT jsonb_object_agg(g.official_code, v.value) FROM metric_value v
                                  JOIN area_geography g ON g.id = v.geography_id
                                  WHERE v.metric_id = 'crime' AND v.period = latest AND g.kind = 'region'), '{}'))
    INTO refs;
    UPDATE metric_definition
    SET definition = definition || jsonb_build_object('storedLevels', levels, 'references', refs)
    WHERE id = 'crime';

    FOR cat IN SELECT DISTINCT c.category FROM crime_type_count c ORDER BY 1 LOOP
        metric := 'crime-' || crime_type_slug(cat);
        INSERT INTO metric_definition (id, carrier, unit, direction, definition, source_release_id)
        VALUES (metric, 'lsoa', 'per 1,000', 'higher-is-more', jsonb_build_object(
            'label', CASE WHEN cat = 'anti-social-behaviour' THEN 'Anti-social behaviour'
                          ELSE 'Recorded ' || lower(cat) END,
            'shortLabel', CASE WHEN cat = 'anti-social-behaviour' THEN 'Anti-social behaviour' ELSE cat END,
            'description', CASE WHEN cat = 'anti-social-behaviour'
                THEN 'Anti-social behaviour incidents police.uk logged in the 12 months to ' || month_words
                     || ', per 1,000 residents. An incident log, not recorded crime: never part of Recorded crime.'
                ELSE 'Police-recorded offences in the police.uk category "' || cat || '" in the 12 months to '
                     || month_words || ', per 1,000 residents (every police force in England). One of the '
                     || 'categories that add up to Recorded crime.' END,
            'legend', '[]'::jsonb,
            'sourceId', 'police-uk', 'sourceName', 'Police.uk open data',
            'methodologyPath', '/guide/crime', 'freshness', to_char(latest, 'YYYY-MM'),
            'category', cat, 'storedLevels', levels,
            'caveats', jsonb_build_array(
                'Rolling 12 months to ' || month_words || ', per 1,000 residents (ONS mid-2024 estimates).',
                'LSOA, MSOA and LAD rates are each area''s own offences over its own residents; region and '
                || 'England figures sum the LADs that have a figure.',
                'British Transport Police publishes on police.uk as its own force; its offences (on the railway) '
                || 'are not in these rates.',
                'An LSOA marked fallback (too few offences at police.uk''s snap points) reads its MSOA''s rate of '
                || 'each type, as its crime reads its MSOA''s rate.',
                'Percentiles compare each area with the others of its kind in its region.')
            || coalesce((SELECT jsonb_agg(c) FROM jsonb_array_elements(crime_def->'caveats') c
                         WHERE c::text LIKE '%did not publish every month%'), '[]'::jsonb)),
            src)
        ON CONFLICT (id) DO UPDATE SET carrier = EXCLUDED.carrier, unit = EXCLUDED.unit,
            direction = EXCLUDED.direction, definition = EXCLUDED.definition,
            source_release_id = EXCLUDED.source_release_id;

        DELETE FROM metric_value WHERE metric_id = metric;
        INSERT INTO metric_value (geography_id, metric_id, period, value, region_percentile, country_percentile,
                                  sample_count, quality, source_release_id)
        WITH msoa_rate AS (
            SELECT a.id, 1000.0 * coalesce(c.n, 0) / a.residents AS rate
            FROM crime_type_area a LEFT JOIN crime_type_count c ON c.id = a.id AND c.category = cat
            WHERE a.kind = 'msoa' AND a.residents > 0
        ), rates AS (
            -- A fallback LSOA's crime is its MSOA's rate, so its residents (offences x 1,000 / rate) are not its
            -- own: it reads its MSOA's rate of the type (none without one).
            SELECT a.id, a.kind, a.region, a.quality, coalesce(c.n, 0) AS n,
                   CASE WHEN a.quality = 'fallback' THEN round(m.rate::numeric, 2)::float8
                        WHEN a.residents > 0 THEN round((1000.0 * coalesce(c.n, 0) / a.residents)::numeric, 2)::float8
                   END AS rate
            FROM crime_type_area a LEFT JOIN crime_type_count c ON c.id = a.id AND c.category = cat
            LEFT JOIN msoa_rate m ON m.id = a.parent AND a.quality = 'fallback'
        ), ranked AS (
            SELECT id, round(100 * percent_rank() OVER (PARTITION BY kind, region ORDER BY rate))::smallint AS rp,
                   round(100 * percent_rank() OVER (PARTITION BY kind ORDER BY rate))::smallint AS cp
            FROM rates WHERE rate IS NOT NULL
        )
        SELECT r.id, metric, latest, r.rate, k.rp, k.cp, CASE WHEN r.rate IS NULL THEN NULL ELSE r.n END,
               CASE WHEN r.rate IS NULL THEN 'suppressed' ELSE r.quality END::metric_quality, src
        FROM rates r LEFT JOIN ranked k ON k.id = r.id;
        GET DIAGNOSTICS n = ROW_COUNT;
        total := total + n;

        -- Regions and England: the LADs with a figure, summed.
        INSERT INTO metric_value (geography_id, metric_id, period, value, sample_count, quality, source_release_id)
        SELECT t.id, metric, latest, round((1000.0 * t.offences / t.residents)::numeric, 2)::float8, t.offences,
               'observed', src
        FROM (SELECT a.region AS id, sum(coalesce(c.n, 0))::bigint AS offences, sum(a.residents) AS residents
              FROM crime_type_area a LEFT JOIN crime_type_count c ON c.id = a.id AND c.category = cat
              WHERE a.kind = 'lad' AND a.residents > 0 AND a.region IS NOT NULL GROUP BY 1
              UNION ALL
              SELECT 'uk:nation:E92000001', sum(coalesce(c.n, 0))::bigint, sum(a.residents)
              FROM crime_type_area a LEFT JOIN crime_type_count c ON c.id = a.id AND c.category = cat
              WHERE a.kind = 'lad' AND a.residents > 0) t
        WHERE t.residents > 0 AND EXISTS (SELECT 1 FROM area_geography g WHERE g.id = t.id);

        SELECT jsonb_build_object('period', to_char(latest, 'YYYY-MM'), 'basis', 'offences over residents', 'gaps', gaps,
                 'England', (SELECT value FROM metric_value WHERE metric_id = metric AND period = latest
                               AND geography_id = 'uk:nation:E92000001'),
                 'regions', coalesce((SELECT jsonb_object_agg(g.official_code, v.value) FROM metric_value v
                                      JOIN area_geography g ON g.id = v.geography_id
                                      WHERE v.metric_id = metric AND v.period = latest AND g.kind = 'region'), '{}'))
        INTO refs;
        UPDATE metric_definition d
        SET definition = d.definition || jsonb_build_object('references', refs, 'legend', metric_quintile_legend(
                (SELECT array_agg(v.value) FROM metric_value v JOIN area_geography g ON g.id = v.geography_id
                 WHERE v.metric_id = metric AND g.kind = 'lsoa' AND v.value IS NOT NULL), 1))
        WHERE d.id = metric;
    END LOOP;
    RETURN total;
END;
$$;

CREATE OR REPLACE FUNCTION public.rebuild_gross_yield(p_source_release_id text)
RETURNS integer
LANGUAGE plpgsql
AS $$
DECLARE
    rent_month date;
    price_end date;
    price_srcs jsonb;
    spec record;
    refs jsonb;
    n integer;
    total integer := 0;
BEGIN
    SELECT max(period) INTO rent_month FROM borough_rent WHERE source_release_id = p_source_release_id;
    IF rent_month IS NULL THEN
        RAISE EXCEPTION 'borough_rent holds no rows of %: load the rents first (etl_rents.py)', p_source_release_id;
    END IF;
    -- Each LAD's newest 12-month sales window among the active release's sources (London and the rest of
    -- England may come from different builds), as the area pages read it.
    DROP TABLE IF EXISTS yield_price;
    CREATE TEMP TABLE yield_price ON COMMIT DROP AS
    SELECT DISTINCT ON (t.geography_id, t.property_type) t.geography_id, t.property_type, t.sales, t.median_price,
           t.window_end, t.source_release_id
    FROM area_type_price t
    WHERE t.window_months = 12 AND t.years_back = 0 AND t.geography_id LIKE 'uk:lad:%'
      AND (NOT EXISTS (SELECT 1 FROM active_product_release)
           OR t.source_release_id IN (SELECT m.source_release_id FROM product_release_member m
                                      JOIN active_product_release a ON a.release_id = m.release_id))
    ORDER BY t.geography_id, t.property_type, t.window_end DESC, t.source_release_id;
    SELECT max(window_end), jsonb_agg(DISTINCT source_release_id) INTO price_end, price_srcs FROM yield_price;
    IF price_end IS NULL THEN
        RAISE EXCEPTION 'area_type_price holds no LAD prices: load the sales first (etl_england_prices.py)';
    END IF;

    FOR spec IN SELECT * FROM (VALUES
        ('gross-yield', 'all', '*', 'Gross rental yield', 'Gross yield', 'homes'),
        ('gross-yield-flat', 'flat or maisonette', 'F', 'Gross rental yield, flats', 'Yield (flats)',
         'flats and maisonettes')
    ) AS s(metric, bedrooms, ptype, label, short, homes) LOOP
        INSERT INTO metric_definition (id, carrier, unit, direction, definition, source_release_id)
        VALUES (spec.metric, 'lad', '%', 'higher-is-more', jsonb_build_object(
            'label', spec.label, 'shortLabel', spec.short,
            'description', 'The local authority''s mean monthly private rent for ' || spec.homes || ' x 12, as a '
                || 'share of the median price of standard sales of ' || spec.homes || ' in the latest 12 months loaded '
                || '(to ' || to_char(price_end, 'FMMonth YYYY') || ') (ONS Price Index of Private Rents, '
                || to_char(rent_month, 'FMMonth YYYY') || '; HM Land Registry Price Paid). Before costs, voids and '
                || 'tax: a ballpark for the area, never a home''s return.',
            'legend', '[]'::jsonb,
            'sourceId', 'ons-pipr-hmlr', 'sourceName', 'ONS Price Index of Private Rents; HM Land Registry Price Paid',
            'methodologyPath', '/guide/home-cost', 'freshness', to_char(rent_month, 'YYYY-MM'),
            'storedLevels', '["lad"]'::jsonb, 'priceSources', price_srcs,
            'caveats', jsonb_build_array(
                'Local-authority level only: rents are published for local authorities, so every neighbourhood '
                || 'reads its authority''s yield.',
                'Rent is the mean of new and existing tenancies, not today''s asking rents; price is the median of '
                || 'standard sales (Price Paid category A) in 12 months, at least 20 of them.',
                'Gross: before letting fees, voids, repairs, service charges, mortgage and tax.',
                'Rents: Office for National Statistics, Price Index of Private Rents. Prices: HM Land Registry Price '
                || 'Paid Data. Both licensed under the Open Government Licence v3.0.')),
            p_source_release_id)
        ON CONFLICT (id) DO UPDATE SET carrier = EXCLUDED.carrier, unit = EXCLUDED.unit,
            direction = EXCLUDED.direction, definition = EXCLUDED.definition,
            source_release_id = EXCLUDED.source_release_id;

        DELETE FROM metric_value WHERE metric_id = spec.metric;
        INSERT INTO metric_value (geography_id, metric_id, period, value, region_percentile, country_percentile,
                                  sample_count, quality, source_release_id)
        WITH yields AS (
            SELECT g.id, g.region_id AS region, t.sales,
                   CASE WHEN t.sales >= 20 AND t.median_price > 0 AND r.monthly_rent > 0
                        THEN round((100.0 * r.monthly_rent * 12 / t.median_price)::numeric, 2)::float8 END AS yield
            FROM area_geography g
            JOIN borough_rent r ON r.area_code = g.official_code AND r.bedrooms = spec.bedrooms
                 AND r.period = rent_month AND r.source_release_id = p_source_release_id
            LEFT JOIN yield_price t ON t.geography_id = g.id AND t.property_type = spec.ptype
            WHERE g.kind = 'lad'
        ), ranked AS (
            SELECT id, round(100 * percent_rank() OVER (PARTITION BY region ORDER BY yield))::smallint AS rp,
                   round(100 * percent_rank() OVER (ORDER BY yield))::smallint AS cp
            FROM yields WHERE yield IS NOT NULL
        )
        SELECT y.id, spec.metric, rent_month, y.yield, k.rp, k.cp, y.sales,
               CASE WHEN y.yield IS NULL THEN 'suppressed' ELSE 'observed' END::metric_quality, p_source_release_id
        FROM yields y LEFT JOIN ranked k ON k.id = y.id;
        GET DIAGNOSTICS n = ROW_COUNT;
        total := total + n;

        SELECT jsonb_build_object('period', to_char(rent_month, 'YYYY-MM'), 'basis', 'median of local authorities',
                 'England', (SELECT round((percentile_cont(0.5) WITHIN GROUP (ORDER BY value))::numeric, 2)::float8
                             FROM metric_value WHERE metric_id = spec.metric AND value IS NOT NULL),
                 'regions', coalesce((SELECT jsonb_object_agg(code, value) FROM (
                     SELECT r.official_code AS code,
                            round((percentile_cont(0.5) WITHIN GROUP (ORDER BY v.value))::numeric, 2)::float8 AS value
                     FROM metric_value v JOIN area_geography g ON g.id = v.geography_id
                     JOIN area_geography r ON r.id = g.region_id
                     WHERE v.metric_id = spec.metric AND v.value IS NOT NULL GROUP BY 1) x), '{}'))
        INTO refs;
        UPDATE metric_definition d
        SET definition = d.definition || jsonb_build_object('references', refs, 'legend', metric_quintile_legend(
                (SELECT array_agg(v.value) FROM metric_value v WHERE v.metric_id = spec.metric AND v.value IS NOT NULL),
                1))
        WHERE d.id = spec.metric;
    END LOOP;
    RETURN total;
END;
$$;
