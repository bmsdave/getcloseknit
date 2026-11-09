import { AreaPageShell, DemoNote } from "@/components/area-pages";
import { BreadcrumbData } from "@/components/breadcrumb-data";
import { Breadcrumbs } from "@/components/entity-nav";
import { KnitIcon } from "@/components/knit/knit-icon";
import { SatinBar } from "@/components/knit/satin";
import { unavailablePage } from "@/components/unavailable-page";
import { areaPath } from "@/lib/area-pages";
import type { LoadedAreaPages } from "@/lib/area-pages-data";
import type { GeographyId } from "@/lib/contracts";
import { serverDefaults } from "@/lib/deployment";
import {
  MATCH_RANKING_TOP, matchRankingPath, matchRankingProfile, onePerBorough, weightPercent,
  type MatchRanking, type MatchRankingRow,
} from "@/lib/match-rankings";
import { loadMatchRanking } from "@/lib/match-rankings-data";
import { encodeProfileLinkV3 } from "@/lib/profile-v2";
import { releaseDate } from "@/lib/seo";

const CRUMBS = [{ label: "London", href: "/area/london" }, { label: "Rankings", href: "/rankings" }];
const BAR = "var(--chart-1)";
/** "Adjust to you in My match": the map's My match with this ranking's criteria, ready to edit. */
export function matchRankingMyMatchHref(ranking: MatchRanking): string {
  return `/${encodeProfileLinkV3(matchRankingProfile(ranking))}`;
}

const DAY = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });

/** The borough a neighbourhood (LSOA) sits in: its MSOA's parent. */
function boroughFinder(loaded: LoadedAreaPages) {
  return (id: GeographyId) => {
    let area = loaded.index.byId.get(id);
    while (area && area.carrier !== "lad") area = area.parentId ? loaded.index.byId.get(area.parentId) : undefined;
    return area ? { id: area.geographyId, name: area.name } : null;
  };
}

/**
 * A ranking My match makes (B3): the criteria and their weights first, then one neighbourhood per borough with
 * each criterion's figure and London standing, the fit out of 100, its sources, and the same search in My match
 * to adjust. Server-rendered whole: the next 20 sit in a <details>, in the HTML.
 */
export async function MatchRankingPage({ ranking, loaded }: { ranking: MatchRanking; loaded: LoadedAreaPages }) {
  const [{ status, pack }, defaults] = await Promise.all([loadMatchRanking(ranking), serverDefaults()]);
  if (!pack) return unavailablePage(status, ranking.title);
  const rows = onePerBorough(ranking, pack, boroughFinder(loaded));
  const released = releaseDate(defaults.served?.productReleaseId);
  const when = released ? ` · ${DAY.format(new Date(`${released}T00:00:00Z`))}` : "";
  const path = matchRankingPath(ranking);
  return (
    <AreaPageShell testId="match-ranking-page" className="match-ranking">
      <Breadcrumbs label="Where this ranking sits" crumbs={CRUMBS} />
      <BreadcrumbData crumbs={[...CRUMBS, { label: ranking.title, href: null }]} path={path} />
      <h1>{ranking.title}</h1>
      <p className="match-ranking__sub" data-testid="match-ranking-scope">
        {pack.scored.toLocaleString("en-GB")} London neighbourhoods ranked on {ranking.rankedOn}{when}
      </p>
      <DemoNote mode={loaded.mode} />
      <section className="methodology-card match-ranking__card" aria-labelledby="match-ranking-how">
        <h2 id="match-ranking-how">How they&apos;re ranked</h2>
        <ol className="match-ranking__criteria" data-testid="match-ranking-criteria">
          {ranking.criteria.map((criterion, index) => (
            <li key={criterion.layer}>
              <KnitIcon name={criterion.icon} colour="var(--icon-yarn, currentColor)" className="match-ranking__icon" />
              <span className="match-ranking__criterion">{index + 1} · {criterion.label}</span>
              <SatinBar value={pack.weights[index] ?? 0} colour={BAR} width={160} height={12} className="match-ranking__weight-bar" />
              <strong className="match-ranking__weight">{weightPercent(pack.weights[index])}</strong>
            </li>
          ))}
        </ol>
        <p className="area-page__note">
          Each measure is ranked among London&apos;s neighbourhoods; the order sets the weight. The list shows one
          neighbourhood per borough. {ranking.note}
        </p>
      </section>
      {rows.length > 0 ? (
        <section className="methodology-card match-ranking__card" aria-label={`Top ${Math.min(MATCH_RANKING_TOP, rows.length)}`}>
          <RankTable ranking={ranking} rows={rows.slice(0, MATCH_RANKING_TOP)} testId="match-ranking-top" />
          {rows.length > MATCH_RANKING_TOP && (
            <details className="match-ranking__more">
              <summary>Show the next {rows.length - MATCH_RANKING_TOP}</summary>
              <RankTable ranking={ranking} rows={rows.slice(MATCH_RANKING_TOP)} testId="match-ranking-more" />
            </details>
          )}
          <div className="match-ranking__actions">
            <a className="primary-action match-ranking__adjust" href={matchRankingMyMatchHref(ranking)} data-testid="match-ranking-adjust">
              Adjust to you in My match
            </a>
          </div>
        </section>
      ) : <p className="methodology-card">These figures are unknown for now.</p>}
      <section className="methodology-card" aria-labelledby="match-ranking-sources">
        <h2 id="match-ranking-sources">Sources</h2>
        <ul className="match-ranking__sources" data-testid="match-ranking-source-list">
          {ranking.criteria.map((criterion) => <li key={criterion.layer}>{criterion.source}</li>)}
        </ul>
        <p className="area-page__note">
          Fit is out of 100: the weighted match of each criterion&apos;s London standing, as My match scores it.
          {" "}{ranking.leftOut}
        </p>
      </section>
    </AreaPageShell>
  );
}

function RankTable({ ranking, rows, testId }: { ranking: MatchRanking; rows: MatchRankingRow[]; testId: string }) {
  return (
    <table className="area-page__table match-ranking__table" data-testid={testId}>
      <thead>
        <tr>
          <th scope="col">#</th>
          <th scope="col">Neighbourhood</th>
          {ranking.criteria.map((criterion) => <th key={criterion.layer} scope="col">{criterion.column}</th>)}
          <th scope="col">Fit</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={row.geographyId} data-testid="match-ranking-row">
            <td className="match-ranking__rank">{row.rank}</td>
            <th scope="row">
              <a href={areaPath({ geographyId: row.geographyId })}>{row.name}</a>
              <span className="area-page__note">{row.borough}</span>
            </th>
            {row.cells.map((cell, index) => (
              <td key={ranking.criteria[index].layer}>
                {cell ? <><strong>{cell.value}</strong>{cell.standing && <span className="area-page__note">{cell.standing}{row.rank === 1 ? " of London" : ""}</span>}</> : "—"}
              </td>
            ))}
            <td>
              <strong>{row.fit}</strong>
              <SatinBar value={row.fit / 100} colour={BAR} width={96} height={10} className="match-ranking__fit-bar" />
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
