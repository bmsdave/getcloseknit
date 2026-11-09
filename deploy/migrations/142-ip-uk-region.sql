-- 142: the UK region of an IP address range, from DB-IP "IP to City Lite" (CC BY 4.0), loaded by
-- deploy/tools/ip-country.sh: an English range by the region (uk:region:*) its city point falls in or is nearest
-- to, else Scotland, Wales or Northern Ireland as DB-IP names them. area_api.usage keeps only the region's name
-- in product_event.props.region, for a GB page view while CLOSE_KNIT_VISITOR_COUNTRY is on; never the address,
-- city or point. Safe to run again; apply with psql --single-transaction -v ON_ERROR_STOP=1.

CREATE TABLE IF NOT EXISTS ip_uk_region (
    first_ip inet PRIMARY KEY,
    last_ip inet NOT NULL,
    region text NOT NULL CHECK (char_length(region) BETWEEN 2 AND 40)
);
