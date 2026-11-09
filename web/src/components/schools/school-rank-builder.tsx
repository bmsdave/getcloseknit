"use client";

import { useEffect, useRef, useState } from "react";

import { KnitIcon } from "@/components/knit/knit-icon";
import { SatinValueBar } from "@/components/knit/satin";
import { usePlaceOptions } from "@/components/match/use-place-options";
import { SchoolLink } from "@/components/school/school-link";
import { independentSchoolHref, schoolPath } from "@/lib/school-card";
import { parseSchoolFilter, schoolFilterText, DEFAULT_SCHOOL_FILTER, type SchoolFilter } from "@/lib/school-filter";
import {
  DEFAULT_RANK_REQUEST, LONDON_REGION, MAX_CRITERIA, MAX_RANK_LIMIT, RADIUS_CHOICES, RANK_PAGE, WEIGHTS, coverageText, criteriaForPhase,
  decodeRankShare, encodeRankShare, filterPhase, formatRankValue, groupMeasures, mustText, newCriterion, percentileText, pickableMeasures,
  rankRequestBody, measureAbout, withoutPupilMixFilter, type RankCriterion, type RankPool, type RankRequest, type RankResponse, type SchoolRankMeasure,
} from "@/lib/school-rank";
import { HUB_CHIP_ROWS, type LondonBorough } from "@/lib/schools-hub";

import { SchoolChipRows } from "./school-filter-chips";

type Status = "idle" | "loading" | "done" | "error";
const YARN = "var(--yarn-sun)";
/** The score bar: a chart token (3:1 on the panel in both themes), not a yarn. */
const SCORE_BAR = "var(--chart-1)";
const DEFAULT_RADIUS_KM = 1.5;

/**
 * Build your own top (issue #197, the /schools hub's "Build your own top"): pick measures, weigh them 1-5, choose the
 * pool and the Schools filter, and rank. The API scores (school_rank.py); this only edits the request, shows the
 * answer and shares it as a #rankschools= link.
 */
