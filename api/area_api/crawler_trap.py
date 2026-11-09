"""The crawler trap's ban list: a client that follows the link robots.txt disallows for every crawler is banned.

Every page links TRAP_PATH (web/src/lib/crawler-trap.ts) hidden from people: hidden, aria-hidden, tabindex -1 and
rel nofollow, and robots.txt disallows it in every group. Only a crawler that ignores robots.txt reaches it. The web
proxy then POSTs TRAP_API_PATH with the visitor's address and user agent (X-Close-Knit-Agent beside the internal key),
and ratelimit.RateLimiter.spring_trap bans that client for BAN_SECONDS: pages (the web proxy asks GET TRAP_API_PATH)
and every limited API and MCP path answer 403 with Retry-After until it ends. The client (ban_key) is an IPv6 /64, or
an IPv4 address with its user agent: one IPv4 address is often many people (a carrier's or an office's NAT, a VPN,
iCloud Private Relay), and a script on it must not ban the browsers beside it.
Never banned: team traffic, verified good bots and assistants' ranges, our own containers (OWN_NETWORKS), a browser
that did not follow the hidden link (Sec-Fetch-* with a Sec-Fetch-Site other than same-origin: a typed URL, a
bookmark, a link from a chat app or another site's page; people never follow the link itself), and a client whose
user agent names a bot (ratelimit.bot_name, or a link preview's NAMED_FETCHERS) unless it claims a verified agent's
token from outside its block: a named bot has its name's budget across all its addresses already, and a compliant
search or preview bot may still hold a robots.txt from before the Disallow (crawlers keep it up to 24 h).

The list holds only (client, expiry): ended bans are deleted within SWEEP_SECONDS (every check sweeps that often), and
the log says, for every visit, why it was or was not banned, the user agent and the address's network (an IPv4 /24,
an IPv6 /48), never the address (visit_line). CLOSE_KNIT_BAN_STORE: a SQLite file every process opens (the api
workers and the mcp container share one on tmpfs: in production the host's /run/close-knit-bans, so bans outlive a
redeploy, elsewhere a tmpfs volume, deploy/docker-compose.yml), "memory" for this process alone; unset, memory with
one worker and /dev/shm with several, as the rate limit store. A file that cannot be opened keeps the bans in memory, and one that fails later answers from this process's own list.
Flag CLOSE_KNIT_TRAP_FREE_CRAWL (FLAGS.md): "1" never bans; unset bans once the site is public, not on a preview.

The store also counts every visit per UTC day by outcome (OUTCOMES) and the address's family (network_kind), for
TALLY_DAYS: no address, network or user agent. deploy/tools/crawler-daily.sh copies yesterday's into the table
crawler_trap_daily (migration 152) with `python -m area_api.crawler_trap counts [--days N | DAY ...]`, CSV on stdout.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import ipaddress
import logging
import os
import sqlite3
import sys
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from typing import Callable, Iterable, Mapping

from . import feature_flags

log = logging.getLogger(__name__)

TRAP_API_PATH = "/api/v1/crawler-trap"
BAN_SECONDS = 86400.0
STORE_ENV = "CLOSE_KNIT_BAN_STORE"
STORE_FILE = "close-knit-bans.sqlite3"
MAX_MEMORY_BANS = 100_000
SWEEP_SECONDS = 60.0
# What became of a trap visit (migration 152 checks the same list): a new ban, a ban renewed, the trap off, or why the
# client is never banned (RateLimiter._spared's reasons, spaces as dashes).
OUTCOMES = ("banned", "banned-again", "trap-off", "team", "verified-crawler", "assistant-range", "own-network", "browser",
            "named-bot")
# Days of visit counts the store keeps: the loader reads yesterday, or the last 30 days at most.
TALLY_DAYS = 35
TEAM_HEADER = b"x-close-knit-team"
# Link-preview and search fetchers whose user agent names no bot by ratelimit.bot_name's rule.
NAMED_FETCHERS = ("facebookexternalhit", "whatsapp", "yeti", "skypeuripreview", "ia_archiver")
# Our own containers and the host: a request without the visitor's address is the web server's own.
OWN_NETWORKS = tuple(ipaddress.ip_network(net) for net in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8", "::1/128", "fc00::/7"))


def active() -> bool:
    """The trap bans: flag CLOSE_KNIT_TRAP_FREE_CRAWL off (a public site with it unset)."""
    return not feature_flags.trap_free_crawl()


def own_network(key: str) -> bool:
    """A client key (an address or an IPv6 /64) inside OWN_NETWORKS, or no address at all."""
    try:
        network = ipaddress.ip_network(key)
    except ValueError:
        return True
    return any(network.version == own.version and network.subnet_of(own) for own in OWN_NETWORKS)  # type: ignore[arg-type]


def ban_key(client: str, agent: str) -> str:
    """The banned client (module docstring): an IPv6 /64 (or anything that is no IPv4 address) as it is, an IPv4
    address with a digest of its user agent."""
    try:
        if ipaddress.ip_address(client).version != 4:
            return client
    except ValueError:
        return client
    return f"{client} {hashlib.sha256(agent.encode('utf-8', 'replace')).hexdigest()[:16]}"


def visit_line(client: str, agent: str) -> str:
    """A trap visit for the log: the address's network (an IPv4 /24, an IPv6 /48), never the address, and its user
    agent cut to 160 characters."""
    try:
        address = ipaddress.ip_address(client)
        network = str(ipaddress.ip_network(f"{client}/{24 if address.version == 4 else 48}", strict=False))
    except ValueError:
        network = "no address"
    return f"network={network} agent={agent[:160]!r}"


def network_kind(client: str) -> str:
    """The client's address family for the visit counts: ipv4, ipv6, or none without an address."""
    try:
        return f"ipv{ipaddress.ip_network(client, strict=False).version}" if client else "none"
    except ValueError:
        return "none"


