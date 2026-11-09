import type { Metadata } from "next";
import Link from "next/link";

import { FaqBlock } from "@/components/area-answer";
import { CopyButton, CopyField } from "@/components/copy-field";
import { KnitIcon } from "@/components/knit/knit-icon";
import { SiteHeader } from "@/components/site-header";
import { SubpageHero } from "@/components/subpage-hero";
import {
  AGENT_GROUPS, AGENT_SAMPLE_PROMPT, agentCard, agentPath, agentsAboutName, agentsAboutPrompt, agentTab,
  type AgentCard, type AgentsAbout, type AgentSlug,
} from "@/lib/agents";
import { agentExamples, agentFaq, agentsPageCopy, mcpServerJsonLd, toolGroups } from "@/lib/agents-page";
import { friendlyTitle } from "@/lib/area-labels";
import { serverArea, serverCoversEngland } from "@/lib/deployment";
import { mcpTools, type McpTool } from "@/lib/mcp-tools";
import { exampleSearchHref } from "@/lib/profile-state";
import { pageMetadata, siteOrigin } from "@/lib/seo";

import "@/styles/tools.css";
import "./agents.css";

export async function agentsMetadata(slug: AgentSlug): Promise<Metadata> {
  const { title, description } = agentsPageCopy(slug, await serverCoversEngland());
  return pageMetadata({ title, description, path: agentPath(slug) });
}

/**
 * /agents (board variant A): one MCP address, the apps in three rows, the chosen app's card. /agents itself is the
 * MCP server's page: after Claude's card, the server's tools, three example questions and the FAQ.
 */
export async function AgentsHub({ slug, about = null }: { slug: AgentSlug; about?: AgentsAbout | null }) {
  const origin = (await siteOrigin()) ?? "";
  const england = await serverCoversEngland();
  const copy = agentsPageCopy(slug, england);
  const server = slug === "claude";
  const [tools, ask] = await Promise.all([server ? mcpTools() : [], about ? askAbout(about) : null]);
  const urls = { mcp: `${origin}/mcp`, openapi: `${origin}/openapi.json`, llms: `${origin}/llms.txt` };
  // The place stays with the visitor across app tabs.
  const query = about ? `?area=${encodeURIComponent(about.kind === "area" ? about.id : about.code)}` : "";
  return (
    <main className="subpage agents-page" data-testid="agents-page">
      {server && origin && <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: mcpServerJsonLd(origin, tools, england) }} />}
      <SiteHeader />
      <SubpageHero eyebrow="AI agents" title={copy.h1} lead={copy.lead} leadTestId="agents-lead" ornament="town" yarn="var(--yarn-tangerine)" />
      <section className="agents-address" aria-label="MCP address">
        <KnitIcon name="globe" colour="var(--yarn-tangerine)" className="agents-address__icon" />
        <div className="agents-address__body">
          <span>One address for every app · no sign-in</span>
          <CopyField value={urls.mcp} label="MCP address" testId="agents-mcp-url" />
        </div>
      </section>
      <nav className="agents-nav" aria-label="Pick your app">
        {AGENT_GROUPS.map((group) => (
          <div key={group.label} className="tools-nav agents-nav__row">
            <span className="agents-nav__label">{group.label}</span>
            {group.slugs.map((each) => (
              <Link key={each} href={`${agentPath(each)}${query}`} data-control="agents.tab" data-control-value={each} data-testid={`agents-tab-${each}`} aria-current={each === slug ? "page" : undefined}>
                <span className="agents-dot" aria-hidden="true" style={{ background: agentTab(each).yarn }} />{agentTab(each).label}
              </Link>
            ))}
          </div>
        ))}
      </nav>
      <AppCard card={agentCard(slug, urls)} ask={ask} />
      {server && <ToolList tools={tools} />}
      {server && <Examples england={england} />}
      {server && <FaqBlock items={agentFaq(england)} title="Questions" testId="agents-faq" className="subpage-card agents-faq" />}
      <p className="subpage-foot"><span>Steps follow each maker&apos;s docs, Oct 2026.</span>
        <Link href="/about#teams">API and licences</Link><Link href="/privacy">Privacy</Link><Link href="/terms">Terms of use</Link></p>
    </main>
  );
}

interface Ask { name: string; prompt: string }

/** The place a data page sent the visitor about: its name and the prompt with its id; null when the API does not know it. */
async function askAbout(about: AgentsAbout): Promise<Ask | null> {
  let name = agentsAboutName(about);
  if (about.kind === "area") {
    const area = await serverArea(about.id);
    name = area.known ? friendlyTitle(area.friendly) ?? area.summary?.name ?? null : null;
  }
  return name ? { name, prompt: agentsAboutPrompt(name, about) } : null;
}

