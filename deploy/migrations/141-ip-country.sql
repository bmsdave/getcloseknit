-- 141: the country of an IP address range, from DB-IP "IP to Country Lite" (CC BY 4.0), loaded by
-- deploy/tools/ip-country.sh. area_api.usage looks up a page view's country here while CLOSE_KNIT_VISITOR_COUNTRY
-- is on and keeps only the two-letter code in product_event.props.country; the address itself is never stored.
-- Safe to run again; apply with psql --single-transaction -v ON_ERROR_STOP=1.

CREATE TABLE IF NOT EXISTS ip_country (
    first_ip inet PRIMARY KEY,
    last_ip inet NOT NULL,
    country char(2) NOT NULL CHECK (country ~ '^[A-Z]{2}$')
);
