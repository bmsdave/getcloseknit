# The production server (VPS)

One OVHcloud VPS in London runs Close Knit and also hosts the owner's private Muse sites. Read this before you SSH in, deploy, or touch anything under `/srv`.

Checked on 2026-11-09. Before you rely on a number here, look again on the server.

## The machine

- Host `vps-b714062b.vps.ovh.net`: 6 vCPU, 11 GB RAM, 96 GB disk.
- The disk is the tight resource: it was 87 % full on 2026-11-09. Most of it is the Postgres volume (about 58 GB) and `/srv/close-knit-data` (about 14 GB).
- Two login users:
  - `ubuntu`: runs Close Knit (the Docker stack and its cron). `deploy/ship.sh ubuntu@vps-b714062b.vps.ovh.net` uses it.
  - `muse-deploy`: an rsync-only key for Muse uploads into `/srv/sites/muse`. Locally it is `ssh muse-vps`. Never use it for Close Knit.
- Firewall (ufw) is open to the internet for SSH, 80/tcp, 443/tcp, 443/udp and 51820/udp (WireGuard). Docker ports stay internal unless Caddy publishes them; Grafana and the edge cache bind to 127.0.0.1 only.

## Close Knit

- The code is in `/srv/close-knit`. `deploy/ship.sh` unpacks a git archive of HEAD there; it is not a git clone.
- The secrets are in `/srv/close-knit/deploy/.env`. They live only on the server and are never committed or printed.
- It runs as a Docker Compose stack: `cd /srv/close-knit/deploy && docker compose -f docker-compose.yml -f docker-compose.prod.yml …`

  | Container | Role |
  |---|---|
  | `deploy-caddy-1` | TLS and routing for every site on the host. The only one that publishes ports (80, 443). |
  | `deploy-edge-cache-1` | nginx page cache in front of web. |
  | `deploy-web-1` | Next.js site. |
  | `deploy-api-1` | Python API: map, `/api/v1`, `/api/v2/tools`. |
  | `deploy-mcp-1` | MCP endpoint `/mcp`. |
  | `deploy-database-1` | PostGIS. It holds all data releases and the analytics events. |
  | `deploy-grafana-1` | Analytics dashboards. Reached only through Muse (below). |

- Public settings: `CLOSE_KNIT_DOMAIN=getcloseknit.com`, `CLOSE_KNIT_ACCESS=public`. The site is public, so unset flags are off (AGENTS.md).
- Data folders:
  - `/srv/close-knit-data`: dumps and loader bundles.
  - `/srv/close-knit-tiles`: static area tiles that Caddy serves.
  - `/srv/backups`: nightly backups and the cron logs.
- Cron (user `ubuntu`) does:
  - the nightly data backup (03:15) and server cleanup (03:45);
  - the cache warm-up (04:50 daily, every minute for hidden pages, and once after a reboot);
  - the crawler-range check (05:10) and IndexNow (05:20);
  - the monthly IP-country refresh.

  Read `crontab -l` before you change any of these scripts.

### Deploying

- Follow RELEASE-CHECKLIST.md. In short: `./gate.sh --mobile --smoke` on a clean `main`, then `deploy/ship.sh ubuntu@vps-b714062b.vps.ovh.net` from your machine.
- ship.sh applies pending migrations, rebuilds and recreates only `api`, `mcp` and `web`, and reloads Caddy only if the Caddy files changed.
- It never touches `/srv/sites`, `/srv/caddy-sites` or the Muse services.
- After a deploy, check `/health` and the changed routes, sending `X-Close-Knit-Team: 1`.

## Muse: private, VPN only

Muse is the owner's private area: one agent's projects, family apps and a finance journal. It shares the server and the Caddy container with Close Knit, but it is not Close Knit and is not in this repository.

- **Address:** `https://vps-b714062b.vps.ovh.net/muse/` (the `CLOSE_KNIT_SITES_HOST` block in `deploy/Caddyfile`). Every other path on that host redirects to getcloseknit.com. The host answers `noindex` and a robots.txt that disallows everything.
- **VPN gate:**
  - WireGuard `wg0`, network 10.77.0.0/24, server 10.77.0.1, UDP 51820, with a DNS resolver on 10.77.0.1:53 (unit `muse-wg-dns`).
  - Any address outside 10.77.0.0/24 gets a plain 404 before the login.
  - Basic auth comes next, then fail2ban jails (`caddy-muse-auth`, `caddy-auth`).
  - The WireGuard config and peers are in `/etc/wireguard` (root only; see its README.txt).
- **Files:**
  - `/srv/caddy-sites/muse.caddy` (mode 600) is the Muse routes. The Caddy container mounts `/srv/caddy-sites` read-only at `/etc/caddy/sites`, and the Caddyfile imports `*.caddy` from there.
  - `/srv/sites/muse/{www,apps,backups,logs,radar}` are Muse's static pages and apps.
- **Routes:**
  - `/muse/<path>`: static files from `/srv/sites/muse/www`.
  - `/muse/family/ada/`: the Node app `muse-ada.service` (user `muse-ada`, Unix socket in `/run/caddy-upstreams/muse-ada`, no network).
  - `/muse/finance/api/`: `muse-finance.service` (user `muse-finance`, Python). Its journal is `apps/finance-api/data/journal.jsonl`; it has no network.
  - `/muse/grafana/`: Close Knit's Grafana, signed in as a Viewer through a secret header set in `deploy/.env`.
- **Shared origin:** Muse pages are on the same Caddy as Close Knit. Their CSP keeps them inside `/muse/`, and they never see Close Knit's invite cookie.

## Rules for agents

- **Read freely, change only on purpose.** Inspecting is fine as `ubuntu`: `docker ps`, logs, `df`, `crontab -l`, `systemctl status`. Any change on the server needs the owner's request in this conversation.
- **Never touch Muse** (`/srv/sites`, `/srv/caddy-sites`, the `muse-*` units, `wg0`, `/etc/wireguard`, ufw, fail2ban, the `muse-*` users) unless the owner asks for Muse work by name. Breaking it locks the owner out of private apps and data that have no copy in this repo.
- **Caddy is shared.** A bad Caddyfile or a stopped `deploy-caddy-1` takes Close Knit and Muse down together.
  - Validate before you reload: `docker exec deploy-caddy-1 caddy validate --config /etc/caddy/Caddyfile`.
  - Reload, don't restart: `docker exec deploy-caddy-1 caddy reload --config /etc/caddy/Caddyfile`.
  - Never open the `/muse` path to the internet, and never remove the `remote_ip` gate.
- **Never print or copy secrets:** `deploy/.env`, `muse.caddy` (password hashes, the Grafana header name), `~ubuntu/muse-login.txt`, WireGuard keys. Redact them in logs and reports.
- **Disk:** check `df -h /` before large dumps, builds or loads. A full disk stops Postgres, so stop and ask instead of deleting data. `docker builder prune` (build cache, about 4 GB) is the safe thing to free first. Never prune volumes.
- **Database:**
  - Never drop or restore the production database without the owner's go-ahead and a fresh backup (`deploy/tools/db-snapshot.sh`).
  - Migrations go through `deploy/migrate.sh` (via ship.sh), never by hand.
- **Production traffic** from scripts and checks sends `X-Close-Knit-Team: 1` (AGENTS.md "Our own traffic").
