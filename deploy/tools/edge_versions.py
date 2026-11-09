#!/usr/bin/env python3
"""The versions in the page cache's key, written as nginx maps beside nginx.conf (docs/edge-cache.md).

A route's version is a hash of the code that renders it, so a deploy misses only the routes it changed. A data group's
version is a counter, so a data release misses only the groups it changed. Nothing is ever deleted: an entry nothing
asks for any more ages out.

    python3 tools/edge_versions.py routes --reload     hash the running web container, write its map, reload nginx
    python3 tools/edge_versions.py routes --app web    print the hashes of a local build
    python3 tools/edge_versions.py write               write the maps from what is stored (and a first route map)
    python3 tools/edge_versions.py bump area school    a new version for these groups (or "all"), reload, re-warm them
    python3 tools/edge_versions.py sync [--dry-run]    bump what the active release changed, read from its sources
    python3 tools/edge_versions.py hidden              bump what can show a home if one was hidden or shown again
    python3 tools/edge_versions.py show                the live versions
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[1]
FOLDER = DEPLOY / "edge-cache"
ROUTE_MAP = FOLDER / "route-versions.conf"
DATA_MAP = FOLDER / "data-versions.conf"
DATA_STATE = FOLDER / "data-versions.json"
COMPOSE = ["docker", "compose", "-f", "docker-compose.yml", "-f", "docker-compose.prod.yml"]
WARM_LOG = os.environ.get("CLOSE_KNIT_WARM_LOG", "/srv/backups/warm-cache.out")

# What the web container holds that a route's hash reads. content/ is read at run time, and page traces name it.
IMAGE_PATHS = (".next/server", ".next/BUILD_ID", "content", "public")
TRACE_SKIPPED = (".map", ".nft.json")
ROUTE_FILES = ("page.js", "route.js")

# A URL's data group: the first that matches, else "other". Each tile layer has its own, as a layer's source updates alone.
GROUPS = {
    "area": r"^/(area|sector|compare|rankings)(/|$)|^/api/v1/(areas|rankings|sections)/",
    "school": r"^/schools?(/|$)|^/api/v1/schools(/|$)",
    "postcode": r"^/postcode/|^/api/v1/postcodes/",
    "property": r"^/property/|^/api/v1/(properties|addresses)/",
    "value-packs": r"^/api/v1/value-packs/",
    **{f"tile-{layer}": rf"^/api/v1/tiles/{layer}/" for layer in (
        "canopy", "collisions", "cycle-lanes", "green-streets", "planning-controls", "places", "properties", "sales",
        "street-trees")},
}
OTHER = "other"
# Which groups a source reaches, by its id after "src-". Most of them feed an area's page and a value pack, and a
# source not named here bumps everything: a page kept too long is worse than a page rendered again. "other" holds the
# home page's release, the stories' figures and /civic, so every rule reaches it.
AREA_DATA = ("area", "value-packs", OTHER)
SOURCE_GROUPS = (
    (("dfe-", "gias-", "la-admissions-", "gla-schools-", "ofsted-", "layer-good-schools"), ("school", *AREA_DATA)),
    (("hmlr-pp-", "hmlr-uk-hpi-", "ons-pipr"), ("property", "postcode", "tile-sales", *AREA_DATA)),
    (("epc-", "os-open-uprn"), ("property", "postcode", "tile-properties", *AREA_DATA)),
    (("hmlr-inspire-",), ("property", "postcode", *AREA_DATA)),
    (("osm-",), ("tile-places", "tile-green-streets", *AREA_DATA)),
    (("police-uk-", "voa-", "mhclg-", "ons-", "nhs-", "ofcom-", "layer-", "defra-noise-", "democracy-club-", "dft-cgn",
      "ea-nafra2-", "fsa-fhrs-", "future-transport-", "gla-laei", "gla-ldd-", "gla-opportunity-areas-", "historic-england-",
      "hmo-registers-", "inside-airbnb-", "nature-layers-", "ne-nature-sites-", "tfl-timetables-", "uk-parliament-"),
     AREA_DATA),
    (("dft-stats19-",), ("tile-collisions", *AREA_DATA)),
    (("planning-data-", "pld-"), ("tile-planning-controls", *AREA_DATA)),
    (("tfl-cycle-",), ("tile-cycle-lanes", *AREA_DATA)),
)
# Every group that can show a home. /privacy says a hidden home goes as soon as its link is opened, and an address sits
# in a postcode's page, a home's, an area's recent sales and two tile layers. Not warmed: objections are rare, and the
# pages come back as people ask for them.
HOME_GROUPS = ("area", "postcode", "property", "tile-properties", "tile-sales")


def group_of(uri: str) -> str:
    """The data group of a path, as the generated map decides it."""
    return next((name for name, pattern in GROUPS.items() if re.search(pattern, uri)), OTHER)


def url_pattern(route: str) -> str:
    """The URLs of an app-directory route: the path itself, or an anchored regex for a dynamic one."""
    segments = [part for part in route.split("/") if part and not re.fullmatch(r"\(.*\)|@.*", part)]
    if not any(part.startswith("[") for part in segments):
        return "/" + "/".join(segments)
    pattern = ""
    for part in segments:
        if part.startswith("[[..."):
            pattern += "(/.*)?"
        elif part.startswith("[..."):
            pattern += "/.+"
        else:
            pattern += "/[^/]+" if part.startswith("[") else "/" + re.escape(part)
    return f"~^{pattern}$"


def route_hashes(app_root: Path) -> dict[str, str]:
    """{route: hash} of every page and non-API route handler: its file, its client manifest and each server file its
    trace names. The build id sits inside some of them and differs by build, so it is taken out."""
    root = Path(app_root).resolve()
    next_dir = root / ".next"
    build_id = (next_dir / "BUILD_ID").read_text().strip().encode()
    app = next_dir / "server" / "app"
    content = root / "content"
    digests: dict[Path, bytes] = {}

    def digest_of(file: Path) -> bytes:
        if file not in digests:
            digests[file] = hashlib.sha256(file.read_bytes().replace(build_id, b"BUILD_ID")).digest()
        return digests[file]

    hashes = {}
    for name in ROUTE_FILES:
        for entry in app.rglob(name):
            route = "/" + entry.parent.relative_to(app).as_posix().removesuffix(".")
            if route == "/api" or route.startswith("/api/"):
                continue
            files = {entry}
            client = entry.with_name(f"{entry.stem}_client-reference-manifest.js")
            if client.exists():
                files.add(client)
            for traced in json.loads(Path(f"{entry}.nft.json").read_text()).get("files", []):
                file = (entry.parent / traced).resolve()
                inside = file.is_relative_to(next_dir) or file.is_relative_to(content)
                if inside and file.is_file() and not file.name.endswith(TRACE_SKIPPED) and "cache" not in file.relative_to(root).parts:
                    files.add(file)
            digest = hashlib.sha256()
            for file in sorted(files):
                digest.update(digest_of(file))
            hashes[route.rstrip("/") or "/"] = digest.hexdigest()[:12]
    return hashes


def public_hashes(app_root: Path) -> dict[str, str]:
    """{url: hash} of the files under public/: a fixed name whose bytes change must not wait out the cache."""
    public = Path(app_root) / "public"
    return {"/" + file.relative_to(public).as_posix(): hashlib.sha256(file.read_bytes()).hexdigest()[:12]
            for file in sorted(public.rglob("*")) if file.is_file()}


def nginx_map(variable: str, default: str, entries: dict[str, str]) -> str:
    """A `map` on $uri. nginx tries plain paths first, then regexes in this order: the most literal first, so
    /area/sitemap/[id] is tried before /area/[carrier]/[code]."""
    lines = sorted(entries.items(), key=lambda entry: (entry[0].startswith("~"), entry[0].count("[^/]+"), entry[0]))
    body = "".join(f'    "{key}" {value};\n' for key, value in lines)
    return f"# Written by tools/edge_versions.py.\nmap $uri ${variable} {{\n    default {default};\n{body}}}\n"


def route_map(hashes: dict[str, str], public: dict[str, str]) -> str:
    """Each route's version; anything else takes the default, a hash of all routes, so it can never outlive the code."""
    default = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()[:12]
    return nginx_map("route_version", default, {**public, **{url_pattern(route): value for route, value in hashes.items()}})


