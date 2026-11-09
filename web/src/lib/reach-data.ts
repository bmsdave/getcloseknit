/**
 * The reach map's two requests (docs/reach-map.md §4). Only an LSOA id, a band and a version ever go out: the pin itself
 * stays in the browser. Rows are held in memory by version:band:lsoaId, so only a new pin or band fetches.
 */
import { mapFetch } from "./polite-fetch";
import {
  decodeReachRow, DEFAULT_REACH_MODE, type ReachBandId, type ReachCoverage, type ReachMeta, type ReachModeId, type ReachRow, type ReachRowBody,
} from "./reach";

const META_PATH = "/api/v1/reach/meta";

/** A row its band does not hold yet (one map, §15: a time London has and England not yet, for a pin outside London). */
export class ReachNotLoaded extends Error {}

const metas = new Map<ReachCoverage, Promise<ReachMeta>>();
const rows = new Map<string, Promise<ReachRow>>();

/** Meta once per page and coverage, or again when asked (a row's orderHash differs). A failure is never kept.
 * London is the default; England (every England LSOA, CLOSE_KNIT_REACH_ENGLAND) is asked for when a pin is outside London. */
export function loadReachMeta(options: { fresh?: boolean; fetcher?: typeof fetch; coverage?: ReachCoverage } = {}): Promise<ReachMeta> {
  const coverage = options.coverage ?? "london";
  const held = metas.get(coverage);
  if (held && !options.fresh) return held;
  const path = coverage === "london" ? META_PATH : `${META_PATH}?coverage=${coverage}`;
  // no-cache: the answer differs with the owner's preview cookie (§13), and the browser would keep a withheld one for
  // its max-age, so the preview link would seem not to work for five minutes after Show was opened without it.
  const request: Promise<ReachMeta> = mapFetch(path, { cache: "no-cache" }, options.fetcher ?? fetch).then((response) => {
    if (!response.ok) throw new Error(`reach meta ${response.status}`);
    return response.json() as Promise<ReachMeta>;
  });
  metas.set(coverage, request);
  request.catch(() => { if (metas.get(coverage) === request) metas.delete(coverage); });
  return request;
}

export function reachRowPath(lsoaId: string, band: ReachBandId, version: string, mode: ReachModeId = DEFAULT_REACH_MODE,
  coverage: ReachCoverage = "london"): string {
  const way = mode === DEFAULT_REACH_MODE ? "" : `&mode=${mode}`;
  const where = coverage === "london" ? "" : `&coverage=${coverage}`;
  return `/api/v1/reach/rows/${encodeURIComponent(lsoaId)}?band=${band}${way}${where}&v=${encodeURIComponent(version)}`;
}

/** One destination's row. A failure is never kept, so Try again asks again. */
export function fetchReachRow(lsoaId: string, band: ReachBandId, version: string, fetcher: typeof fetch = fetch, mode: ReachModeId = DEFAULT_REACH_MODE,
  coverage: ReachCoverage = "london"): Promise<ReachRow> {
  const key = `${coverage}:${version}:${mode}:${band}:${lsoaId}`;
  const held = rows.get(key);
  if (held) return held;
  const request = mapFetch(reachRowPath(lsoaId, band, version, mode, coverage), undefined, fetcher).then(async (response) => {
    if (!response.ok) throw new Error(`reach row ${response.status}`);
    const body = await response.json() as ReachRowBody;
    const row = decodeReachRow(body);
    if (!row && body.reason === "not-loaded") throw new ReachNotLoaded("reach row not loaded");
    if (!row) throw new Error("reach row not available");
    return row;
  });
  rows.set(key, request);
  request.catch(() => { rows.delete(key); });
  return request;
}

export function resetReachData() {
  metas.clear();
  rows.clear();
}
