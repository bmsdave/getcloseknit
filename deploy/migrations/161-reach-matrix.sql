-- The reach map's LSOA x LSOA transit minutes (docs/reach-map.md): one row per destination, one byte per origin.
CREATE TABLE IF NOT EXISTS reach_matrix (
    network_release_id text NOT NULL REFERENCES route_network_release(id),
    band text NOT NULL CHECK (band IN ('weekday-am', 'weekday-day', 'weekday-pm', 'late-evening', 'saturday')),
    destination_geography_id text NOT NULL REFERENCES area_geography(id),
    matrix_version text NOT NULL,        -- first 12 hex of the band file's sha256; changes the row's URL
    p10 bytea NOT NULL,                  -- by origin, in the release's order; 0-120 minutes, 255 none
    p50 bytea NOT NULL,
    p90 bytea NOT NULL,
    PRIMARY KEY (network_release_id, band, destination_geography_id),
    CHECK (octet_length(p10) = octet_length(p50) AND octet_length(p50) = octet_length(p90))
);
