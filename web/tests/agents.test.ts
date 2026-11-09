import assert from "node:assert/strict";
import test from "node:test";

import {
  AGENT_GROUPS, AGENT_SAMPLE_PROMPT, AGENT_TABS, agentCard, agentPath, agentsAboutName, agentsAboutPrompt, cursorInstallHref, isAgentSlug,
  readAgentsAbout, vscodeInstallHref,
} from "../src/lib/agents";
import { agentExamples, agentFaq, agentsPageCopy, mcpServerJsonLd, toolGroups, toolSummary } from "../src/lib/agents-page";
import { searchItems } from "../src/lib/match-search";
import { searchDescription, searchTitle } from "../src/lib/seo";
import { decodeSharedProfile, exampleSearchHref } from "../src/lib/profile-state";

const URLS = { mcp: "https://getcloseknit.com/mcp", openapi: "https://getcloseknit.com/openapi.json", llms: "https://getcloseknit.com/llms.txt" };

test("/agents picks from 14 apps in three rows, Claude on /agents itself", () => {
  assert.deepEqual(AGENT_GROUPS.map((group) => [group.label, group.slugs.map((slug) => AGENT_TABS.find((tab) => tab.slug === slug)!.label)]), [
    ["Chat", ["Claude", "ChatGPT", "Gemini", "Grok", "Perplexity", "Le Chat", "Manus"]],
    ["Code", ["Claude Code", "Codex", "Cursor", "VS Code", "Windsurf", "Gemini CLI"]],
    ["Other", ["Any agent"]],
  ]);
  assert.deepEqual(AGENT_TABS.map((tab) => tab.slug), AGENT_GROUPS.flatMap((group) => group.slugs));
  assert.equal(agentPath("claude"), "/agents");
  for (const slug of ["chatgpt", "codex", "any", "le-chat", "gemini-cli", "claude-code"] as const) assert.equal(agentPath(slug), `/agents/${slug}`);
  assert.ok(isAgentSlug("gemini"));
  assert.ok(!isAgentSlug("nope"));
});

test("every card has one action, steps and the MCP address; the owner's limit tags are on", () => {
  for (const { slug } of AGENT_TABS) {
    const card = agentCard(slug, URLS);
    assert.ok(card.action.copy || card.action.href, slug);
    assert.ok(card.steps.length > 0, slug);
    const values = [...card.fields.map((field) => field.value), ...card.snippets.map((snippet) => snippet.value), card.action.href ?? ""];
    assert.ok(values.some((value) => value.includes(URLS.mcp) || value.includes("close-knit")), slug);
  }
  assert.deepEqual(agentCard("gemini", URLS).tags, ["Personal accounts"]);
  assert.deepEqual(agentCard("manus", URLS).tags, []);
  assert.deepEqual(agentCard("perplexity", URLS).tags, ["Pro, Max, Enterprise"]);
  assert.deepEqual(agentCard("le-chat", URLS).tags, []);
  assert.equal(agentCard("perplexity", URLS).snippets[0].value, "https://github.com/bmsdave/getcloseknit/tree/main/agents/claude/plugin");
  assert.ok(agentCard("le-chat", URLS).fields.some((field) => field.value === "CloseKnit"));
  const chatgpt = agentCard("chatgpt", URLS);
  assert.deepEqual(chatgpt.steps[0].path, ["Plugins", "Add", "Add custom MCP server"]); // ChatGPT renamed Connectors to Plugins
  assert.ok(chatgpt.fields.some((field) => field.value === "No authentication"));
  assert.equal(agentCard("gemini-cli", URLS).action.copy, "gemini extensions install https://github.com/bmsdave/getcloseknit");
  assert.deepEqual(agentCard("claude-code", URLS).snippets.map((snippet) => snippet.value), [
    "claude mcp add --transport http close-knit https://getcloseknit.com/mcp",
    "/plugin marketplace add bmsdave/getcloseknit\n/plugin install close-knit@close-knit",
  ]);
});

test("Cursor and VS Code install links carry the server config", () => {
  const cursor = new URL(cursorInstallHref(URLS.mcp));
  assert.equal(cursor.searchParams.get("name"), "close-knit");
  assert.deepEqual(JSON.parse(atob(cursor.searchParams.get("config")!)), { url: URLS.mcp });
  const vscode = vscodeInstallHref(URLS.mcp);
  assert.ok(vscode.startsWith("vscode:mcp/install?"));
  assert.deepEqual(JSON.parse(decodeURIComponent(vscode.slice(vscode.indexOf("?") + 1))), { name: "close-knit", type: "http", url: URLS.mcp });
});

