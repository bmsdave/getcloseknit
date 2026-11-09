/**
 * The words of /agents (the MCP server page) and /agents/<app>: each page's title, h1, lead and description,
 * the tool list grouped from the server's own registry, three example questions, the FAQ and the
 * SoftwareApplication JSON-LD. Pure, so tests/agents.test.ts can check it.
 */
import { agentTab, type AgentSlug } from "./agents";
import { firstSentence } from "./llms-txt";
import type { McpTool } from "./mcp-tools";
import { jsonLd, publisherRef, SITE_SAME_AS } from "./seo";

export const MCP_SERVER_NAME = "Close Knit MCP server";

export interface AgentsPageCopy { title: string; h1: string; lead: string; description: string }

/** /agents (slug claude) is the server's own page; every other app gets "Close Knit in <app>". */
export function agentsPageCopy(slug: AgentSlug, england: boolean): AgentsPageCopy {
  const place = england ? "England" : "London";
  if (slug === "claude") {
    return {
      title: `${MCP_SERVER_NAME} for AI agents`,
      h1: MCP_SERVER_NAME,
      lead: `Ask your AI agent where to live in ${place}. Add Close Knit once; it answers with our evidence and cites each source.`,
      description: `Close Knit's free MCP server: homes, areas and schools in ${place} for Claude, ChatGPT, Gemini, Cursor or any agent. No sign-in.`,
    };
  }
  const app = slug === "any" ? "any AI agent" : agentTab(slug).label;
  return {
    title: `Close Knit in ${app}`,
    h1: `Close Knit in ${app}`,
    lead: `Add Close Knit to ${app} once, then ask where to live in ${place}. Answers cite each source.`,
    description: `How to add Close Knit's MCP server to ${app}, then ask where to live in ${place}: prices, crime, schools and commutes, each cited.`,
  };
}

const TOOL_GROUPS: readonly { tag: string; label: string }[] = [
  { tag: "home-search", label: "Home search" },
  { tag: "area", label: "Areas and homes" },
  { tag: "schools", label: "Schools" },
  { tag: "feedback", label: "Feedback" },
];

/** What a tool does in a line: its first sentence without the asides in brackets, up to its first colon. */
export function toolSummary(description: string): string {
  let text = description.replace(/\s+/g, " ");
  for (let before = ""; before !== text;) [before, text] = [text, text.replace(/\s*\([^()]*\)/g, "")];
  const sentence = firstSentence(text);
  const colon = sentence.indexOf(": ");
  return colon > 0 ? sentence.slice(0, colon) : sentence.replace(/[.!?]$/, "");
}

/** The registry's tools under their first tag, known groups first; each tool with its one-line summary. */
export function toolGroups(tools: readonly McpTool[]): { label: string; tools: { name: string; summary: string }[] }[] {
  const tags = [...TOOL_GROUPS.map((group) => group.tag), ...new Set(tools.map((tool) => tool.tags[0] ?? "other"))];
  return [...new Set(tags)].map((tag) => ({
    label: TOOL_GROUPS.find((group) => group.tag === tag)?.label ?? tag.charAt(0).toUpperCase() + tag.slice(1).replace(/-/g, " "),
    tools: tools.filter((tool) => (tool.tags[0] ?? "other") === tag).map((tool) => ({ name: tool.name, summary: toolSummary(tool.description) })),
  })).filter((group) => group.tools.length > 0);
}

export interface AgentExample { question: string; answer: string; tools: string[] }

/** What a person asks and what comes back, in words: the figures are the server's, never written here. */
export function agentExamples(england: boolean): AgentExample[] {
  return [
    {
      question: "Find us a 3-bed house to buy under £550k, within 40 minutes of King's Cross, near a good primary school.",
      answer: "A ranked shortlist of neighbourhoods: what each meets and gives up, door-to-door commute times, and a link that opens it on the Close Knit map.",
      tools: ["search_places", "find_areas", "get_commute"],
    },
    {
      question: `Is ${england ? "Headingley in Leeds" : "Walthamstow"} a safe place to live, and what do homes there sell for?`,
      answer: "Its recorded crime rate and rank in its region, recent sale prices and £ per m² by home type, schools and flood risk nearby, each with its source and month.",
      tools: ["search_areas", "get_area_overview"],
    },
    {
      question: "A 2-bed flat in SE15 is listed at £450k. Is that fair for the area?",
      answer: "The asking price against recorded £ per m² for the same type of home nearby, the area's price range and what the records can't see. Never a valuation.",
      tools: ["assess_listing"],
    },
  ];
}

export interface AgentFaq { id: string; question: string; answer: string }

export function agentFaq(england: boolean): AgentFaq[] {
  const covers = england ? "England, London in depth" : "London";
  return [
    { id: "free", question: "Is it free?", answer: "Yes. No sign-in and no API key. Requests are rate limited per client." },
    { id: "covers", question: "What does it cover?",
      answer: `Neighbourhoods, homes and schools in ${covers}: what homes sold for, rents, crime, deprivation, flood risk, schools and commutes, from public records such as HM Land Registry, police.uk and Ofsted.` },
    { id: "apps", question: "Which apps can use it?",
      answer: "Any app that speaks MCP over Streamable HTTP: Claude, ChatGPT, Gemini, Cursor, VS Code and more. Agents without MCP call the same tools over REST (OpenAPI)." },
    { id: "cite", question: "Can my agent cite the answers?",
      answer: "Yes. Every answer is an evidence envelope: value, confidence, evidence, sources and caveats, so each figure names where it came from." },
  ];
}

/** The server as a SoftwareApplication: free, no sign-in, its tools as the feature list. */
export function mcpServerJsonLd(origin: string, tools: readonly McpTool[], england: boolean): string {
  return jsonLd({
    "@type": "SoftwareApplication", "@id": `${origin}/agents#mcp-server`, name: MCP_SERVER_NAME,
    url: `${origin}/agents`, description: agentsPageCopy("claude", england).description,
    applicationCategory: "DeveloperApplication", applicationSubCategory: "MCP server", operatingSystem: "Any",
    isAccessibleForFree: true, offers: { "@type": "Offer", price: "0", priceCurrency: "GBP" },
    ...(tools.length ? { featureList: tools.map((tool) => tool.name) } : {}),
    publisher: publisherRef(origin), sameAs: [...SITE_SAME_AS], inLanguage: "en-GB",
  });
}
