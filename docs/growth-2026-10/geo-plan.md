# Close Knit GEO plan (2026-10-30)

## 1. Baseline

**What we know** (Caddy log, 26.5 h to 2026-10-30 15:57 UTC; DB counts are live use only):

| Signal | Number |
|---|---|
| Training bots | GPTBot 39,205; ClaudeBot 19,354 |
| ClaudeBot errors | **67% 500s** (12,955). Cause: `crawler.ts:7` sends a 500 when the rate limit refuses a page |
| GPTBot errors | 3,957 × 500, 1,927 × 404 |
| Search-index bots | bingbot 1,141 (all 200), Googlebot 659, OAI-SearchBot 6 |
| Assistant fetches | Claude-User 98 (all POST /mcp); ChatGPT-User, Perplexity* and Claude-SearchBot: 0 |
| AI referrers / utm_source | 0 / 0 |
| Live page views, 30 d | only "direct": 37 people, 49 views |
| Live MCP, 7 d | 26 sessions, 51 calls (Claude.ai 15, openai-mcp 8, claude-code 5). Team: 1,048 sessions |
| MCP click-outs (portal_click), 7 d | 0 |

**What we cannot see yet:**
- Assistant page fetches. They are dropped at ingest (`usage.py:71-73`) and the Caddy log keeps only 30 days.
- Visits from chat answers. MCP links carry no utm tag and chat apps send no referrer, so these visits count as direct.
- MCP connections that never call a tool.
- How many of our pages Google, Bing and Brave have indexed.
- How often AI answers cite us (Bing AI Performance report, Search Console).

## 2. Prioritised actions

**[B]** = product-visible change: a Claude Design board first, then code.

| # | Action | Why (evidence) | Impact | Effort | Needs | Conf. |
|---|---|---|---|---|---|---|
| 1 | Fix crawl errors: stop sending 500s to bots on rate limit, add claude-user and perplexity-user to `crawler.ts` | ClaudeBot gets 67% 500s, GPTBot 3,957 × 500 | High | S | code | verified |
| 2 | Tag every site link a tool returns with `utm_source=mcp&utm_medium=<client>` | 0 utm visits today; only the extension tags its links (`listing_card.py:32`) | High | S | measurement | verified |
| 3 | Count AI traffic under one name per engine (chatgpt, claude, perplexity, gemini, copilot…) with an `ai` group, plus tests | Gemini is stored as google; ChatGPT shows up as two sources (`usage.ts:62-73`) | High | S | code | verified |
| 4 | Daily `crawler_daily` aggregate from the Caddy log: bot, kind, target, status class. Team and `ck-*` traffic excluded | Assistant fetches are invisible; history older than 30 d is lost | High | M | measurement | verified |
| 5 | Every tool answer carries an absolute `links.page` and methodology URL. One guidance rule: link the page each figure came from. Persona-check test | Tools cite police.uk / Land Registry, never us (`tools.py:277-369`); "getcloseknit.com" appears 0 times in the instructions | High | M | code | verified |
| 6 | Rewrite the public README: England scope, sources, MCP setup, example answers | The public README says data are "preview fixtures" and "unvalidated", and AI search repeats it | High | S | content | verified |
| 7 | **[B]** One plain line on area, sector, postcode, school and guide pages: "Use these figures in your AI agent: getcloseknit.com/mcp (id uk:lsoa:…)". Add "AI agents & API" to the footer | 0 MCP mentions and 0 /agents links on every sampled data page | High | S | board+code | verified (the gap); effect unproven |
| 8 | **[B]** School pages: move the method text after the facts, add a dated lead sentence, show the latest inspection date, fix the "London" meta description | 4.7K characters of method text before the facts; header says "inspected Jul 2012" while the history shows Feb 2023 | High | S | board+code | verified |
| 9 | **[B]** Home: a short "What Close Knit is" block. /agents: tool list, 3 real example answers, FAQ, "MCP server" in the title, SoftwareApplication JSON-LD. Each /agents/{client} page gets its own h1 and meta | /agents has 1.2K characters of text, no JSON-LD, and /agents/chatgpt repeats the /agents h1 | High | M | board+code | verified |
| 10 | Publish server.json 2.0.6 to the official registry; change marketplace.json to the England wording | Registry latest is 2.0.4 with the "London" wording; Glama mirrors it | Med | S | code | verified |
| 11 | llms.txt: change `/area/borough` to `lad`, add every page type, put the MCP connect line in the summary, add a tool list and a citing line, fix the Rankings scope, drop the API copy of llms.txt | Outdated path, MCP mentioned only near the end (line 93) | Med | S | code | verified |
| 12 | robots.txt: let ChatGPT-User, Claude-User and Perplexity-User read `/api/v1/` and the map URLs. Training-bot rules stay as decided | llms.txt and the tools hand agents URLs that robots.txt disallows | Med | S | code | likely |
| 13 | openapi.json: absolute server URL, the title "Close Knit API" with England scope, internal routes removed, cached | 1.7 s TTFB, an internal tag in the description, admin routes exposed | Med | S | code | verified |
| 14 | IndexNow after each data release; per-page lastmod; **[B]** a visible "Figures updated" date plus `dateModified` | No IndexNow in the repo; every page's lastmod moves on each release | Med | S | code | likely |
| 15 | JSON-LD: geo, GSS identifier, containedInPlace chain, publisher; Organization + sameAs on home; Article on guide pages; BreadcrumbList on sector pages | Place blocks are thin; there is no Organization block anywhere | Med | M | code | verified (the gap); effect weak |
| 16 | Move the knit SVGs out of the RSC payload; byte budget under 150 KB for /agents and /guide, checked in the gate | /agents is 1.39 MB for 1.2K characters of text | Med | M | code | verified |
| 17 | **[B]** Grafana GEO row (6 panels, Live by default), plus an `mcp_connect` event to show the funnel connect → tool call → visit → click-out | `initialize` is never stored as an event | Med | M | board+code | likely |
| 18 | Publish 3–4 dated data stories with method notes and CSVs (green streets, door-to-door minutes, quiet areas) | AI answers cite press; we hold data nobody else combines | High | M | content | likely |
| 19 | Server card lists the static tools, generated from TOOLS | It says `"tools": "dynamic"`, so card-only directories see no tools | Low | S | code | verified |

