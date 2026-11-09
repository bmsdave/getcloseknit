#!/usr/bin/env bash
# Tell search engines about the site's pages every day (tools/indexnow.py). A send holds 100,000 URLs and a release
# happens about monthly, so without this the 1.7 million pages in the sitemaps would take over a year to go once.
# Daily in the host's crontab (ship.sh installs it), from deploy/:
#   20 5 * * * cd /srv/close-knit/deploy && tools/indexnow.sh >> /srv/backups/indexnow.out 2>&1
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
value() { grep "^$1=" .env | cut -d= -f2- | tr -d "\"'"; }
CLOSE_KNIT_INDEXNOW_KEY="$(value CLOSE_KNIT_INDEXNOW_KEY)" CLOSE_KNIT_PUBLIC_URL="$(value CLOSE_KNIT_PUBLIC_URL)" \
    python3 -I tools/indexnow.py
