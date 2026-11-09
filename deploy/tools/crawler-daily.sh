#!/usr/bin/env bash
# Count yesterday's bot, assistant and crawler-trap requests from the Caddy access log into crawler_daily
# (migrations 145 and 149, tools/crawler_daily.py says what is counted), then the API's counts of trap visits by
# outcome into crawler_trap_daily (migration 152, api/area_api/crawler_trap.py), and every visitor's requests, outcomes
# and response times into traffic_hourly (migration 154). Each counted day replaces that day's
# rows (one transaction per table), so a second run changes nothing. A day the log covers only in part (it keeps 30
# days), or the ban store only in part (tmpfs: a reboot empties it), never replaces one stored with more rows,
# requests or visits: it is kept as stored and named on stdout, unless --force. Run on the server from deploy/ as
# root (the log is root's), after applying 154:
#   tools/crawler-daily.sh                  yesterday (UTC)
#   tools/crawler-daily.sh --days 30        the last 30 days, all the log keeps (once, after 149)
#   tools/crawler-daily.sh 2026-10-29 ...   these days
#   tools/crawler-daily.sh --force ...      replace the days even with fewer rows or requests
# Daily in root's crontab, after midnight UTC (not installed by ship.sh):
#   25 0 * * * cd /srv/close-knit/deploy && tools/crawler-daily.sh >> /srv/backups/crawler-daily.out 2>&1
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
force=0
args=()
for arg in "$@"; do
    case "$arg" in
        --force) force=1 ;;
        *) args+=("$arg") ;;
    esac
done
rows="$(mktemp)"
trap_rows="$(mktemp)"
traffic_rows="$(mktemp)"
trap 'rm -f "$rows" "$trap_rows" "$traffic_rows"' EXIT
compose=(docker compose -f docker-compose.yml -f docker-compose.prod.yml)
python3 -I tools/crawler_daily.py --log-dir "${CLOSE_KNIT_LOG_DIR:-/var/log/close-knit}" ${args[@]+"${args[@]}"} > "$rows"
guard=(-c "WITH fresh AS (SELECT day, count(*) AS n, sum(requests) AS requests FROM crawler_load GROUP BY day), stored AS (SELECT day, count(*) AS n, sum(requests) AS requests FROM crawler_daily WHERE day IN (SELECT day FROM fresh) GROUP BY day), shrunk AS (SELECT f.day, f.n, f.requests, s.n AS stored_n, s.requests AS stored_requests FROM fresh f JOIN stored s USING (day) WHERE f.n < s.n OR f.requests < s.requests), dropped AS (DELETE FROM crawler_load WHERE day IN (SELECT day FROM shrunk)) SELECT format('crawler-daily: kept %s as stored (%s rows, %s requests; counted now %s rows, %s requests; --force replaces it)', day, stored_n, stored_requests, n, requests) FROM shrunk ORDER BY day")
trap_guard=(-c "WITH fresh AS (SELECT day, count(*) AS n, sum(visits) AS visits FROM crawler_trap_load GROUP BY day), stored AS (SELECT day, count(*) AS n, sum(visits) AS visits FROM crawler_trap_daily WHERE day IN (SELECT day FROM fresh) GROUP BY day), shrunk AS (SELECT f.day, f.n, f.visits, s.n AS stored_n, s.visits AS stored_visits FROM fresh f JOIN stored s USING (day) WHERE f.n < s.n OR f.visits < s.visits), dropped AS (DELETE FROM crawler_trap_load WHERE day IN (SELECT day FROM shrunk)) SELECT format('crawler-daily: kept trap counts of %s as stored (%s rows, %s visits; counted now %s rows, %s visits; --force replaces them)', day, stored_n, stored_visits, n, visits) FROM shrunk ORDER BY day")
traffic_guard=(-c "WITH fresh AS (SELECT (hour AT TIME ZONE 'UTC')::date AS day, count(*) AS n, sum(requests) AS requests FROM traffic_load GROUP BY 1), stored AS (SELECT (hour AT TIME ZONE 'UTC')::date AS day, count(*) AS n, sum(requests) AS requests FROM traffic_hourly WHERE (hour AT TIME ZONE 'UTC')::date IN (SELECT day FROM fresh) GROUP BY 1), shrunk AS (SELECT f.day, f.requests, s.requests AS stored_requests FROM fresh f JOIN stored s USING (day) WHERE f.requests < s.requests), dropped AS (DELETE FROM traffic_load WHERE (hour AT TIME ZONE 'UTC')::date IN (SELECT day FROM shrunk)) SELECT format('crawler-daily: kept traffic counts of %s as stored (%s requests; counted now %s; --force replaces them)', day, stored_requests, requests) FROM shrunk ORDER BY day")
[ "$force" = 1 ] && guard=() && trap_guard=() && traffic_guard=()
"${compose[@]}" exec -T database \
    psql -q -t -A -v ON_ERROR_STOP=1 --single-transaction -U close_knit -d close_knit \
    -c "CREATE TEMP TABLE crawler_load (LIKE crawler_daily) ON COMMIT DROP" \
    -c "COPY crawler_load (day, bot, kind, target, status_class, requests, bytes, forbidden, unavailable, shells) FROM STDIN WITH (FORMAT csv, HEADER true)" \
    ${guard[@]+"${guard[@]}"} \
    -c "DELETE FROM crawler_daily WHERE day IN (SELECT DISTINCT day FROM crawler_load)" \
    -c "INSERT INTO crawler_daily (day, bot, kind, target, status_class, requests, bytes, forbidden, unavailable, shells) SELECT day, bot, kind, target, status_class, requests, bytes, forbidden, unavailable, shells FROM crawler_load" < "$rows"