def data_map(versions: dict[str, int]) -> str:
    entries = {f"~{GROUPS[name]}": str(versions.get(name, 1)) for name in GROUPS}
    return nginx_map("data_version", str(versions.get(OTHER, 1)), entries)


def read_state() -> dict:
    return json.loads(DATA_STATE.read_text()) if DATA_STATE.exists() else {"versions": {}, "sources": []}


def write_file(path: Path, text: str) -> None:
    """Whole or not at all: nginx may read the folder at any moment."""
    temporary = path.with_suffix(".tmp")
    temporary.write_text(text)
    temporary.replace(path)


def write_state(state: dict) -> None:
    write_file(DATA_STATE, json.dumps(state, indent=1, sort_keys=True) + "\n")
    write_file(DATA_MAP, data_map(state["versions"]))


def write_maps() -> None:
    """nginx.conf includes both maps, so they must exist before it starts. The first route map keys everything alike."""
    write_state(read_state())
    if not ROUTE_MAP.exists():
        write_file(ROUTE_MAP, nginx_map("route_version", "first", {}))


def compose(*args: str, stdin: int | None = subprocess.DEVNULL) -> str:
    return subprocess.run([*COMPOSE, *args], cwd=DEPLOY, stdin=stdin, check=True, capture_output=True, text=True).stdout