## 3. Owner actions

- **Indexing:** in Search Console and Bing Webmaster, record indexed vs submitted for each sitemap shard. Spot-check Brave with `site:` queries. Each month, check "is <borough> a good place to live" for 10 boroughs.
- **Weekly:** export Bing AI Performance and Search Console figures.
- **ChatGPT:** upload the plugin ZIP (checklist in `chatgpt-app.md`).
- **Claude connector:** if it is still in review around 2026-11-03, write to mcp-review@anthropic.com.
- **GitHub `close-knit-mcp`:** set the England description and the homepage /agents, then ask Glama to re-sync.
- **Open listing PRs (9):** OK one polite ping per PR, sent by the agent.
- **Launch posts, after #6:** r/dataisbeautiful [OC] first, then Show HN, then r/ClaudeAI and r/mcp, then Product Hunt. Say "I built it" every time.
- **Community lists:** one disclosed message to the r/HousingUK mods; short personal emails to 3–5 roundup authors.
- **Developer reach:** a dev.to how-to and a 60–90 s video.
- **Press:** pitch each data story (#18) once.
- **Open datasets:** decide whether to publish them on Zenodo or Hugging Face. They help citations, but AI training would read them.
- **Wayback:** request a fresh capture of the public site.

## 4. What we will not do

- **No hidden text or instructions aimed at models.** That is prompt injection.
- **No bot-only content or cloaking.** A markdown view, if ever built, must match the page exactly.
- **No training-crawler tricks** beyond the robots.txt rules already decided.
- **No self-promotion where it breaks the rules:** no self-adding to MSE, Mumsnet or Wikipedia, no sock-puppet or "a friend asks" posts, no Meta channels or Meta colleagues (COI conditions).
- **Skip Smithery** (closes 2026-10-31) **and mcp.so** (paid).
- **No more llms.txt work** beyond the fixes in #11: 97% of llms.txt files get no requests.
- **No markdown pages or llms-full.txt for now.** No assistant has confirmed using them. Revisit once #4 shows fetch counts.
- **No FAQ rich-result chasing, and no Wikidata item** before we have independent press.
- **No over-claiming "best place to live" rankings.**
- **Team or tech traffic never goes into a default number.**

## 5. How we measure success

**30 days** (targets are proposals):
- `crawler_daily` has been running for at least 28 days.
- Search and assistant bots get at least 95% 2xx; the ClaudeBot 5xx share falls below 5% (from 67%).
- The `ai` source group and `utm_source=mcp` visits show up in Grafana and are no longer 0.
- The registry shows 2.0.6.
- Index coverage per shard is recorded.
- Live MCP sessions per week are measured against the baseline of 26.

**90 days:**
- AI-referred people per week rising; Live MCP sessions per week at least 2× the baseline.
- At least 1 ChatGPT-User or Perplexity-User fetch per day.
- MCP connect → tool call → visit funnel tracked by client family.
- Bing AI Performance citations trending up.
- At least 1 independent press or forum mention, and the brand search no longer led by the GitHub README.
- getcloseknit.com appears for at least 3 of the 10 borough questions in one engine.

## Critic

- **#1 is aimed at the wrong bots and the wrong fix.** The 500 is on purpose. `web/src/lib/crawler.ts:1-7` says crawlers get a 500 so they don't index the error page. The fix should be a 503 with Retry-After, not removing the error. ClaudeBot and GPTBot are training crawlers, and once the AI_TRAINING_ALLOW branch merges they may only read 5 pages (`seo.ts:104,128`). So their 67% error rate stops mattering for GEO. Merge the robots branch first, then track 5xx for the search and assistant bots. The 30-day target "ClaudeBot 5xx below 5%" should be replaced by "OAI-SearchBot, Claude-SearchBot, PerplexityBot and bingbot at 95% or more 2xx".
- **The baseline puts Claude-User in the wrong row.** All 98 requests are POST /mcp, so they are connector calls, not page fetches. Real assistant page fetches today are 0.
- **#6 (README) should be first.** It costs little and is already doing harm. I confirmed `README.md:1,21,34,40` still say "London Close Knit", "preview fixtures" and "unvalidated".
- **Indexing coverage should come first, as an owner step.** The research lens calls it "Do this first" (C-SEO Bench: ordinary SEO beats GEO tactics). The plan leaves it in an unordered list.
- **Gap:** no one has asked why Claude-SearchBot and PerplexityBot made 0 requests. Rule out a block in robots, fail2ban or the firewall before #12.
- **#2:** use a short fixed list of client families for `utm_medium`, not the raw `clientInfo.name`, which clients set freely.
- **#4:** the Caddyfile comment (`deploy/Caddyfile:7-8`) does not list request headers, so the team-header filter may not work. Not verified: whether Caddy's JSON log stores headers. Check a log line first.
- **Confirmed true:** the `/area/borough` path (`llms-txt.ts:29`), the London-only Rankings wording (`:47`), and that `crawler.ts` does not list claude-user or perplexity-user.
- **Smaller gap:** the MCP tool and server descriptions decide whether agents pick our server. Consider fixing the "London" wording everywhere along with #10.

Apart from these points, the plan is sound.