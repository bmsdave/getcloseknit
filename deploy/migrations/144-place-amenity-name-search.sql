-- 144: search_places finds venues by name (a pool, a gym, a sports centre: repository.venues, PR #481) with
-- `name ILIKE '%…%'` on place_amenity. A trigram index serves that substring match, so the lookup on every
-- search_places call reads the index instead of scanning every named place in England. Safe to run again.
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE INDEX IF NOT EXISTS place_amenity_name_trgm_idx ON place_amenity USING gin (name gin_trgm_ops);