def reload_nginx() -> None:
    """Checks the files first: a bad map must leave the running config serving."""
    compose("exec", "-T", "edge-cache", "sh", "-c", "nginx -t -q && nginx -s reload")


def unpack_web_image(into: str) -> Path:
    """The files of the running web container, so a map can never name a build not yet up. Read inside it: docker can
    drop the image of a running container once a rebuild has moved its tag."""
    packer = subprocess.Popen([*COMPOSE, "exec", "-T", "web", "tar", "-C", "/app", "-cf", "-", *IMAGE_PATHS], cwd=DEPLOY,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
    with tarfile.open(fileobj=packer.stdout, mode="r|") as archive:
        archive.extractall(into, filter="data")
    if packer.wait() != 0:
        raise SystemExit("edge_versions: could not read the web container")
    return Path(into)


def cmd_routes(args: argparse.Namespace) -> int:
    if args.app:
        print(json.dumps(route_hashes(args.app), indent=1, sort_keys=True))
        return 0
    with tempfile.TemporaryDirectory() as folder:
        root = unpack_web_image(folder)
        hashes, public = route_hashes(root), public_hashes(root)
    text = route_map(hashes, public)
    before = set(ROUTE_MAP.read_text().splitlines()) if ROUTE_MAP.exists() else set()
    write_file(ROUTE_MAP, text)
    if args.reload:
        reload_nginx()
    print(f"edge_versions: {len(hashes)} routes, {len(public)} public files, {len(set(text.splitlines()) - before)} versions changed")
    return 0


def groups_named(names: list[str]) -> list[str]:
    known = [*GROUPS, OTHER]
    unknown = sorted(set(names) - {*known, "all"})
    if unknown:
        raise SystemExit(f"edge_versions: unknown groups {unknown}; groups are {known} or all")
    return known if "all" in names else names


def bumped(state: dict, groups: list[str]) -> dict:
    versions = dict(state["versions"])
    for group in groups:
        versions[group] = versions.get(group, 1) + 1
    return {**state, "versions": versions}


def start_warm(groups: list[str]) -> None:
    """In the background, as it can take days: a re-warm must not hold the release that started it."""
    with open(WARM_LOG, "ab") as log:
        subprocess.Popen([sys.executable, str(DEPLOY / "tools" / "warm-cache.py"), "--groups", ",".join(groups)],
                         stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)


def apply_bump(state: dict, groups: list[str], warm: bool) -> None:
    write_state(bumped(state, groups))
    reload_nginx()
    print(f"edge_versions: bumped {', '.join(groups)}")
    if warm:
        start_warm(groups)


def cmd_bump(args: argparse.Namespace) -> int:
    apply_bump(read_state(), groups_named(args.groups), not args.no_warm)
    return 0


def groups_of_sources(sources: set[str]) -> list[str]:
    """The groups these changed sources reach, in the groups' order; every group for a source no rule names."""
    found: set[str] = set()
    for source in sources:
        name = source.removeprefix("src-")
        rule = next((groups for prefixes, groups in SOURCE_GROUPS if name.startswith(prefixes)), None)
        if rule is None:
            return [*GROUPS, OTHER]
        found.update(rule)
    return [group for group in [*GROUPS, OTHER] if group in found]


def psql(query: str) -> str:
    return compose("exec", "-T", "database", "psql", "-U", "close_knit", "-d", "close_knit", "-At", "-c", query)


def active_sources() -> set[str]:
    return set(psql("SELECT source_release_id FROM product_release_member m "
                    "JOIN active_product_release a ON a.release_id = m.release_id").split())


def hidden_homes() -> str:
    """Moves when a home is hidden or shown again, whichever way: the count alone misses one of each."""
    return psql("SELECT count(*) FILTER (WHERE status = 'active'), max(greatest(confirmed_at, revoked_at)) "
                "FROM property_objection").strip()


def cmd_sync(args: argparse.Namespace) -> int:
    state = read_state()
    sources = active_sources()
    if not sources:
        raise SystemExit("edge_versions: the database names no active sources")
    known = set(state["sources"])
    if not known:
        write_state({**state, "sources": sorted(sources)})
        print(f"edge_versions: {len(sources)} sources recorded, nothing to bump")
        return 0
    changed = known ^ sources
    groups = groups_of_sources(changed)
    print(f"edge_versions: {len(changed)} sources changed: {', '.join(groups) or 'nothing to bump'}")
    if groups and not args.dry_run:
        apply_bump({**state, "sources": sorted(sources)}, groups, not args.no_warm)
    return 0


def cmd_hidden(_: argparse.Namespace) -> int:
    state = read_state()
    hidden = hidden_homes()
    if state.get("hidden") == hidden:
        return 0
    if "hidden" in state:
        apply_bump(state, list(HOME_GROUPS), warm=False)
    # Last: if the reload failed, the next run tries again.
    write_state({**read_state(), "hidden": hidden})
    return 0


def cmd_show(_: argparse.Namespace) -> int:
    versions = read_state()["versions"]
    for group in [*GROUPS, OTHER]:
        print(f"data {group}: {versions.get(group, 1)}")
    print(ROUTE_MAP.read_text() if ROUTE_MAP.exists() else "routes: no map yet")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    routes = commands.add_parser("routes")
    routes.add_argument("--app", type=Path, help="print the hashes of this folder (with .next) instead")
    routes.add_argument("--reload", action="store_true")
    routes.set_defaults(run=cmd_routes)
    commands.add_parser("write").set_defaults(run=lambda _: write_maps() or 0)
    bump = commands.add_parser("bump")
    bump.add_argument("groups", nargs="+")
    bump.add_argument("--no-warm", action="store_true")
    bump.set_defaults(run=cmd_bump)
    sync = commands.add_parser("sync")
    sync.add_argument("--dry-run", action="store_true")
    sync.add_argument("--no-warm", action="store_true")
    sync.set_defaults(run=cmd_sync)
    commands.add_parser("hidden").set_defaults(run=cmd_hidden)
    commands.add_parser("show").set_defaults(run=cmd_show)
    args = parser.parse_args(argv)
    # A cron run's output goes to a file shared with the warm-up: keep the lines in order.
    sys.stdout.reconfigure(line_buffering=True)
    return args.run(args)


if __name__ == "__main__":
    raise SystemExit(main())
