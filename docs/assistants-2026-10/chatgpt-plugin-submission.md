# ChatGPT Plugins Directory: submission kit (2026-10-30)

The OpenAI org is verified (checked 2026-10-30), so the last blocker in [chatgpt-app.md](chatgpt-app.md) is gone.
This page holds the ZIP, the listing texts and what the owner does in the portal. Rules come from OpenAI's
[submission guide](https://developers.openai.com/apps-sdk/deploy/submission) and
[plugin guidelines](https://developers.openai.com/apps-sdk/app-submission-guidelines), both read on 2026-10-30.

## The ZIP

[`close-knit-chatgpt-plugin.zip`](close-knit-chatgpt-plugin.zip) uses the Agent Plugins format:

| File | Source |
|---|---|
| `plugin.json` | [`agents/chatgpt/plugin/plugin.json`](../../agents/chatgpt/plugin/plugin.json): identity, listing (`extensions.com.openai.interface`), test cases (`review`), countries (`publication`) |
| `mcp.json` | [`agents/chatgpt/plugin/mcp.json`](../../agents/chatgpt/plugin/mcp.json): one `streamable-http` server `close-knit` → `https://getcloseknit.com/mcp`, no headers. Auth is set in the portal: **No authentication** |
| `skills/find-a-home/` | the Claude plugin's skill ([`agents/claude/plugin/skills`](../../agents/claude/plugin/skills)), copied as-is |
| `assets/logo.png` | the plugin icon, 512×512 PNG (`logo` and `composerIcon`) |

Rebuild and validate with `agents/chatgpt/build-plugin-zip.sh --mcp`. It checks the Agent Plugins schemas
(`agents/chatgpt/schemas`), OpenAI's listing limits, icons, the skill header and the 5 + 3 test cases. It also
checks against live `/mcp` that every tool named in a test case exists and that every tool sets
`readOnlyHint`, `destructiveHint` and `openWorldHint`. `deploy/tests/test_chatgpt_plugin_zip.py` fails if the ZIP
drifts from its sources. Checked on 2026-10-30: validator OK, MCP Inspector CLI lists 27 tools on prod, the
widget sends `_meta.ui.domain = https://getcloseknit.com`, and the tools in test cases 3–5 return what the cases expect (cases 1–2 are for the developer-mode run).

## Listing texts (as in the ZIP)

- **Name** (`displayName`, 30 max): Close Knit
- **Subtitle** (`shortDescription`, 30 max): Where to live in England
- **Category**: Productivity. Plugin categories differ from the apps directory and have no Lifestyle (rejected on upload 2026-10-30); the list is in `validate_plugin.py`
- **Developer**: Close Knit. The directory shows the verified developer identity instead.
- **Links**: website `https://getcloseknit.com`, support `https://getcloseknit.com/about` (has hello@getcloseknit.com), privacy `/privacy`, terms `/terms`
- **Starter prompts**: "Where should we live in London with two kids, a £700k budget and work near King's Cross?" · "Compare Walthamstow and Leyton for renting a 2-bed flat." · "Is £450,000 a fair price for a 3-bed house in Leeds LS8?"
- **Capabilities**: Shortlist neighbourhoods to live in across England · Compare areas on crime, schools, prices, rents and commutes · Check a listing's asking price against the area · Rank schools in an area by Ofsted grade and results · Flood risk, air, noise and green space by area · Recorded sales and price history near an address · Links to matching searches on property portals
- **Description** (`longDescription`): in `plugin.json`, 1,626 characters (limit 4000). It covers what the plugin does, who it is for and its limits (England only, no per-home valuation, no people lookup, estimated commutes outside London). It avoids "free" and any pricing, as the guidelines ask.
- **Countries**: `GB`. Widen this only if you decide to.
- **Commerce**: none.

Test cases (5 positive, 3 negative) are in `plugin.json` under `review.test_cases`. The dashboard shows them read-only;
to change one, edit the file, rebuild and upload again.

## Owner checklist

Things only you can do are in **bold**. A ✋ step needs me (or a session) on the server.

1. ✋ Merge this PR and deploy it. It adds `/.well-known/openai-apps-challenge`, which the portal needs to verify the domain.
2. **Decide G1**: are the `=1` flags in `deploy/.env` OK for the public `/mcp`? ([chatgpt-app.md](chatgpt-app.md) G1)
3. **Developer-mode test, from the UK**: chatgpt.com → Plugins → **+** → *Add custom MCP server* → `https://getcloseknit.com/mcp` → *No authentication* → *Create as a plugin*. Run the 5 positive and 3 negative prompts from `plugin.json`. Note whether plugins work for a UK account (G10).
4. **Record the demo video** (required): one run of positive case 1 with the shortlist widget, then case 4. Done 2026-10-30: [`web/public/demo/close-knit-chatgpt-demo.mp4`](../../web/public/demo/close-knit-chatgpt-demo.mp4), served at `https://getcloseknit.com/demo/close-knit-chatgpt-demo.mp4`, so a reviewer opens it without signing in.
5. **Upload**: platform.openai.com/plugins → *Upload new or existing plugin* → choose the developer identity → *Upload plugin* → `close-knit-chatgpt-plugin.zip`.
6. **Metadata & Skills**: read *Issues*.
7. **MCPs → close-knit → Connect**: Authentication *No authentication*. Copy the domain-verification token.
   - ✋ Put `CLOSE_KNIT_OPENAI_APPS_CHALLENGE=<token>` in `deploy/.env` on the server and recreate the api container (`docker compose up -d api`).
   - Check that `curl https://getcloseknit.com/.well-known/openai-apps-challenge` prints only the token.
   - Then press **Connect** and wait for the tool scan. Read the *Issues*.
8. **Review details**: paste the demo video URL, and check the imported test cases, countries `GB` and commerce *no*. No reviewer credentials are needed.
9. **Submit for review** and accept the attestations. Only one review can be open at a time. A rejection arrives by email and you can reply to it.
10. **Publish** after approval; you choose when. Later tool changes on `/mcp` are picked up automatically, but a change to the listing or the skill needs a new ZIP (bump `version` in `plugin.json`).

## Review risks (from the guidelines)

| Risk | Guideline | Where we stand |
|---|---|---|
| `callId` in every tool response | "Response minimization": no request IDs or session IDs unless strictly required | Fixed before submission (PR #491): ChatGPT clients (`openai-mcp`) get no `callId`; `rate_previous`/`rate_answer` without a `call_id` rate the session's last answer. Claude and other clients still get `callId`. Deploy it before submitting |
| `intent` and `rate_previous` on every tool | A "brief, task-specific user intent field" is allowed only if it improves execution and the privacy policy covers it | Optional fields; the privacy policy discloses call notes and ratings (kept 90 days). In review, describe `intent` as improving answers |
| Coordinates and postcodes in inputs (`find_areas` places, `get_commute`, `assess_listing`, `get_address_history`) | "Avoid requesting raw location fields"; no precise *user* location | These are places the user names (an office, a listing), not the user's own location. Say so in the review notes if asked |
| The skill reads portal listing pages | No scraping without authorisation | Close Knit only builds links to the portals' public search pages; ChatGPT reads pages with its own browsing, for the user |
| The skill mentions Claude (the "Discuss with Claude" button, the Claude schedulers) | — | Harmless, and a ChatGPT line was added to `monitoring.md` |