def _day(now: float) -> str:
    return datetime.fromtimestamp(now, timezone.utc).date().isoformat()


def _oldest(now: float) -> str:
    """The first UTC day whose visit counts are kept."""
    return (datetime.fromtimestamp(now, timezone.utc).date() - timedelta(days=TALLY_DAYS)).isoformat()


def named_fetcher(agent: str) -> bool:
    lowered = agent.lower()
    return any(name in lowered for name in NAMED_FETCHERS)


class MemoryBans:
    """Bans in this process: client key -> expiry (wall-clock seconds), at most MAX_MEMORY_BANS."""

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self.clock = clock
        self.expires: dict[str, float] = {}
        self.swept = 0.0
        self.visits: dict[tuple[str, str, str], int] = {}

    def tally(self, outcome: str, network: str, now: float) -> None:
        """Count one trap visit on `now`'s UTC day; days older than TALLY_DAYS go."""
        oldest = _oldest(now)
        self.visits = {key: n for key, n in self.visits.items() if key[0] >= oldest}
        key = (_day(now), outcome, network)
        self.visits[key] = self.visits.get(key, 0) + 1

    def tallies(self, days: Iterable[str]) -> dict[tuple[str, str, str], int]:
        """Visits per (day, outcome, network) on the given UTC days (YYYY-MM-DD)."""
        wanted = set(days)
        return {key: n for key, n in self.visits.items() if key[0] in wanted}

    def ban(self, key: str, now: float) -> int:
        """Ban `key` for BAN_SECONDS; how many clients are banned now."""
        self.expires = {name: until for name, until in self.expires.items() if until > now}
        self.expires[key] = now + BAN_SECONDS
        while len(self.expires) > MAX_MEMORY_BANS:
            self.expires.pop(min(self.expires, key=self.expires.__getitem__))
        return len(self.expires)

    def left(self, key: str, now: float) -> float | None:
        """Seconds left of `key`'s ban; None when it is not banned. Deletes ended bans every SWEEP_SECONDS."""
        if now - self.swept >= SWEEP_SECONDS:
            self.expires = {name: until for name, until in self.expires.items() if until > now}
            self.swept = now
        until = self.expires.get(key)
        return until - now if until is not None and until > now else None


