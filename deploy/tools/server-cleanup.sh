#!/usr/bin/env bash
# Keep the host's disk clean, then log one line of disk use:
#   tools/server-cleanup.sh <log-file> [data-dir]
# Removes Docker build cache beyond the newest $KEEP_CACHE (default 4GB), images no container uses that are older
# than a day, stopped one-off containers, the systemd journal beyond 200M, and in <data-dir> (default
# /srv/close-knit-data) every full dump (*.dump over 1 GB) but the newest $KEEP_DUMPS (default 2).
# Each run appends "<utc> before=<pct> after=<pct>" to <log-file>; deploy/preflight.sh reads it (== Disk).
# ship.sh runs it after each deploy and installs the daily crontab entry:
#   45 3 * * * cd /srv/close-knit/deploy && tools/server-cleanup.sh /srv/backups/cleanup.log
set -uo pipefail
log="${1:?usage: server-cleanup.sh <log-file> [data-dir]}"
data_dir="${2:-/srv/close-knit-data}"
used() { df --output=pcent / | tail -1 | tr -dc '0-9'; }

before="$(used)"
docker builder prune -f --max-used-space "${KEEP_CACHE:-4GB}" >/dev/null 2>&1 || true
docker image prune -af --filter until=24h >/dev/null 2>&1 || true
docker container prune -f --filter until=24h >/dev/null 2>&1 || true
sudo -n journalctl --vacuum-size=200M >/dev/null 2>&1 || true
if [ -d "$data_dir" ]; then
    find "$data_dir" -maxdepth 1 -name '*.dump' -size +1G -printf '%T@ %p\n' | sort -rn \
        | tail -n +"$(( ${KEEP_DUMPS:-2} + 1 ))" | cut -d' ' -f2- \
        | while IFS= read -r old; do echo "server-cleanup: removing old dump $old"; rm -f "$old"; done
fi
after="$(used)"
mkdir -p "$(dirname "$log")"
echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) before=$before after=$after" >> "$log"
echo "server-cleanup: disk ${before}% -> ${after}% used"
