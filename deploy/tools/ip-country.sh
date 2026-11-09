#!/usr/bin/env bash
# Load DB-IP (CC BY 4.0, https://db-ip.com) into the tables area_api.usage reads a page view's place from while
# CLOSE_KNIT_VISITOR_COUNTRY is on: "IP to Country Lite" into ip_country (migration 141) and the GB rows of
# "IP to City Lite" into ip_uk_region (142), each English range by the region (uk:region:*) its city point falls
# in or is nearest to, else Scotland, Wales or Northern Ireland as DB-IP names them; the city and point are dropped.
# This month's files, else last month's; each table keeps its old ranges until the new ones are in (one
# transaction each). Idempotent; run on the server after applying 141 and 142. ship.sh keeps a monthly crontab
# entry (the 3rd, 04:20).
#   tools/ip-country.sh [-f docker-compose.prod.yml]
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
overlay="${2:-docker-compose.prod.yml}"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
psql() {
    docker compose -f docker-compose.yml -f "$overlay" exec -T database \
        psql -q -v ON_ERROR_STOP=1 --single-transaction -U close_knit -d close_knit "$@"
}
fetch() { # name -> $work/<name>.csv.gz, this month's or last month's
    local month
    for month in "$(date -u +%Y-%m)" "$(date -u -d '-1 month' +%Y-%m 2>/dev/null || date -u -v-1m +%Y-%m)"; do
        curl -fsS -o "$work/$1.csv.gz" "https://download.db-ip.com/free/dbip-$1-lite-$month.csv.gz" \
            && { echo "$month"; return; }
    done
    echo "ip-country: no DB-IP $1 file for this or last month" >&2
    exit 1
}

month="$(fetch country)"
gunzip -c "$work/country.csv.gz" | psql \
    -c "CREATE TEMP TABLE ip_country_load (first_ip inet, last_ip inet, country text) ON COMMIT DROP" \
    -c "COPY ip_country_load FROM STDIN WITH (FORMAT csv)" \
    -c "DO \$\$ BEGIN IF (SELECT count(*) FROM ip_country_load) < 100000 THEN
            RAISE EXCEPTION 'ip-country: too few country ranges, the old ones are kept'; END IF; END \$\$" \
    -c "DELETE FROM ip_country" \
    -c "INSERT INTO ip_country SELECT first_ip, last_ip, country FROM ip_country_load"
echo "ip-country: loaded DB-IP country $month ($(gunzip -c "$work/country.csv.gz" | wc -l | tr -d ' ') ranges)"

month="$(fetch city)"
# GB rows only (the country is the 4th field; a quoted name only comes after it).
gunzip -c "$work/city.csv.gz" | grep -E '^[^,]*,[^,]*,[A-Z]{2},GB,' | psql \
    -c "CREATE TEMP TABLE ip_city_load (first_ip inet, last_ip inet, continent text, country text, stateprov text,
            city text, lat float8, lon float8) ON COMMIT DROP" \
    -c "COPY ip_city_load FROM STDIN WITH (FORMAT csv)" \
    -c "DO \$\$ BEGIN IF (SELECT count(*) FROM ip_city_load) < 100000 THEN
            RAISE EXCEPTION 'ip-country: too few GB city ranges, the old regions are kept'; END IF; END \$\$" \
    -c "CREATE TEMP TABLE ip_point_region ON COMMIT DROP AS
        SELECT p.lat, p.lon, (SELECT g.name FROM area_geography g WHERE g.kind = 'region'
                              ORDER BY g.geometry <-> ST_SetSRID(ST_MakePoint(p.lon, p.lat), 4326) LIMIT 1) AS region
        FROM (SELECT DISTINCT lat, lon FROM ip_city_load WHERE stateprov = 'England') p" \
    -c "DELETE FROM ip_uk_region" \
    -c "INSERT INTO ip_uk_region
        SELECT first_ip, last_ip, region FROM (
            SELECT c.first_ip, c.last_ip, CASE WHEN c.stateprov = 'England' THEN r.region
                WHEN c.stateprov IN ('Scotland', 'Wales', 'Northern Ireland') THEN c.stateprov END AS region
            FROM ip_city_load c LEFT JOIN ip_point_region r USING (lat, lon)) placed
        WHERE region IS NOT NULL"
echo "ip-country: loaded DB-IP city $month (GB ranges placed in UK regions)"
