/**
 * Server only. A My match ranking's scores (lib/match-rankings.ts): POST /api/v1/matches over London's
 * neighbourhoods in real mode, the preview scorer in demo. The API's answer is 6–8 MB and the same for every
 * visitor, so its slim form is kept in this process for MATCH_RANKING_TTL_MS; only a good answer is kept.
 */
import type { MatchPack } from "./contracts";
import { evidenceServiceUrl, clientHeaders } from "./evidence-service";
import { buildMatchPack } from "./matching";
import { matchRankingProfile, slimMatchPack, type MatchRanking, type MatchRankingPack } from "./match-rankings";
import { LONDON_REGION } from "./scope-name";
import { currentRender, renderHeaders } from "./server-render";

const MATCH_RANKING_TTL_MS = 60 * 60 * 1000;
const MATCH_TIMEOUT_MS = 30_000;

export interface LoadedMatchRanking {
  /** 200 with a pack; the API's status otherwise (503 unreachable). */
  status: number;
  pack: MatchRankingPack | null;
}

const held = new Map<string, { at: number; read: Promise<LoadedMatchRanking> }>();

async function viewer(): Promise<Record<string, string>> {
  try {
    const { headers } = await import("next/headers");
    return { ...clientHeaders(await headers()), ...renderHeaders(currentRender()) };
  } catch {
    return {};
  }
}

async function readRanking(ranking: MatchRanking): Promise<LoadedMatchRanking> {
  const base = evidenceServiceUrl();
  if (!base) return { status: 200, pack: slimMatchPack(ranking, buildMatchPack(matchRankingProfile(ranking))) };
  try {
    const response = await fetch(`${base}/api/v1/matches?regions=${LONDON_REGION}`, {
      method: "POST",
      headers: { accept: "application/json", "content-type": "application/json", ...(await viewer()) },
      body: JSON.stringify(matchRankingProfile(ranking)),
      signal: AbortSignal.timeout(MATCH_TIMEOUT_MS),
      cache: "no-store",
    });
    if (!response.ok) return { status: response.status, pack: null };
    const pack = await response.json() as MatchPack;
    return Array.isArray(pack?.values) ? { status: 200, pack: slimMatchPack(ranking, pack) } : { status: 502, pack: null };
  } catch {
    return { status: 503, pack: null };
  }
}

export function loadMatchRanking(ranking: MatchRanking): Promise<LoadedMatchRanking> {
  const hit = held.get(ranking.slug);
  if (hit && Date.now() - hit.at < MATCH_RANKING_TTL_MS) return hit.read;
  const read = readRanking(ranking).then((loaded) => {
    if (loaded.status !== 200) held.delete(ranking.slug);
    return loaded;
  });
  held.set(ranking.slug, { at: Date.now(), read });
  return read;
}
