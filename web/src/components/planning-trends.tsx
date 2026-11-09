import Link from "next/link";

import { SatinBar, SatinBlock } from "@/components/knit/satin";
import type { KeyRow } from "./area-section-frame";
import {
  type AreaPlanningTrendsResponse, barsCaption, barShares, HOME_WORKS_LAYER, type PlanningFigure, REFUSAL_LAYER,
  RENOVATION_LAYER,
} from "@/lib/planning-trends";

const BAR_COLOUR = "var(--chart-3)";

function figureValue(figure: Pick<PlanningFigure, "line">, layer: string, testId: string, layerHref: ((layer: string) => string) | null) {
  return layerHref ? <Link href={layerHref(layer)} data-testid={testId}>{figure.line}</Link> : <span data-testid={testId}>{figure.line}</span>;
}

/** The Homes section's Home works and Refused rows, in the API's words; absent before load or without a figure. */
export function planningTrendRows(trends: AreaPlanningTrendsResponse | null, layerHref: ((layer: string) => string) | null): KeyRow[] {
  const value = trends?.value;
  if (!value) return [];
  const rows: KeyRow[] = [];
  if (value.homeWorks) {
    rows.push({ term: "Home works", testId: "home-works", value: figureValue(value.homeWorks, HOME_WORKS_LAYER, "home-works-value", layerHref) });
  }
  if (value.refusals) {
    rows.push({ term: "Refused", testId: "home-refused", value: figureValue(value.refusals, REFUSAL_LAYER, "home-refused-value", layerHref) });
  }
  if (value.renovation) {
    rows.push({ term: "Renovation", testId: "home-renovation", value: figureValue(value.renovation, RENOVATION_LAYER, "home-renovation-value", layerHref) });
  }
  return rows;
}

/**
 * Approved, by kind of works (London): a satin bar of the share granted per kind, the share and the count as text,
 * London's share as an ink tick. Blue at or above London, red under it; absent outside the datahub.
 */
export function PlanningKinds({ trends }: { trends: AreaPlanningTrendsResponse | null }) {
  const value = trends?.value;
  const kinds = value?.kinds;
  if (!value || !kinds || kinds.length === 0) return null;
  const width = 150;
  return (
    <section className="planning-kinds" data-testid="planning-kinds" aria-label="Approved, by kind of works">
      <h3>Approved, by kind of works <span>· {value.window.first}–{value.window.last}</span></h3>
      <dl>
        {kinds.map((item) => {
          const london = item.compare.value;
          const below = london !== null && item.approval < london;
          return (
            <div key={item.kind} data-testid={`planning-kind-${item.kind}`}>
              <dt>{item.label}</dt>
              <dd className="planning-kinds__bar">
                <SatinBar value={item.approval / 100} colour={below ? "var(--chart-bad)" : "var(--chart-good)"} width={width} height={12} />
                {london !== null && <span className="planning-kinds__tick" style={{ left: `${london}%` }} aria-hidden="true" />}
              </dd>
              <dd className="planning-kinds__value">{Math.round(item.approval)}%</dd>
              <dd className="planning-kinds__line">{`${item.decided.toLocaleString("en-GB")} decided${item.where ? ` in ${item.where}` : ""}`}{london !== null ? ` · ${item.compare.label} ${Math.round(london)}%` : ""}</dd>
            </div>
          );
        })}
      </dl>
    </section>
  );
}

/**
 * Satin bars of householder decisions by year, the count above each and the year below; a year the datahub feed
 * is short is an empty dashed block. Counts, not rates: the row above carries the comparison.
 */
export function PlanningYearBars({ trends, width = 358, height = 96 }: { trends: AreaPlanningTrendsResponse | null; width?: number; height?: number }) {
  const value = trends?.value;
  if (!value || value.years.length === 0 || value.years.every((year) => !year.decided)) return null;
  const shares = barShares(value.years);
  const gap = 8;
  const bar = (width - gap * (value.years.length - 1)) / value.years.length;
  const base = height - 18;
  const room = base - 16;
  const label = value.years.map((year) => `${year.year}: ${year.decided ?? "incomplete"}`).join(", ");
  return (
    <figure className="planning-bars" data-testid="planning-bars">
      <figcaption>{barsCaption(value)}</figcaption>
      <svg viewBox={`0 0 ${width} ${height}`} width={width} height={height} role="img" aria-label={label}>
        <path d={`M0 ${base + 0.5}H${width}`} style={{ stroke: "var(--wool)" }} strokeWidth={1} />
        {value.years.map((year, index) => {
          const x = index * (bar + gap);
          const share = shares[index];
          const h = share === null ? 0 : Math.max(2, share * room);
          return (
            <g key={year.year}>
              {share === null
                ? <rect x={x} y={base - 30} width={bar} height={30} rx={2.5} fill="none" style={{ stroke: "var(--wool)" }} strokeWidth={1.4} strokeDasharray="3 3" />
                : <SatinBlock x={x} y={base - h} width={bar} height={h} colour={BAR_COLOUR} seed={year.year} />}
              <text x={x + bar / 2} y={(share === null ? base - 30 : base - h) - 4} textAnchor="middle" className="planning-bars__value">
                {year.decided === null ? "part" : year.decided.toLocaleString("en-GB")}
              </text>
              <text x={x + bar / 2} y={height - 4} textAnchor="middle" className="planning-bars__year">’{String(year.year).slice(2)}</text>
            </g>
          );
        })}
      </svg>
    </figure>
  );
}

/** For the Homes section's ⓘ: the releases behind the two rows, then their caveats. */
export function PlanningTrendSources({ trends }: { trends: AreaPlanningTrendsResponse | null }) {
  if (!trends?.value) return null;
  return (
    <>
      {trends.sources.map((source) => <p key={source.release}>{source.attribution}</p>)}
      {trends.caveats.map((caveat) => <p key={caveat}>{caveat}</p>)}
    </>
  );
}