export function SchoolRankBuilder({ boroughs, england }: { boroughs: readonly LondonBorough[]; england: boolean }) {
  const [request, setRequest] = useState<RankRequest>(DEFAULT_RANK_REQUEST);
  const [measures, setMeasures] = useState<SchoolRankMeasure[] | null>(null);
  const [result, setResult] = useState<RankResponse | null>(null);
  const [status, setStatus] = useState<Status>("idle");
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  // The place a near pool is around: its name while picked here; a shared link brings only the rounded point.
  const [place, setPlace] = useState<string | null>(null);
  const [limit, setLimit] = useState(RANK_PAGE);
  const started = useRef(false);
  // The request behind the result on screen ("Show 50 more" extends it), and whether pupil-mix measures rank.
  const ranked = useRef<RankRequest>(DEFAULT_RANK_REQUEST);
  const pupilMixRanked = useRef(false);

  async function rank(next: RankRequest, size = RANK_PAGE) {
    setStatus("loading");
    setError(null);
    ranked.current = next;
    setLimit(size);
    try {
      const payload = rankRequestBody(next, { limit: size, pupilMixRanked: pupilMixRanked.current });
      const response = await fetch("/api/v1/schools/rank", { method: "POST", body: payload, headers: { "content-type": "application/json" } });
      const body = (await response.json()) as RankResponse & { detail?: { message?: string } };
      if (!response.ok) {
        setError(response.status === 400 ? body.detail?.message ?? "This ranking cannot be built." : "Ranking is unavailable. Please try again in a minute.");
        setStatus("error");
        return;
      }
      setResult(body);
      setStatus("done");
    } catch {
      setError("Ranking is unavailable. Please try again in a minute.");
      setStatus("error");
    }
  }

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    const shared = decodeRankShare(window.location.hash);
    if (shared.status === "ok") setRequest(shared.request);
    // The catalogue first (it says whether pupil-mix measures rank), then the shared ranking or the first one.
    void fetch("/api/v1/schools/measures")
      .then((response) => (response.ok ? response.json() : null))
      .then((body: { measures?: SchoolRankMeasure[]; withheld?: string[] } | null) => {
        setMeasures(body?.measures ?? []);
        pupilMixRanked.current = Boolean(body && !(body.withheld ?? []).includes("pupilMixRanked"));
      })
      .catch(() => setMeasures([]))
      .then(() => {
        const first = shared.status === "ok" ? shared.request : DEFAULT_RANK_REQUEST;
        // While pupil mix does not rank, a pasted FSM filter is dropped here too, so no chip shows a filter not applied.
        const next = pupilMixRanked.current ? first : { ...first, filter: withoutPupilMixFilter(first.filter) };
        if (next !== first) setRequest(next);
        return rank(next);
      });
  }, []);

  const byId = new Map((measures ?? []).map((measure) => [measure.id, measure]));
  const filter = parseSchoolFilter(request.filter) ?? DEFAULT_SCHOOL_FILTER;
  const update = (patch: Partial<RankRequest>) => setRequest((current) => ({ ...current, ...patch }));
  const setCriterion = (index: number, patch: Partial<RankCriterion>) =>
    update({ criteria: request.criteria.map((criterion, i) => (i === index ? { ...criterion, ...patch } : criterion)) });
  // One phase chosen: only its results are offered (Attainment 8 ranks no primary).
  const options = pickableMeasures(measures ?? [], request.criteria, filterPhase(filter.phases));
  const needsPlace = request.pool === "near" && (request.lat == null || request.lng == null);

  async function share() {
    const url = `${window.location.origin}${window.location.pathname}${encodeRankShare(request)}`;
    window.history.replaceState(null, "", url);
    try {
      await navigator.clipboard.writeText(url);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }

  return (
    <div className="school-rank" data-testid="school-rank">
      <section className="rankings-group" aria-labelledby="school-rank-criteria-title">
        <div className="rankings-group__head">
          <span className="rankings-dot" aria-hidden="true" style={{ background: YARN }} />
          <h2 id="school-rank-criteria-title">What matters</h2>
          <span className="rankings-group__count">{request.criteria.length} of {MAX_CRITERIA}</span>
        </div>
        {measures?.length === 0 && <p className="area-page__note">Measures are unavailable. Please try again in a minute.</p>}
        <ol className="school-rank__criteria" data-testid="school-rank-criteria">
          {request.criteria.map((criterion, index) => {
            const measure = byId.get(criterion.measure);
            const must = mustText(criterion, measure?.unit ?? "");
            return (
              <li key={criterion.measure} className="school-rank__criterion">
                <span className="school-rank__measure">{measure?.label ?? criterion.measure}</span>
                {measure && !measure.rankable && <span className="area-page__note">Not ranked</span>}
                {must && (
                  // A must range from a shared link or an assistant: shown, never edited here; removing it ranks every school.
                  <button type="button" className="chip-button school-rank__must" data-testid="school-rank-must" aria-label={`Remove: ${must}`}
                    onClick={() => setCriterion(index, { must_min: null, must_max: null })}>
                    {must}
                    <KnitIcon name="cross" colour="var(--icon-yarn, currentColor)" style={{ width: 12, height: 12 }} />
                  </button>
                )}
                <label className="school-rank__field">
                  <span className="sr-only">Weight of {measure?.label ?? criterion.measure}</span>
                  <select className="knit-field" value={criterion.weight} onChange={(event) => setCriterion(index, { weight: Number(event.target.value) })}>
                    {WEIGHTS.map((weight) => <option key={weight} value={weight}>Weight {weight}</option>)}
                  </select>
                </label>
                <label className="school-rank__field">
                  <span className="sr-only">Better is</span>
                  <select className="knit-field" value={criterion.direction}
                    onChange={(event) => setCriterion(index, { direction: event.target.value === "lower" ? "lower" : "higher" })}>
                    <option value="higher">Higher is better</option>
                    <option value="lower">Lower is better</option>
                  </select>
                </label>
                <button type="button" className="chip-button school-rank__remove" aria-label={`Remove ${measure?.label ?? criterion.measure}`}
                  disabled={request.criteria.length === 1}
                  onClick={() => update({ criteria: request.criteria.filter((_, i) => i !== index) })}>
                  <KnitIcon name="cross" colour="var(--icon-yarn, currentColor)" style={{ width: 14, height: 14 }} />
                </button>
                {measure && measureAbout(measure) && <p className="school-rank__about">{measureAbout(measure)}</p>}
              </li>
            );
          })}
        </ol>
        {request.criteria.length < MAX_CRITERIA && options.length > 0 && (
          <label className="school-rank__add">
            <span className="sr-only">Add a measure</span>
            <select className="knit-field" value="" data-control="school.rank-add" data-testid="school-rank-add"
              onChange={(event) => {
                const measure = byId.get(event.target.value);
                if (measure) update({ criteria: [...request.criteria, newCriterion(measure)] });
              }}>
              <option value="">Add a measure</option>
              {groupMeasures(options).map((group) => (
                <optgroup key={group.label} label={group.label}>
                  {group.measures.map((measure) => <option key={measure.id} value={measure.id}>{measure.label}</option>)}
                </optgroup>
              ))}
            </select>
          </label>
        )}
      </section>

      <section className="rankings-group" aria-labelledby="school-rank-pool-title">
        <div className="rankings-group__head">
          <span className="rankings-dot" aria-hidden="true" style={{ background: YARN }} />
          <h2 id="school-rank-pool-title">Which schools</h2>
        </div>
        <fieldset className="school-rank__pool">
          <legend className="sr-only">Pool</legend>
          <PoolOption pool="region" current={request.pool} label="London" onPick={() => update({ pool: "region", region: LONDON_REGION })} />
          {england && <PoolOption pool="england" current={request.pool} label="England" onPick={() => update({ pool: "england" })} />}
          <PoolOption pool="council" current={request.pool} label={england ? "One council" : "One borough"}
            onPick={() => update({ pool: "council", council: request.council ?? boroughs[0]?.name ?? null })} />
          <PoolOption pool="near" current={request.pool} label="Near a place"
            onPick={() => update({ pool: "near", radius_km: request.radius_km ?? DEFAULT_RADIUS_KM })} />
          {request.pool === "council" && (
            <label className="school-rank__field">
              <span className="sr-only">{england ? "Council" : "Borough"}</span>
              <select className="knit-field" value={request.council ?? ""} onChange={(event) => update({ council: event.target.value })}>
                {boroughs.map((borough) => <option key={borough.slug} value={borough.name}>{borough.name}</option>)}
              </select>
            </label>
          )}
        </fieldset>
        {request.pool === "near" && (
          <NearPlace place={request.lat != null && request.lng != null ? place ?? "the shared point" : null}
            radius={request.radius_km ?? DEFAULT_RADIUS_KM}
            onPlace={(label, lat, lng) => { setPlace(label); update({ lat, lng }); }}
            onClear={() => { setPlace(null); update({ lat: null, lng: null }); }}
            onRadius={(radius_km) => update({ radius_km })} />
        )}
        <SchoolChipRows filter={filter} rows={HUB_CHIP_ROWS} testPrefix="school-rank-filter"
          onChange={(next: SchoolFilter) => update({
            filter: schoolFilterText(next),
            // A new phase swaps measures it has no figures for for its own first ranking.
            criteria: criteriaForPhase(request.criteria, filterPhase(next.phases)),
          })} />
        <div className="school-rank__actions">
          <button type="button" className="primary-action school-rank__go" data-control="school.rank-go" data-testid="school-rank-go" disabled={status === "loading" || needsPlace}
            onClick={() => void rank(request)}>{status === "loading" ? "Ranking…" : "Rank schools"}</button>
          <button type="button" data-control="school.rank-share" className="chip-button school-rank__share" onClick={() => void share()}>{copied ? "Link copied" : "Copy link"}</button>
        </div>
      </section>

      {error && <p className="area-page__note" role="alert" data-testid="school-rank-error">{error}</p>}
      {result && status !== "error" && (
        <RankResult result={result} byId={byId}
          more={result.rankedCount > result.schools.length && limit < MAX_RANK_LIMIT
            ? { loading: status === "loading", show: () => void rank(ranked.current, Math.min(limit + RANK_PAGE, MAX_RANK_LIMIT)) } : null} />
      )}
    </div>
  );
}