echo "crawler-daily: $(($(wc -l < "$rows") - 1)) rows for $(cut -d, -f1 "$rows" | tail -n +2 | sort -u | tr '\n' ' ')"
"${compose[@]}" exec -T api python -m area_api.crawler_trap counts ${args[@]+"${args[@]}"} > "$trap_rows"
"${compose[@]}" exec -T database \
    psql -q -t -A -v ON_ERROR_STOP=1 --single-transaction -U close_knit -d close_knit \
    -c "CREATE TEMP TABLE crawler_trap_load (LIKE crawler_trap_daily) ON COMMIT DROP" \
    -c "COPY crawler_trap_load (day, outcome, network, visits) FROM STDIN WITH (FORMAT csv, HEADER true)" \
    ${trap_guard[@]+"${trap_guard[@]}"} \
    -c "DELETE FROM crawler_trap_daily WHERE day IN (SELECT DISTINCT day FROM crawler_trap_load)" \
    -c "INSERT INTO crawler_trap_daily (day, outcome, network, visits) SELECT day, outcome, network, visits FROM crawler_trap_load" < "$trap_rows"
echo "crawler-daily: $(($(wc -l < "$trap_rows") - 1)) trap count rows"
python3 -I tools/crawler_daily.py --traffic --log-dir "${CLOSE_KNIT_LOG_DIR:-/var/log/close-knit}" ${args[@]+"${args[@]}"} > "$traffic_rows"
"${compose[@]}" exec -T database \
    psql -q -t -A -v ON_ERROR_STOP=1 --single-transaction -U close_knit -d close_knit \
    -c "CREATE TEMP TABLE traffic_load (LIKE traffic_hourly) ON COMMIT DROP" \
    -c "COPY traffic_load (hour, audience, section, target, requests, ok, shells, failed, refused, not_found, ms_100, ms_300, ms_1000, ms_3000, ms_10000, ms_over, cache_hits) FROM STDIN WITH (FORMAT csv, HEADER true)" \
    ${traffic_guard[@]+"${traffic_guard[@]}"} \
    -c "DELETE FROM traffic_hourly WHERE (hour AT TIME ZONE 'UTC')::date IN (SELECT DISTINCT (hour AT TIME ZONE 'UTC')::date FROM traffic_load)" \
    -c "INSERT INTO traffic_hourly (hour, audience, section, target, requests, ok, shells, failed, refused, not_found, ms_100, ms_300, ms_1000, ms_3000, ms_10000, ms_over, cache_hits) SELECT hour, audience, section, target, requests, ok, shells, failed, refused, not_found, ms_100, ms_300, ms_1000, ms_3000, ms_10000, ms_over, cache_hits FROM traffic_load" < "$traffic_rows"
echo "crawler-daily: $(($(wc -l < "$traffic_rows") - 1)) traffic rows"
