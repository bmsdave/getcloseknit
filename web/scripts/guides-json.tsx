// The guide as text for the API, so agents read over MCP (get(ids: ["guide:crime"])) what the site shows, and the text
// has one source: web/src/components/guide/articles.tsx. Written to api/area_api/guides.json, which the API image holds;
// tests/guides-json.test.ts fails when it is stale. Run after changing an article: npx tsx scripts/guides-json.tsx
import { writeFileSync } from "node:fs";
import type { ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";

import { GUIDE_ARTICLES } from "../src/components/guide/articles";
import { AGENT_TABS, agentCard } from "../src/lib/agents";
import { DATA_STORIES, STORY_SLUGS, storyPath } from "../src/lib/data-stories";
import { GLOSSARY } from "../src/lib/glossary";
import { GUIDE_SLUGS, guidePath } from "../src/lib/guide-slugs";

const ENTITIES: Record<string, string> = { "&amp;": "&", "&quot;": '"', "&#x27;": "'", "&lt;": "<", "&gt;": ">", "&nbsp;": " " };

/** Rendered markup as the plain text of the page: paragraphs, "- " list items, table rows and links an agent can follow. */
export function plainText(html: string): string {
  return html
    .replace(/<a [^>]*href="([^"]*)"[^>]*>(.*?)<\/a>/gs, "[$2]($1)")
    .replace(/<h[1-6][^>]*>/g, "\n### ")
    .replace(/<li[^>]*>/g, "- ")
    .replace(/<\/t[dh]>/g, " | ")
    .replace(/<\/(li|tr)>|<br\s*\/?>/g, "\n")
    .replace(/<\/(p|ul|ol|table|h[1-6]|div|section|dl)>/g, "\n\n")
    .replace(/<[^>]+>/g, "")
    .replace(/&(?:amp|quot|#x27|lt|gt|nbsp);/g, (entity) => ENTITIES[entity])
    .split("\n").map((line) => line.replace(/[ \t]+/g, " ").replace(/ \| $/, "").trim()).join("\n")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

const part = (title: string, body: ReactNode) => `## ${title}\n\n${plainText(renderToStaticMarkup(<>{body}</>))}`;

function articles() {
  return GUIDE_SLUGS.map((slug) => {
    const article = GUIDE_ARTICLES[slug];
    return {
      slug, path: guidePath(slug), title: article.title, group: article.group, answer: article.answer,
      metricId: article.metricId,
      text: [
        article.caption,
        part("Example", article.example),
        ...(article.sections ?? []).map((section) => part(section.title, section.body)),
        part(article.howTitle ?? "How we calculate it", article.how),
        part("The fine print", article.finePrint),
      ].join("\n\n"),
    };
  });
}

function glossary() {
  return {
    slug: "glossary", path: "/guide/glossary", title: "Glossary", group: "The data",
    answer: "Plain-English explanations of UK home-buying and renting terms. Orientation, not legal or financial advice.",
    text: GLOSSARY.map((entry) => `## ${entry.term}\n\n${entry.short}\n\n${entry.long}`).join("\n\n"),
  };
}

const SITE = "https://getcloseknit.com";

/** How to connect each app, as /agents shows it. The address is production's: the page reads it at request time. */
function connectAgents() {
  const urls = { mcp: `${SITE}/mcp`, openapi: `${SITE}/openapi.json`, llms: `${SITE}/llms.txt` };
  const cards = AGENT_TABS.map((tab) => agentCard(tab.slug, urls));
  return {
    slug: "connect-an-agent", path: "/agents", title: "Connect an agent", group: "For agents",
    answer: "How to connect Close Knit to each assistant or editor, and the address of the MCP server.",
    text: cards.map((card) => [
      `## ${card.name}`,
      ...card.steps.map((step, index) => `${index + 1}. ${[step.path?.join(" > "), step.text].filter(Boolean).join(": ")}`),
      ...card.fields.map((field) => `- ${field.label}: ${field.value}`),
    ].join("\n")).join("\n\n"),
  };
}

/** Each data story's method, sources and the one query that gives its ranking. */
function stories() {
  return STORY_SLUGS.map((slug) => {
    const story = DATA_STORIES[slug];
    const call = `query(level: "msoa", scope: "london", sort: {metric: "${story.metric}", dir: "${story.order}"})`;
    return {
      slug: `story-${slug}`, path: storyPath(slug), title: story.title, group: "Data stories",
      answer: story.description, metricId: story.metric,
      text: [
        `## How we calculate it\n\n${story.method.map((line) => `- ${line}`).join("\n")}`,
        `## The same ranking over MCP\n\n${call}`,
        `## Sources\n\n${story.sources.map((source) => `- [${source.name}](${source.url}), ${source.licence}`).join("\n")}`,
      ].join("\n\n"),
    };
  });
}

export function guidesJson(): string {
  return `${JSON.stringify([...articles(), glossary(), connectAgents(), ...stories()], null, 1)}\n`;
}

if (process.argv[1]?.endsWith("guides-json.tsx")) {
  const file = new URL("../../api/area_api/guides.json", import.meta.url);
  writeFileSync(file, guidesJson());
  console.log(file.pathname);
}
