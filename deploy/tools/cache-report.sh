#!/usr/bin/env bash
# How the page cache is doing (docs/edge-cache.md): the hit rate by data group and page type from the Caddy access log
# (X-Cache is in resp_headers; warm-up runs go straight to nginx and are not in it), the disk each zone uses, and the
# versions that are live. On the server, from deploy/:
#   sudo tools/cache-report.sh           the last 24 hours
#   sudo tools/cache-report.sh 168       the last 168 hours
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
hours="${1:-24}"
dir="${CLOSE_KNIT_LOG_DIR:-/var/log/close-knit}"
compose=(docker compose -f docker-compose.yml -f docker-compose.prod.yml)
ls "$dir"/access* >/dev/null 2>&1 || { echo "cache-report: no logs in $dir" >&2; exit 1; }
# Only files written inside the window: a month of rolled logs would take minutes to read for a day's answer.
zcat -f $(find "$dir" -name 'access*' -mmin -"$((hours * 60 + 60))" -printf '%T@ %p\n' | sort -n | cut -d' ' -f2) \
    | python3 tools/cache_report.py "$hours"
echo
echo "Disk per zone (limits: pages 7 GB, data 3 GB):"
"${compose[@]}" exec -T edge-cache du -sh /var/cache/nginx/pages /var/cache/nginx/data </dev/null || echo "  edge-cache is not running"
echo
echo "Live versions:"
python3 tools/edge_versions.py show | grep -E '^data |default'
echo "routes: $(grep -c '^    "' edge-cache/route-versions.conf 2>/dev/null || echo 0) versions"