class SharedBans:
    """Bans in one SQLite file every process opens (module docstring); on a failure this process's own list answers."""

    def __init__(self, path: str, clock: Callable[[], float] = time.time, timeout: float = 1.0) -> None:
        self.path, self.clock, self.timeout = path, clock, timeout
        self.local = MemoryBans(clock)
        self._connection: sqlite3.Connection | None = None
        self._pid = 0
        self.swept = 0.0

    def _db(self) -> sqlite3.Connection:
        if self._connection is None or self._pid != os.getpid():  # one connection per process
            connection = sqlite3.connect(self.path, timeout=self.timeout, isolation_level=None, check_same_thread=False)
            connection.execute("CREATE TABLE IF NOT EXISTS ban (key TEXT PRIMARY KEY, expires REAL NOT NULL) WITHOUT ROWID")
            connection.execute("CREATE TABLE IF NOT EXISTS visit (day TEXT NOT NULL, outcome TEXT NOT NULL, "
                               "network TEXT NOT NULL, visits INTEGER NOT NULL, PRIMARY KEY (day, outcome, network)) "
                               "WITHOUT ROWID")
            self._connection, self._pid = connection, os.getpid()
        return self._connection

    def open(self) -> "SharedBans":
        """Open (and create) the file now; raises sqlite3.Error when it cannot be used."""
        self._db()
        return self

    def ban(self, key: str, now: float) -> int:
        try:
            db = self._db()
            db.execute("BEGIN IMMEDIATE")
            try:
                db.execute("DELETE FROM ban WHERE expires <= ?", (now,))
                db.execute("INSERT OR REPLACE INTO ban (key, expires) VALUES (?, ?)", (key, now + BAN_SECONDS))
                count = db.execute("SELECT COUNT(*) FROM ban").fetchone()[0]
                db.execute("COMMIT")
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise
            return count
        except sqlite3.Error as error:
            log.warning("ban store %s failed (%s): this process's own list answers", self.path, error)
            return self.local.ban(key, now)

    def tally(self, outcome: str, network: str, now: float) -> None:
        try:
            db = self._db()
            db.execute("BEGIN IMMEDIATE")
            try:
                db.execute("DELETE FROM visit WHERE day < ?", (_oldest(now),))
                db.execute("INSERT INTO visit (day, outcome, network, visits) VALUES (?, ?, ?, 1) "
                           "ON CONFLICT (day, outcome, network) DO UPDATE SET visits = visits + 1",
                           (_day(now), outcome, network))
                db.execute("COMMIT")
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise
        except sqlite3.Error as error:
            log.warning("ban store %s failed (%s): this process counts the visit", self.path, error)
            self.local.tally(outcome, network, now)

    def tallies(self, days: Iterable[str]) -> dict[tuple[str, str, str], int]:
        wanted = sorted(set(days))
        rows = self._db().execute(f"SELECT day, outcome, network, visits FROM visit WHERE day IN "
                                  f"({', '.join('?' * len(wanted))})", wanted).fetchall() if wanted else []
        return {(day, outcome, network): visits for day, outcome, network, visits in rows}

    def left(self, key: str, now: float) -> float | None:
        try:
            db = self._db()
            if now - self.swept >= SWEEP_SECONDS:
                db.execute("DELETE FROM ban WHERE expires <= ?", (now,))
                self.swept = now
            row = db.execute("SELECT expires FROM ban WHERE key = ?", (key,)).fetchone()
        except sqlite3.Error as error:
            log.warning("ban store %s failed (%s): this process's own list answers", self.path, error)
            return self.local.left(key, now)
        return row[0] - now if row is not None and row[0] > now else None


def bans_from_env(env: Mapping[str, str]) -> MemoryBans | SharedBans:
    configured = env.get(STORE_ENV, "").strip()
    if configured.lower() == "memory":
        return MemoryBans()
    path = configured
    if not path:
        from .ratelimit import workers  # ratelimit imports this module
        if workers(env) == 1:
            return MemoryBans()
        folder = "/dev/shm" if os.path.isdir("/dev/shm") and os.access("/dev/shm", os.W_OK) else tempfile.gettempdir()
        path = os.path.join(folder, STORE_FILE)
    try:
        return SharedBans(path).open()
    except sqlite3.Error as error:
        log.warning("ban store %s cannot be opened (%s): this process keeps its own list", path, error)
        return MemoryBans()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m area_api.crawler_trap",
                                     description="The crawler trap's visit counts in the ban store, as CSV.")
    commands = parser.add_subparsers(dest="command", required=True)
    counts = commands.add_parser("counts", help="visits per day, outcome and network kind")
    counts.add_argument("days", nargs="*", type=date.fromisoformat, help="UTC days (YYYY-MM-DD); default yesterday")
    counts.add_argument("--days", dest="last", type=int, help="the last N whole days instead")
    args = parser.parse_args(argv)
    bans = bans_from_env(os.environ)
    if not isinstance(bans, SharedBans):
        print(f"crawler_trap: the ban store is this process's memory ({STORE_ENV}); its counts are the server's own",
              file=sys.stderr)
        return 1
    today = datetime.now(timezone.utc).date()
    days = set(args.days) or {today - timedelta(days=n) for n in range(1, (args.last or 1) + 1)}
    out = csv.writer(sys.stdout, lineterminator="\n")
    out.writerow(("day", "outcome", "network", "visits"))
    for key, visits in sorted(bans.tallies(day.isoformat() for day in days).items()):
        out.writerow((*key, visits))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
