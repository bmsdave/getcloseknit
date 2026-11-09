#!/bin/sh
# One England reach tile, end to end (docs/reach-map.md section 15). Resumable: a band or mode whose rows exist is
# skipped. Needs osmium, python3, Docker with area-explorer-r5:1.1.7, and for street modes the England OSRM servers.
#
#   deploy/routing/r5/england_run.sh transit NAME LAD...   # crop, trim feeds, R5 every band, pack, clean up
#   STREET=walk deploy/routing/r5/england_run.sh street NAME LAD...  # walk, cycle (60 km tile), car (150 km tile)
#
# Inputs (override with env): E (work dir), OSM (routing-only England pbf, osmium tags-filter), RAIL, BODS, DFT, COUNTIES,
# and CAR, BIKE, FOOT (OSRM URLs).
set -eu
kind=$1; name=$2; shift 2
R=$(cd "$(dirname "$0")/.." && pwd)
E=${E:-$HOME/data/aework/reach/england}
OSM=${OSM:-$E/osm/england-routing.osm.pbf}
RAIL=${RAIL:-$HOME/data/aework/reach/feeds/rail/gtfs-national-rail-only.zip}
BODS=${BODS:-$HOME/data/bods/itm_england_gtfs-2026-10-30.zip}
DFT=${DFT:-$HOME/data/aework/reach/dft/cgn0503.ods}
COUNTIES=${COUNTIES:-$HOME/data/boundaries/WD26_LAD26_CTYUA26_RGN26_CTRY26_UK_LU.csv}
BANDS=${BANDS:-"weekday-am weekday-day weekday-pm late-evening saturday"}
R5_MEMORY=${R5_MEMORY:-12G}  # e12000004-02 (1,311 origins, 18,009 destinations) ran out at 12G on 2026-11-09
field() { python3 -c "import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])" "$1" "$2"; }

if [ "$kind" = street ]; then
  for buffer in 60 150; do
    tile=$E/tiles/$name; [ "$buffer" = 150 ] && tile=$E/tiles/$name-car
    [ -f "$tile/tile.json" ] || python3 "$R/r5/reach_tiles.py" "$E/points-lsoa.csv" "$tile" --name "$(basename "$tile")" --lads "$@" --buffer-km $buffer
  done
  urls="--car ${CAR:-http://127.0.0.1:15011} --bike ${BIKE:-http://127.0.0.1:15012} --foot ${FOOT:-http://127.0.0.1:15013}"
  for mode in ${STREET:-walk cycle car}; do
    tile=$E/tiles/$name; [ "$mode" = car ] && tile=$E/tiles/$name-car
    [ -f "$tile/packed/$mode/any.rows" ] && continue
    # shellcheck disable=SC2086
    python3 "$R/reach_street.py" --tile "$tile" --points "$E/points-lsoa.csv" --ods "$DFT" --counties "$COUNTIES" $urls --modes "$mode" \
      >> "$tile/street.log" 2>&1
  done
  echo "$name street done"
  exit 0
fi

tile=$E/tiles/$name
[ -f "$tile/tile.json" ] || python3 "$R/r5/reach_tiles.py" "$E/points-lsoa.csv" "$tile" --name "$name" --lads "$@" --buffer-km 60
todo=""
for band in $BANDS; do [ -f "$tile/packed/transit-all/$band.rows" ] || todo="$todo $band"; done
[ -n "$todo" ] || { echo "$name transit done (nothing to do)"; exit 0; }
[ -f "$tile/osm.pbf" ] || osmium extract -b "$(field "$tile/tile.json" osmiumBbox)" --strategy complete_ways "$OSM" -o "$tile/osm.pbf" 2> "$tile/osmium.log"
box=$(field "$tile/tile.json" trimBox)
[ -f "$tile/rail.zip" ] || python3 "$R/feed_trim.py" "$RAIL" "$tile/rail.zip" --source rail --box "$box" > "$tile/trim.log" 2>&1
[ -f "$tile/bods.zip" ] || python3 "$R/feed_trim.py" "$BODS" "$tile/bods.zip" --source bods-england --box "$box" >> "$tile/trim.log" 2>&1
in=/reach/england/tiles/$name
for band in $todo; do
  start=$(date +%s)
  docker run --rm --name "ck-reach-$name" -e XDG_CACHE_HOME=/reach/england/tiles/$name/cache -v "$HOME/data/aework/reach:/reach" \
    -v "$R/r5:/app:ro" area-explorer-r5:1.1.7 reach --osm "$in/osm.pbf" --gtfs "$in/rail.zip" "$in/bods.zip" \
    --origins "$in/origins.csv" --destinations "$in/destinations.csv" --weekday 2026-11-10 --saturday 2026-11-14 \
    --band "$band" --out "$in/full" --max-memory "$R5_MEMORY" > "$tile/r5-$band.log" 2>&1
  docker run --rm --entrypoint python -v "$HOME/data/aework/reach:/reach" -v "$R/r5:/app:ro" area-explorer-r5:1.1.7 \
    /app/reach_pack.py --tile "$in" --order /reach/england/points-lsoa.csv --band "$band" >> "$tile/r5-$band.log" 2>&1
  rm -rf "$tile/full/$band"
  echo "$name $band $(( $(date +%s) - start ))s"
done
rm -rf "$tile/cache" "$tile/osm.pbf" "$tile/full"
echo "$name transit done"
