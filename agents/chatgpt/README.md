# ChatGPT (Apps SDK / connectors)

ChatGPT talks to remote MCP servers over Streamable HTTP. The Apps SDK is MCP plus optional
UI metadata, so the same `/mcp` endpoint serves both.

## Custom MCP server (no directory review, no auth)

1. Expose the API over public HTTPS (tunnel for a smoke test, e.g. `cloudflared tunnel --url http://localhost:8080`).
2. Set `CLOSE_KNIT_PUBLIC_URL=https://<host>` so `/.well-known/mcp/server.json` and `/llms.txt`
   advertise the public origin, and optionally `CLOSE_KNIT_MCP_ALLOWED_HOSTS=<host>`.
3. ChatGPT → **Plugins** → **Add** → **Add custom MCP server** → Server URL `https://<host>/mcp`,
   authentication *No authentication*, tick the risk notice → **Create as a plugin** → **Connect Close Knit**. Works on the Free plan.
4. In a chat, turn the plugin on and ask: "Which London areas have the lowest crime in 2026-06?"
   ChatGPT should call `list_metrics` → `rank_areas_by_metric` and cite `sources[]`.

## Directory submission

The Plugins Directory takes an Agent Plugins ZIP (no OAuth needed for public data):
`agents/chatgpt/build-plugin-zip.sh --mcp` builds and validates it from `plugin/` and the Claude plugin's skill.
Listing texts and the owner's portal steps: [docs/assistants-2026-10/chatgpt-plugin-submission.md](../../docs/assistants-2026-10/chatgpt-plugin-submission.md).
