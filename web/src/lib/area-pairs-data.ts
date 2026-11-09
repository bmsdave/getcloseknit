/**
 * Server only. The "<area> vs <area>" pages' data (lib/area-pairs.ts): the pairs (GET /api/v1/area-pairs) and each
 * council's tiles and market by home type, the demo fixtures without an API. The pairs change only with a
 * geography load and a council's figures only with a release, so both are kept in this process; only a good
 * answer is kept. The sitemap reads every council in a pair: those reads share one render id, so the API counts
 * one page view, not hundreds.
 */
import { randomUUID } from "node:crypto";

import { pairComplete, pairRows, type AreaPair, type AreaPairsResponse, type PairSideData } from "./area-pairs";
import type { GeographyId } from "./contracts";
import { clientHeaders, evidenceServiceUrl } from "./evidence-service";
import type { DataMode } from "./map-state";
import { readAreaMarket } from "./market";
import { fixtureAreaMarket } from "./market-fixture";
import { currentRender, renderHeaders } from "./server-render";
import { readStandouts } from "./standouts";
import { fixtureStandouts } from "./standouts-fixture";

const PAIRS_TTL_MS = 60 * 60 * 1000;
const SIDE_TTL_MS = 30 * 60 * 1000;
const TIMEOUT_MS = 20_000;
const SIDE_CONCURRENCY = 6;

/** Demo councils that neighbour (fixtures.ts: Westminster, Islington, Southwark). */
export const DEMO_PAIRS: readonly AreaPair[] = [
  { a: { id: "uk:lad:E09000001", name: "Westminster" }, b: { id: "uk:lad:E09000002", name: "Islington" },
    region: { code: "E12000007", name: "London" }, acrossWater: false },
  { a: { id: "uk:lad:E09000001", name: "Westminster" }, b: { id: "uk:lad:E09000003", name: "Southwark" },
    region: { code: "E12000007", name: "London" }, acrossWater: true },
];

type Headers = Record<string, string>;

async function viewer(renderId: string | null): Promise<Headers> {
  try {
    const { headers } = await import("next/headers");
    return { ...clientHeaders(await headers()), ...renderHeaders(renderId ?? currentRender()) };
  } catch {
    return renderHeaders(renderId);
  }
}

async function getJson(path: string, headers: Headers): Promise<{ status: number; body: unknown }> {
  try {
    const response = await fetch(`${evidenceServiceUrl()}${path}`, {
      headers: { accept: "application/json", ...headers }, signal: AbortSignal.timeout(TIMEOUT_MS), cache: "no-store",
    });
    return { status: response.status, body: response.ok ? await response.json() : null };
  } catch {
    return { status: 503, body: null };
  }
}

export interface LoadedPairs { mode: DataMode; status: number; pairs: AreaPair[] }

let heldPairs: { at: number; read: Promise<LoadedPairs> } | null = null;

export function loadAreaPairs(): Promise<LoadedPairs> {
  if (!evidenceServiceUrl()) return Promise.resolve({ mode: "demo", status: 200, pairs: [...DEMO_PAIRS] });
  if (heldPairs && Date.now() - heldPairs.at < PAIRS_TTL_MS) return heldPairs.read;
  const read = viewer(null).then((headers) => getJson("/api/v1/area-pairs", headers)).then(({ status, body }): LoadedPairs => {
    const value = body as AreaPairsResponse | null;
    if (status !== 200 || value?.schemaVersion !== "area-pairs.v1" || !Array.isArray(value.pairs)) {
      heldPairs = null;
      return { mode: "real", status: status === 200 ? 502 : status, pairs: [] };
    }
    return { mode: "real", status, pairs: value.pairs };
  });
  heldPairs = { at: Date.now(), read };
  return read;
}

export interface LoadedSide extends PairSideData { status: number }

const heldSides = new Map<GeographyId, { at: number; read: Promise<LoadedSide> }>();

async function readSide(id: GeographyId, headers: Headers): Promise<LoadedSide> {
  const encoded = encodeURIComponent(id);
  const [standouts, market] = await Promise.all([
    getJson(`/api/v1/areas/${encoded}/standouts`, headers), getJson(`/api/v1/areas/${encoded}/market-by-type`, headers),
  ]);
  // A side whose tiles did not answer is an outage (try again), never a page missing rows.
  const status = standouts.status === 200 ? 200 : standouts.status;
  return { status, standouts: readStandouts(standouts.body, "real"), market: readAreaMarket(market.body, "real") };
}

/** One council's tiles and market; `renderId` puts the read into a batch's one page view. */
export function loadPairSide(id: GeographyId, renderId: string | null = null): Promise<LoadedSide> {
  if (!evidenceServiceUrl()) return Promise.resolve({ status: 200, standouts: fixtureStandouts(id), market: fixtureAreaMarket(id) });
  const hit = heldSides.get(id);
  if (hit && Date.now() - hit.at < SIDE_TTL_MS) return hit.read;
  const read = viewer(renderId).then((headers) => readSide(id, headers)).then((side) => {
    if (side.status !== 200) heldSides.delete(id);
    return side;
  });
  heldSides.set(id, { at: Date.now(), read });
  return read;
}

/**
 * The pairs whose page is indexable (both sides have every row), for the sitemap. Any council that did not
 * answer throws: a sitemap that silently drops pairs would tell the crawler they are gone.
 */
export async function indexablePairs(): Promise<AreaPair[]> {
  const loaded = await loadAreaPairs();
  if (loaded.status !== 200) throw new Error(`area pairs answered ${loaded.status}`);
  const ids = [...new Set(loaded.pairs.flatMap((pair) => [pair.a.id, pair.b.id]))];
  const renderId = randomUUID();
  const sides = new Map<GeographyId, LoadedSide>();
  for (let start = 0; start < ids.length; start += SIDE_CONCURRENCY) {
    const batch = ids.slice(start, start + SIDE_CONCURRENCY);
    const read = await Promise.all(batch.map((id) => loadPairSide(id, renderId)));
    read.forEach((side, index) => {
      if (side.status !== 200) throw new Error(`area pairs: ${batch[index]} answered ${side.status}`);
      sides.set(batch[index], side);
    });
  }
  return loaded.pairs.filter((pair) => pairComplete(pairRows(sides.get(pair.a.id)!, sides.get(pair.b.id)!)));
}