/** The server's tools as its registry lists them (the API's tool index); nothing when the API does not answer. */
function ToolList({ tools }: { tools: readonly McpTool[] }) {
  if (tools.length === 0) return null;
  return (
    <section className="subpage-card agents-tools" aria-labelledby="agents-tools-title" data-testid="agents-tools">
      <h2 id="agents-tools-title">{tools.length} tools</h2>
      <p>Every answer: value, confidence, sources and caveats. The same tools over REST: <a href="/openapi.json">OpenAPI</a>.</p>
      {toolGroups(tools).map((group) => (
        <div key={group.label}>
          <h3>{group.label}</h3>
          <dl className="agents-tools__list">
            {group.tools.map((tool) => (
              <div key={tool.name} data-tool={tool.name}><dt><code>{tool.name}</code></dt><dd>{tool.summary}</dd></div>
            ))}
          </dl>
        </div>
      ))}
    </section>
  );
}

/** Three questions and what comes back, in words; the tools each one uses. */
function Examples({ england }: { england: boolean }) {
  return (
    <section className="subpage-card agents-examples" aria-labelledby="agents-examples-title" data-testid="agents-examples">
      <h2 id="agents-examples-title">Ask it</h2>
      {agentExamples(england).map((example) => (
        <figure key={example.question} className="agents-example">
          <blockquote>{example.question}</blockquote>
          <figcaption>
            <p>{example.answer}</p>
            <p className="agents-example__tools">{example.tools.map((name) => <code key={name}>{name}</code>)}</p>
          </figcaption>
        </figure>
      ))}
    </section>
  );
}

function AppCard({ card, ask }: { card: AgentCard; ask: Ask | null }) {
  const { action } = card;
  return (
    <section className="subpage-card agents-card" data-testid={`agents-panel-${card.slug}`}>
      <div className="agents-card__main">
        <h2><span className="agents-dot agents-dot--big" aria-hidden="true" style={{ background: card.yarn }} />{card.name}
          {card.sub && <span className="agents-card__sub">{card.sub}</span>}</h2>
        {card.tags.length > 0 && (
          <ul className="agents-tags" data-testid="agents-tags">{card.tags.map((tag) => <li key={tag}>{tag}</li>)}</ul>
        )}
        <div>
          {action.copy
            ? <CopyButton control="agents.action" value={action.copy} label={action.label} icon={action.icon} testId="agents-action" />
            : <a className="primary-action" href={action.href} data-control="agents.action" data-testid="agents-action">
              <KnitIcon name={action.icon} colour="var(--on-primary)" className="copy-field__icon" />{action.label}</a>}
        </div>
        <ol className="step-list" data-testid="agents-steps">
          {card.steps.map((step, index) => (
            <li key={index}>
              <span className="step-badge" aria-hidden="true">{index + 1}</span>
              <div className="step-list__text">
                {step.path && (
                  <span className="agents-path">{step.path.map((label, at) => (
                    <span key={at}>{at > 0 && <span className="agents-path__sep" aria-hidden="true">›</span>}<b>{label}</b></span>
                  ))}</span>
                )}
                {step.text && <span>{step.text}</span>}
              </div>
            </li>
          ))}
        </ol>
        <div className="agents-try">
          {ask ? <p data-testid="agents-ask-about">Ask about {ask.name}</p> : <p>Then try</p>}
          <CopyField value={ask?.prompt ?? AGENT_SAMPLE_PROMPT} label="sample prompt" testId="agents-sample-prompt" />
          {/* What an agent hands back (CUJ-07 v4): the sample prompt's own search in My match. */}
          {!ask && <p><a href={exampleSearchHref()} data-control="agents.example" data-testid="agents-example-search">Example search →</a></p>}
        </div>
        {card.doc && (card.doc.download
          ? <p><a href={card.doc.href} data-control="agents.doc" download>{card.doc.label}</a></p>
          : <p><a href={card.doc.href} data-control="agents.doc" target="_blank" rel="noopener noreferrer">{card.doc.label} ↗</a></p>)}
      </div>
      <div className="agents-card__panel" data-testid="agents-card-panel">
        <h3><KnitIcon name={card.panel.icon} colour="var(--muted)" className="copy-field__icon" />{card.panel.title}</h3>
        {card.fields.length > 0 && (
          <dl className="agents-fields">
            {card.fields.map((field) => (
              <div key={field.label}>
                <dt>{field.label}</dt>
                <dd>{field.copy
                  ? <CopyField value={field.value} label={field.label} testId={field.testId} />
                  : <span className="agents-fields__value">{field.value}</span>}</dd>
              </div>
            ))}
          </dl>
        )}
        {card.snippets.map((snippet) => (
          <div key={snippet.value} className="agents-snippet">
            {snippet.label && <p>{snippet.label}</p>}
            <CopyField value={snippet.value} label={snippet.label ?? `${card.name} ${card.panel.title}`} testId={snippet.testId}
              multiline={snippet.value.includes("\n")} />
          </div>
        ))}
      </div>
    </section>
  );
}
