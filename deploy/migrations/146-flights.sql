-- 146: direct flights from English airports (docs/flights-2026-10/plan.md), loaded by deploy/tools/etl_flights.py.
-- My match's "Flights to" place reads them: the English airports with a direct route to a destination, the
-- ground leg routed to each airport, the flight time from the great-circle distance. Passenger counts stay here
-- (the route thresholds); the API serves only whether a route counts, its months and its flags.
-- Safe to run again; apply with psql --single-transaction -v ON_ERROR_STOP=1.
--
--   airport               OurAirports (public domain): English airports and every airport a route reaches.
--   airport_route         one row per English airport and destination that counts as direct over the release's
--                         12-month window: at least 3 months with >= 1,200 passengers (both directions).
--                         months_flown is a calendar-month mask (bit 0 = January ... bit 11 = December) of the
--                         months that counted; seasonal = under 10 of them; maybe_ended = none of the window's
--                         last 3 months after at least 7 of its first 9. pax_scheduled/charter are null where the
--                         source has no split (Eurostat). source: 'caa' (UK CAA Table 12.1, served only with
--                         CLOSE_KNIT_FLIGHTS_CAA) or 'eurostat' (avia_par_*, CC BY 4.0).
--   airport_route_active  the release each source serves (one row per source, swapped by the loader).

CREATE TABLE IF NOT EXISTS airport (
    iata char(3) PRIMARY KEY CHECK (iata ~ '^[A-Z0-9]{3}$'),
    icao text,
    name text NOT NULL,
    municipality text,
    iso_country char(2) NOT NULL,
    country_name text,
    iso_region text,
    latitude double precision NOT NULL CHECK (latitude BETWEEN -90 AND 90),
    longitude double precision NOT NULL CHECK (longitude BETWEEN -180 AND 180),
    ourairports_id bigint,
    source_release_id text NOT NULL REFERENCES source_release(id)
);
CREATE INDEX IF NOT EXISTS airport_icao_idx ON airport (icao);

CREATE TABLE IF NOT EXISTS airport_route (
    source_release_id text NOT NULL REFERENCES source_release(id) ON DELETE CASCADE,
    uk_iata char(3) NOT NULL REFERENCES airport(iata),
    foreign_iata char(3) NOT NULL REFERENCES airport(iata),
    period_start date NOT NULL,
    period_end date NOT NULL CHECK (period_end >= period_start),
    pax_12m integer NOT NULL CHECK (pax_12m >= 0),
    pax_scheduled_12m integer CHECK (pax_scheduled_12m >= 0),
    pax_charter_12m integer CHECK (pax_charter_12m >= 0),
    months_flown smallint NOT NULL CHECK (months_flown BETWEEN 1 AND 4095),
    seasonal boolean NOT NULL,
    maybe_ended boolean NOT NULL DEFAULT false,
    source text NOT NULL CHECK (source IN ('caa', 'eurostat')),
    PRIMARY KEY (source_release_id, uk_iata, foreign_iata)
);
CREATE INDEX IF NOT EXISTS airport_route_foreign_idx ON airport_route (foreign_iata);

CREATE TABLE IF NOT EXISTS airport_route_active (
    source text PRIMARY KEY CHECK (source IN ('caa', 'eurostat')),
    source_release_id text NOT NULL REFERENCES source_release(id),
    loaded_at timestamptz NOT NULL DEFAULT now()
);
