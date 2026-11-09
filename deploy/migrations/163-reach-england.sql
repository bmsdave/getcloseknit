-- The England reach matrix (docs/reach-map.md section 12), beside London's dense reach_matrix and not in it: London's
-- queries read the order from reach_matrix's destinations, and an England row lists only the origins that reach it.
-- Served only behind CLOSE_KNIT_REACH_ENGLAND.

-- One England order per release: every England LSOA, ascending by byte value. Origin indices point into it.
CREATE TABLE IF NOT EXISTS reach_order (
    network_release_id text NOT NULL REFERENCES route_network_release(id),
    coverage text NOT NULL CHECK (coverage IN ('england')),
    order_hash text NOT NULL,            -- first 12 hex of sha256("\n".join(ids))
    ids text[] NOT NULL,
    PRIMARY KEY (network_release_id, coverage)
);

-- One row per loaded matrix: which tiles it holds and which origins they computed. An origin outside computed has no
-- answer yet; one inside it but not listed in a row is over 120 min or has no trip.
CREATE TABLE IF NOT EXISTS reach_sparse_band (
    network_release_id text NOT NULL,
    coverage text NOT NULL,
    mode text NOT NULL CHECK (mode IN ('transit-all', 'walk', 'cycle', 'car')),
    band text NOT NULL CHECK (band IN ('weekday-am', 'weekday-day', 'weekday-pm', 'late-evening', 'saturday', 'any')),
    matrix_version text NOT NULL,        -- first 12 hex of the sha256 over the loaded rows; changes the row's URL
    tiles text[] NOT NULL,
    computed bytea NOT NULL,             -- a bit per origin in the order, most significant bit first
    PRIMARY KEY (network_release_id, coverage, mode, band),
    FOREIGN KEY (network_release_id, coverage) REFERENCES reach_order (network_release_id, coverage),
    CHECK ((mode IN ('walk', 'cycle', 'car')) = (band = 'any'))
);

CREATE TABLE IF NOT EXISTS reach_sparse (
    network_release_id text NOT NULL,
    coverage text NOT NULL,
    mode text NOT NULL,
    band text NOT NULL,
    destination_geography_id text NOT NULL REFERENCES area_geography(id),
    origins bytea NOT NULL,              -- u16 little-endian indices into the order, strictly ascending
    p10 bytea,                           -- one byte per listed origin, 0-120 minutes, 255 over the cap; null for a
    p50 bytea NOT NULL,                  -- street mode, which has no spread: read p50
    p90 bytea,
    PRIMARY KEY (network_release_id, coverage, mode, band, destination_geography_id),
    FOREIGN KEY (network_release_id, coverage, mode, band)
        REFERENCES reach_sparse_band (network_release_id, coverage, mode, band) ON DELETE CASCADE,
    CHECK (octet_length(origins) = 2 * octet_length(p50)),
    CHECK ((mode IN ('walk', 'cycle', 'car')) = (p10 IS NULL AND p90 IS NULL)),
    CHECK (p10 IS NULL OR (octet_length(p10) = octet_length(p50) AND octet_length(p90) = octet_length(p50)))
);
