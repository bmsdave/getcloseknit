#!/usr/bin/env bash
# Compare the crawler ranges with the operators' lists (tools/crawler_ranges_check.py) and, when one changed, send the
# report through the API's notification channels (area_api.notify), so a change is seen without reading the log. A
# source that could not be read stays in the log: it says nothing about its list, and it would alert on every outage.
# Daily in the host's crontab (ship.sh installs it), from deploy/:
#   10 5 * * * cd /srv/close-knit/deploy && tools/crawler-ranges-check.sh >> /srv/backups/crawler-ranges.out 2>&1
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
report="$(python3 -I tools/crawler_ranges_check.py)"
status=$?
printf '%s\n' "$report"
if [ "$status" = 1 ]; then
    printf '%s\n' "$report" | docker compose -f docker-compose.yml -f docker-compose.prod.yml exec -T api \
        python -m area_api.notify alert crawler-ranges || echo "crawler-ranges: the alert was not delivered" >&2
fi
exit "$status"
