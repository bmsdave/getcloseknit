-- 157: find a home by its own address text. Safe to run again; apply with psql --single-transaction -v ON_ERROR_STOP=1.
--
-- evidence:property-search matches the text of address and of property. address has its trigram index (010), property
-- had none, so a search without a postcode read every London home: ~10 s, the slowest get_home_prices answers. ~75 MB, ~25 s.
--
-- Only the data release writes to property, and a plain CREATE INDEX blocks writes, never reads. Against a database
-- taking a release at the time, build it first with CREATE INDEX CONCURRENTLY outside this runner's transaction.
CREATE INDEX IF NOT EXISTS property_address_trgm_idx ON property USING gin (address gin_trgm_ops);
