-- 158: read addresses in the order a home search shows them. Safe to run again; apply with psql --single-transaction -v ON_ERROR_STOP=1.
--
-- A search for a common word ("road", "London") matches over a million homes, and evidence:property-search sorted them
-- all to show 11. With this order it reads the first addresses and stops as soon as it has them. Only the data release
-- writes to address, and a plain CREATE INDEX blocks writes, never reads. About 150 MB.
CREATE INDEX IF NOT EXISTS address_display_order_idx ON address (display_address);
