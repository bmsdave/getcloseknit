import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { connection } from "next/server";
import { cache } from "react";

import { AreaPageShell, DemoNote } from "@/components/area-pages";
import { BreadcrumbData } from "@/components/breadcrumb-data";
import { Breadcrumbs } from "@/components/entity-nav";
import { SatinBar } from "@/components/knit/satin";
import { unavailablePage } from "@/components/unavailable-page";
import { areaPath, regionPath } from "@/lib/area-pages";
import {
  findPair, orderedSides, pairComplete, pairLead, pairPath, pairRows, relatedPairs, type AreaPair, type AreaPairSide,
} from "@/lib/area-pairs";
import { loadAreaPairs, loadPairSide } from "@/lib/area-pairs-data";
import { compareHref } from "@/lib/compare-table";
import type { PreferenceProfileV2 } from "@/lib/contracts";
import { encodeProfileLinkV3 } from "@/lib/profile-v2";
import { pageMetadata } from "@/lib/seo";
import { beginRender } from "@/lib/server-render";

import "./pair.css";

interface PairPageProps { params: Promise<{ pair: string }> }

const COLOURS = ["var(--chart-1)", "var(--chart-5)"] as const;

/** The pair, both sides' figures and the rows, once per request (metadata and page share it). */
const loadPairPage = cache(async (segment: string) => {
  const loaded = await loadAreaPairs();
  if (loaded.status !== 200) return { ok: false, status: loaded.status } as const;
  const pair = findPair(loaded.pairs, segment);
  if (!pair) return { ok: false, status: 404 } as const;
  const sides = orderedSides(pair);
  const [first, second] = await Promise.all(sides.map((side) => loadPairSide(side.id)));
  const status = first.status !== 200 ? first.status : second.status;
  if (status !== 200) return { ok: false, status } as const;
  const rows = pairRows(first, second);
  return {
    ok: true, status: 200, mode: loaded.mode, pair, sides, rows, indexable: pairComplete(rows),
    lead: pairLead([sides[0].name, sides[1].name], first, second), related: relatedPairs(loaded.pairs, pair),
  } as const;
});

const title = (sides: readonly AreaPairSide[]) => `${sides[0].name} vs ${sides[1].name}: house prices, crime and schools`;

export async function generateMetadata({ params }: PairPageProps): Promise<Metadata> {
  await connection();
  const page = await loadPairPage((await params).pair);
  if (!page.ok) return {};
  const metadata = pageMetadata({
    title: title(page.sides),
    description: page.lead ?? `${page.sides[0].name} and ${page.sides[1].name} side by side: house prices, crime, schools, stations, green land and noise.`,
    path: pairPath(page.pair),
  });
  // Indexable only when both sides have every row: a pair with gaps is a thin page.
  return page.indexable ? metadata : { ...metadata, robots: { index: false, follow: true } };
}

/** My match over the two councils: a Where with both, the household adds the rest. */
function myMatchHref(sides: readonly AreaPairSide[]): string {
  const profile: PreferenceProfileV2 = {
    schemaVersion: "preference-profile.v2", market: "buy", targetBudget: 500_000, maximumBudget: 650_000,
    criteria: [{ kind: "where", zones: sides.map((side) => ({ kind: "borough" as const, id: side.id, label: side.name })) }],
  };
  return `/${encodeProfileLinkV3(profile)}`;
}

function subtitle(pair: AreaPair): string {
  const who = pair.region.code === "E12000007" ? "neighbouring London boroughs" : `neighbouring councils in the ${pair.region.name}`;
  return `Two ${who}${pair.acrossWater ? ", facing each other across the river," : ""} on the same measures, from the same releases`;
}

/**
 * /compare/hackney-vs-islington (B7): two neighbouring councils on the same rows, no winner column. The names
 * stay in A–Z order (the proxy moves the other order here with a 301); a pair with a missing row is noindex.
 */
export default async function PairPage({ params }: PairPageProps) {
  await connection();
  beginRender();
  const page = await loadPairPage((await params).pair);
  if (!page.ok && page.status === 404) notFound();
  if (!page.ok) return unavailablePage(page.status, "This comparison");
  const { pair, sides, rows, lead, related, mode, indexable } = page;
  const crumbs = [{ label: pair.region.name, href: regionPath(pair.region) }, { label: "Compare", href: null }];
  return (
    <AreaPageShell testId="pair-page" className="pair-page">
      <Breadcrumbs crumbs={crumbs} />
      <BreadcrumbData crumbs={[...crumbs.slice(0, 1), { label: `${sides[0].name} vs ${sides[1].name}`, href: null }]} path={pairPath(pair)} />
      <h1>{title(sides)}</h1>
      <p className="pair-page__sub">{subtitle(pair)}</p>
      {lead && <p className="pair-page__lead" data-testid="pair-lead">{lead}</p>}
      <DemoNote mode={mode} />
      <section className="methodology-card pair-page__card" aria-label="Side by side">
        <table className="area-page__table pair-page__table" data-testid="pair-table" data-indexable={indexable ? "true" : "false"}>
          <thead>
            <tr>
              <td />
              {sides.map((side, index) => (
                <th key={side.id} scope="col">
                  <span className="pair-page__dot" aria-hidden="true" style={{ background: COLOURS[index] }} />
                  <a href={areaPath({ geographyId: side.id })}>{side.name}</a>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.id} data-testid={`pair-row-${row.id}`}>
                <th scope="row">{row.label}<span className="area-page__note">{row.frame}</span></th>
                {row.cells.map((cell, index) => (
                  <td key={sides[index].id}>
                    {cell ? (
                      <>
                        <strong>{cell.text}</strong>
                        {cell.detail && <span className="area-page__note">{cell.detail}</span>}
                        {cell.bar !== null && <SatinBar value={cell.bar} colour={COLOURS[index]} width={140} height={10} className="pair-page__bar" />}
                      </>
                    ) : <span className="area-page__note">No figure here</span>}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        <div className="pair-page__actions">
          <a className="primary-action pair-page__adjust" href={myMatchHref(sides)} data-testid="pair-adjust">Adjust to you in My match</a>
          <a className="area-save-actions__button" href={compareHref("places", sides.map((side) => side.id))}>Compare in detail</a>
        </div>
      </section>
      {related.length > 0 && (
        <nav className="methodology-card" aria-labelledby="pair-next">
          <h2 id="pair-next">Compare next</h2>
          <ul className="area-page__list area-page__list--wide" data-testid="pair-related">
            {related.map((other) => {
              const [x, y] = orderedSides(other);
              return <li key={pairPath(other)}><a href={pairPath(other)}>{x.name} vs {y.name}</a></li>;
            })}
          </ul>
        </nav>
      )}
      <p className="area-page__note pair-page__sources" data-testid="pair-sources">
        Prices: HM Land Registry Price Paid with EPC floor areas, area figures only, never a home&apos;s value. Crime:
        police.uk, the latest 12 months. Schools: DfE GIAS and Ofsted. Stations: OpenStreetMap; cycle lanes: Powered by
        TfL Open Data. Green land: satellite. Noise: Defra strategic noise maps. Air: London Atmospheric Emissions
        Inventory. A council&apos;s figure is the middle of its neighbourhoods&apos; unless the row says otherwise.
      </p>
    </AreaPageShell>
  );
}
