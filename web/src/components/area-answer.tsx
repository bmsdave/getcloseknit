import Link from "next/link";

import { LondonStrip } from "./area-standouts";
import { buildAreaAnswer, type AnswerLevel } from "@/lib/area-answer";
import { formatMonth } from "@/lib/market";
import { faqJsonLd, type FaqItem } from "@/lib/area-pages";
import type { AreaStandouts } from "@/lib/standouts";
import "../styles/area-answer.css";

/**
 * "Is <area> a good place to live?" (SEO board item 1): one line of facts, then crime, prices, schools, green
 * space and the walk to a station, each with its rank among the region's areas on the region strip and its
 * source below. Never a verdict word; a row we can't fill says so. Server-rendered with the page.
 */
export function AreaAnswer({ name, standouts, level }: { name: string; standouts: AreaStandouts | null; level: AnswerLevel }) {
  const answer = buildAreaAnswer(name, standouts, level);
  const scope = standouts?.rankScope?.name ?? "London";
  return (
    <section className="area-answer" aria-labelledby="area-answer-title" data-testid="area-answer">
      <h2 id="area-answer-title" className="area-answer__title">{answer.question}</h2>
      {answer.lead && (
        <p className="area-answer__lead" data-testid="area-answer-lead">
          {answer.lead}
          {answer.asOf && <> <time className="area-answer__asof" dateTime={answer.asOf} data-testid="area-answer-asof">· {formatMonth(answer.asOf)}</time></>}
        </p>
      )}
      <dl className="area-answer__facts">
        {answer.facts.map((fact) => (
          <div key={fact.id} className="area-answer__fact" data-fact={fact.id} data-testid="area-answer-fact">
            <dt>{fact.label}</dt>
            <dd className="area-answer__value">
              {fact.value ?? <span className="area-answer__missing">{fact.missing}</span>}
              {fact.value && (fact.rank || fact.detail || fact.missing) && (
                <small>{[fact.detail, fact.rank ?? fact.missing].filter(Boolean).join(" · ")}</small>
              )}
            </dd>
            {fact.value && fact.rank && fact.tile && (
              <dd className="area-answer__strip">
                <LondonStrip tile={fact.tile} scope={scope} />
                <span className="area-answer__ends" aria-hidden="true"><span>{fact.ends[0]}</span><span>{fact.ends[1]}</span></span>
              </dd>
            )}
          </div>
        ))}
      </dl>
      <p className="area-answer__sources" data-testid="area-answer-sources">
        {answer.rankNote} {answer.sources.join(". ")}{answer.sources.length > 0 ? ". " : ""}
        <Link href="/guide/reading-the-map">How this is worked out</Link>
      </p>
    </section>
  );
}

/** Questions as <details>, and FAQPage JSON-LD for exactly the questions shown; nothing without questions. */
export function FaqBlock({ items, title, testId = "area-faq", className = "methodology-card area-page__faq" }: {
  items: readonly (Omit<FaqItem, "id"> & { id: string })[]; title: string; testId?: string; className?: string;
}) {
  if (items.length === 0) return null;
  return (
    <section className={className} aria-labelledby={`${testId}-title`} data-testid={testId}>
      <h2 id={`${testId}-title`}>{title}</h2>
      {items.map((item) => (
        <details key={item.id} className="area-page__question" data-faq={item.id}>
          <summary>{item.question}</summary>
          <p>{item.answer}</p>
        </details>
      ))}
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: faqJsonLd([...items]) }} />
    </section>
  );
}