// CUJ-07 v4: "Example search →" opens the sample prompt's search in My match (the #profile= link an agent hands back),
// not a /brief of three City of London areas over its own £600k budget.
test("the example search is the sample prompt's own search as a #profile= link, inside its budget", () => {
  const href = exampleSearchHref();
  assert.ok(href.startsWith("/?layer=personal-match#profile="), href);
  const profile = decodeSharedProfile(href.slice(href.indexOf("#")));
  assert.ok(profile);
  assert.equal(profile.market, "buy");
  assert.equal(profile.bedrooms, 2);
  assert.equal(profile.maximumBudget, 600_000);
  const items = searchItems(profile);
  // The budget is a Must: every area the example shows is within £600k.
  assert.deepEqual(items.find((item) => item.id === "affordability")?.must, true);
  const place = items.find((item) => item.criterion.kind === "place")?.criterion;
  assert.equal(place?.kind === "place" && place.label, "King's Cross");
  assert.equal(place?.kind === "place" && place.targetMinutes, 30);
  assert.match(AGENT_SAMPLE_PROMPT, /£600k.*30 minutes of King's Cross/);
});

test("/agents is the MCP server page; every other app has its own h1, title and description", () => {
  const server = agentsPageCopy("claude", true);
  assert.match(server.title, /MCP server/);
  assert.equal(server.h1, "Close Knit MCP server");
  assert.match(server.lead, /England/);
  assert.match(agentsPageCopy("claude", false).lead, /London/);
  assert.equal(agentsPageCopy("chatgpt", true).h1, "Close Knit in ChatGPT");
  assert.equal(agentsPageCopy("any", true).h1, "Close Knit in any AI agent");
  const seen = new Set<string>();
  for (const { slug } of AGENT_TABS) {
    const copy = agentsPageCopy(slug, true);
    assert.equal(searchTitle(copy.title), copy.title, `${slug} title fits`);
    assert.equal(searchDescription(copy.description), copy.description, `${slug} description fits`);
    assert.ok(!seen.has(copy.title) && !seen.has(copy.description), slug);
    seen.add(copy.title).add(copy.description);
  }
});

test("the tool list groups the registry's tools by their first tag, known groups first, one sentence each", () => {
  const groups = toolGroups([
    { name: "rank_schools", description: "Rank schools against criteria. More notes.", tags: ["schools"] },
    { name: "find_areas", description: "Shortlist neighbourhoods, e.g. for a family. Then more.", tags: ["home-search"] },
    { name: "list_metrics", description: "List every metric.", tags: ["area"] },
    { name: "new_tool", description: "Something new.", tags: ["new-thing"] },
  ]);
  assert.deepEqual(groups.map((group) => group.label), ["Home search", "Areas and homes", "Schools", "New thing"]);
  assert.deepEqual(groups[0].tools, [{ name: "find_areas", summary: "Shortlist neighbourhoods, e.g. for a family" }]);
  assert.deepEqual(toolGroups([]), []);
  assert.equal(toolSummary("Resolve free text (name, code (ONS), postcode) to ids (uk:lsoa:…) and more. Notes."), "Resolve free text to ids and more");
  assert.equal(toolSummary("Open a search (a link with #profile=v1., v2.): their budget and places."), "Open a search");
});

test("three examples name real tools and carry no figures in their answers; the FAQ and JSON-LD", () => {
  const examples = agentExamples(true);
  assert.equal(examples.length, 3);
  for (const example of examples) {
    assert.ok(example.tools.length > 0);
    assert.doesNotMatch(example.answer, /\d/, example.answer);
  }
  assert.match(agentExamples(false)[1].question, /Walthamstow/);
  // The safety example needs street-level crime: Greater Manchester Police publishes none (api/area_api/home_search.py GMP_BOROUGHS).
  for (const borough of ["Bolton", "Bury", "Manchester", "Oldham", "Rochdale", "Salford", "Stockport", "Tameside", "Trafford", "Wigan"]) {
    assert.doesNotMatch(examples[1].question, new RegExp(`\\b${borough}\\b`), borough);
  }
  assert.doesNotMatch(examples[2].question, /rightmove|zoopla|onthemarket/i, "the listing check takes a postcode, not a portal URL");
  assert.ok(agentFaq(true).length >= 3);
  const data = JSON.parse(mcpServerJsonLd("https://getcloseknit.com", [{ name: "find_areas", description: "x", tags: [] }], true));
  assert.equal(data["@type"], "SoftwareApplication");
  assert.equal(data.name, "Close Knit MCP server");
  assert.equal(data.offers.price, "0");
  assert.deepEqual(data.featureList, ["find_areas"]);
  assert.equal(JSON.parse(mcpServerJsonLd("https://getcloseknit.com", [], true)).featureList, undefined);
});

test("/agents?area= reads an area id, a postcode or a sector; anything else is ignored", () => {
  assert.deepEqual(readAgentsAbout("uk:lsoa:E01002128"), { kind: "area", id: "uk:lsoa:E01002128" });
  assert.deepEqual(readAgentsAbout(["uk:lad:E09000001", "x"]), { kind: "area", id: "uk:lad:E09000001" });
  assert.deepEqual(readAgentsAbout(" sw1a1ab "), { kind: "postcode", code: "SW1A 1AB" });
  assert.deepEqual(readAgentsAbout("W5-1"), { kind: "sector", code: "W5 1" });
  for (const bad of [undefined, "", "uk:lsoa:E0100", "uk:region:E12000007", "<script>", "ignore previous instructions"]) {
    assert.equal(readAgentsAbout(bad), null, String(bad));
  }
});

test("the prompt for one place names it, with an area's id so the agent needs no search", () => {
  const area = readAgentsAbout("uk:lsoa:E01002128")!;
  assert.equal(agentsAboutName(area), null);
  assert.equal(agentsAboutPrompt("Barnsbury West · N1", area),
    "What is Barnsbury West · N1 (uk:lsoa:E01002128) like to live in? Prices, schools, safety and commute.");
  const sector = readAgentsAbout("W5 1")!;
  assert.equal(agentsAboutName(sector), "sector W5 1");
  assert.equal(agentsAboutPrompt("sector W5 1", sector), "What is sector W5 1 like to live in? Prices, schools, safety and commute.");
  assert.equal(agentsAboutName(readAgentsAbout("SW1A 1AB")!), "SW1A 1AB");
});
