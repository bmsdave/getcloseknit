# Close Knit: rules for agents

## Restrictions are flags, not cuts
- Any rule that withholds data or a feature (licence, legal, privacy, product taste) is built as a **default-off flag**. Never drop or shrink the feature because the rule exists today.
- [FLAGS.md](FLAGS.md) lists every flag with its blocker. Add or update its row in the same change that adds, lifts or renames a restriction.
- Server flags are `CLOSE_KNIT_*` env vars in `api/area_api/feature_flags.py`. With a flag off, the API withholds the data (keys kept, values null) and the client shows a fallback.
- While the site is a private preview (`CLOSE_KNIT_ACCESS=private`) unset flags are on; once public they are off. Never turn a flag on in a public prod without the owner's explicit decision.
- Docs may contain outdated bans. FLAGS.md and the owner's latest decision win over older docs. When a doc rule contradicts them, ask; don't follow the doc blindly.

## Our own traffic
- A script, test, curl or check that calls production (any route, `/mcp` and `/api/v2/tools` included) sends `X-Close-Knit-Team: 1` and names its MCP client `ck-<what>`; browse production with `?team=1` once per browser. Otherwise it may count as live use (docs/product-analytics.md "Traffic").
- Analytics show live use only by default. Team and tech need the explicit filter: Grafana's Traffic box, or `--traffic` on `usage.sh report` and the feedback lists. Never mix them into a default number.

## MCP first
- The MCP is the main user interface. Read [docs/mcp-first.md](docs/mcp-first.md) for the goal, the persona journeys, the targets and the priority order; it wins over web UI work.
- A persona-run finding becomes a failing test or acceptance check before its fix.

## The production server
- One VPS (`vps-b714062b.vps.ovh.net`) runs Close Knit and also the owner's private Muse sites (VPN only, under `/muse/`). They share one Caddy. Read [docs/vps.md](docs/vps.md) before you SSH in, deploy, or touch `/srv`.
- Never touch Muse (`/srv/sites`, `/srv/caddy-sites`, `muse-*` units, WireGuard, firewall) unless the owner asks for Muse work by name. Change anything on the server only on the owner's request; never print `deploy/.env` or other secrets.

## Elsewhere
- UI work: read [DESIGN.md](DESIGN.md) and [web/AGENTS.md](web/AGENTS.md).
- Data sources and licences: [DATA-LICENCES.md](DATA-LICENCES.md).
- Release steps: [RELEASE-CHECKLIST.md](RELEASE-CHECKLIST.md).