function PoolOption({ pool, current, label, onPick }: { pool: RankPool; current: RankPool; label: string; onPick: () => void }) {
  return (
    <label className="school-rank__radio">
      <input type="radio" name="school-rank-pool" value={pool} checked={current === pool} onChange={onPick} />
      {label}
    </label>
  );
}

/** "Near a place": the site's place search (stations and addresses), then the radius as chips. */
function NearPlace({ place, radius, onPlace, onClear, onRadius }: {
  place: string | null;
  radius: number;
  onPlace: (label: string, lat: number, lng: number) => void;
  onClear: () => void;
  onRadius: (km: number) => void;
}) {
  const [query, setQuery] = useState("");
  const options = usePlaceOptions(place ? "" : query);
  return (
    <div className="school-rank__near" data-testid="school-rank-near">
      {place ? (
        <p className="school-rank__place">
          <span>Near {place}</span>
          <button type="button" className="link-button" onClick={() => { setQuery(""); onClear(); }}>Change</button>
        </p>
      ) : (
        <div className="school-rank__search">
          <label className="sr-only" htmlFor="school-rank-place">Place</label>
          <input id="school-rank-place" className="knit-field" type="search" value={query} autoComplete="off"
            placeholder="Station, postcode or address" aria-autocomplete="list"
            aria-controls={options.length > 0 ? "school-rank-place-options" : undefined}
            onChange={(event) => setQuery(event.target.value)} />
          {options.length > 0 && (
            <ul id="school-rank-place-options" className="add-place-options" role="listbox" aria-label="Places found">
              {options.map((option) => (
                <li key={option.key} role="option" aria-selected={false}>
                  <button type="button" onClick={() => onPlace(option.label, option.latitude, option.longitude)}>{option.text}</button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      <div className="schools-filters__row" role="group" aria-label="Within">
        <span className="schools-filters__label" aria-hidden="true">Within</span>
        <div className="schools-filters__chips">
          {RADIUS_CHOICES.map((km) => (
            <button key={km} type="button" className="schools-chip" aria-pressed={radius === km} onClick={() => onRadius(km)}>{km} km</button>
          ))}
        </div>
      </div>
    </div>
  );
}

function RankResult({ result, byId, more }: {
  result: RankResponse;
  byId: Map<string, SchoolRankMeasure>;
  /** "Show 50 more" while the API has more ranked schools (up to 200). */
  more: { loading: boolean; show: () => void } | null;
}) {
  const label = (id: string) => byId.get(id)?.label ?? result.criteria.find((criterion) => criterion.measure === id)?.label ?? id;
  const unit = (id: string) => byId.get(id)?.unit ?? result.criteria.find((criterion) => criterion.measure === id)?.unit ?? "";
  return (
    <section id="school-rank-result" className="rankings-group school-rank__result" aria-labelledby="school-rank-result-title" data-testid="school-rank-result">
      <div className="rankings-group__head">
        <span className="rankings-dot" aria-hidden="true" style={{ background: YARN }} />
        <h2 id="school-rank-result-title">{result.pool.label}</h2>
        <span className="rankings-group__count">{result.rankedCount.toLocaleString("en-GB")} ranked of {result.pool.stateSchools.toLocaleString("en-GB")}</span>
      </div>
      {result.warnings.map((warning) => <p key={warning} className="area-page__note">{warning}</p>)}
      {result.schools.length === 0 ? (
        <p className="area-page__note" data-testid="school-rank-none">No school has these figures. Try other measures or a wider pool.</p>
      ) : (
        <table className="area-page__table area-page__ranking ranking-list school-rank__table" data-testid="school-rank-table">
          <thead>
            <tr>
              <th scope="col">#</th>
              <th scope="col">School</th>
              <th scope="col">Score</th>
            </tr>
          </thead>
          <tbody>
            {result.schools.map((school) => (
              <tr key={school.urn} data-testid="school-rank-row">
                <td>{school.rank}</td>
                <th scope="row">
                  <SchoolLink href={schoolPath(school.urn)}>{school.name}</SchoolLink>
                  <span className="area-page__note school-rank__parts">
                    {school.parts.map((part) => (
                      <span key={part.measure}>
                        {label(part.measure)}: {formatRankValue(part.value, unit(part.measure), part.measure)}{part.year ? ` (${part.year})` : ""}
                        {" · "}{percentileText(part.percentile)}
                      </span>
                    ))}
                    {school.missing.length > 0 && <span>No figure: {school.missing.map(label).join(", ")}</span>}
                    {coverageText(school, result.criteria) && <span data-testid="school-rank-coverage">{coverageText(school, result.criteria)}</span>}
                  </span>
                </th>
                <td><SatinValueBar value={school.score} max={100} colour={SCORE_BAR} label={school.score.toFixed(0)} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {result.rankedCount > result.schools.length && (
        <div className="school-rank__more">
          <p className="area-page__note">Top {result.schools.length} of {result.rankedCount.toLocaleString("en-GB")}.</p>
          {more && (
            <button type="button" className="chip-button" data-control="school.rank-more" data-testid="school-rank-more" disabled={more.loading} onClick={more.show}>
              {more.loading ? "Loading…" : `Show ${Math.min(RANK_PAGE, result.rankedCount - result.schools.length)} more`}
            </button>
          )}
        </div>
      )}
      {(result.unscoredCount > 0 || result.excludedCount > 0) && (
        <p className="area-page__note">
          {result.unscoredCount > 0 && `${result.unscoredCount.toLocaleString("en-GB")} without enough of these figures. `}
          {result.excludedCount > 0 && `${result.excludedCount.toLocaleString("en-GB")} outside a must range.`}
        </p>
      )}
      {result.independent.length > 0 && (
        <details className="school-rank__independent" data-testid="school-rank-independent">
          <summary>Independent schools · {result.pool.independentSchools.toLocaleString("en-GB")}, not ranked</summary>
          <ul>
            {result.independent.map((school) => (
              <li key={school.urn}><a href={independentSchoolHref(school.urn)} target="_blank" rel="noopener noreferrer">{school.name}</a></li>
            ))}
          </ul>
        </details>
      )}
      <p className="area-page__note">Score: the weighted mean of each school&apos;s percentiles in this pool, 100 the best. {result.caveats[0]}</p>
    </section>
  );
}
