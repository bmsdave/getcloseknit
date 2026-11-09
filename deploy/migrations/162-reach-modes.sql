-- The reach matrix per way of travelling (docs/reach-map.md section 11). transit is the TfL-only matrix; transit-all adds
-- National Rail, the real Overground and Elizabeth line, and BODS buses, coaches and ferries, and is served only behind
-- CLOSE_KNIT_REACH_ALL_TRANSPORT. walk, cycle and car do not vary by band, so they hold one row set under the band any.
ALTER TABLE reach_matrix ADD COLUMN IF NOT EXISTS mode text NOT NULL DEFAULT 'transit'
    CHECK (mode IN ('transit', 'transit-all', 'walk', 'cycle', 'car'));
ALTER TABLE reach_matrix DROP CONSTRAINT IF EXISTS reach_matrix_band_check;
ALTER TABLE reach_matrix ADD CONSTRAINT reach_matrix_band_check
    CHECK (band IN ('weekday-am', 'weekday-day', 'weekday-pm', 'late-evening', 'saturday', 'any'));
ALTER TABLE reach_matrix DROP CONSTRAINT IF EXISTS reach_matrix_mode_band_check;
ALTER TABLE reach_matrix ADD CONSTRAINT reach_matrix_mode_band_check
    CHECK ((mode IN ('walk', 'cycle', 'car')) = (band = 'any'));
ALTER TABLE reach_matrix DROP CONSTRAINT reach_matrix_pkey;
ALTER TABLE reach_matrix ADD PRIMARY KEY (network_release_id, mode, band, destination_geography_id);
