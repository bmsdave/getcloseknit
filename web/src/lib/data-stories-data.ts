/**
 * A data story's figures: London's tree (lib/area-pages-data.ts, already cached for the area pages) and the story
 * layer's London value pack (/api/v1/value-packs/{metric}/{period}?region=London), its period from /api/v1/metrics.
 * Both are kept per data release. Demo mode: the fixtures' tiny London.
 */
import type { HierarchyArea } from "./area-pages";
import { loadAreaPages } from "./area-pages-data";
import type { MetricId, ValuePack, ValuePackEntry } from "./contracts";
import { buildStory, type BuiltStory, type DataStory } from "./data-stories";
import { fetchApi, serverDefaults } from "./deployment";
import { getMetric, getValuePack, isFixtureSourceVersion } from "./fixtures";
import type { DataMode } from "./map-state";
import { LONDON_SCOPE } from "./scope-name";
import { releaseDate } from "./seo";

const TIMEOUT_MS = 20_000;

export interface LoadedStory {
  mode: DataMode;
  built: BuiltStory;
  /** The day of the data release that served the figures (dateModified); null in demo. */
  day: string | null;
  /** The layer's period ("2022-12"). */
  period: string | null;
}

type Pack = { entries: ValuePackEntry[]; period: string; releaseId: string | null };

/** One read per release and key; a failed read is forgotten so the next page tries again. */
const held = new Map<string, Promise<unknown>>();
function once<T>(key: string, load: () => Promise<T | null>): Promise<T | null> {
  const hit = held.get(key) as Promise<T | null> | undefined;
  if (hit) return hit;
  const value = load().then((result) => {
    if (result === null) held.delete(key);
    return result;
  }, () => { held.delete(key); return null; });
  // A new release replaces the old one's entries.
  const release = key.split("|")[0];
  for (const old of held.keys()) if (!old.startsWith(`${release}|`)) held.delete(old);
  held.set(key, value);
  return value;
}

async function periods(release: string): Promise<Map<string, string> | null> {
  return once(`${release}|metrics`, async () => {
    const { body } = await fetchApi<{ metrics: { id: string; defaultPeriod?: string }[] }>("/api/v1/metrics", TIMEOUT_MS);
    if (!body?.metrics) return null;
    return new Map(body.metrics.flatMap((metric) => metric.defaultPeriod ? [[metric.id, metric.defaultPeriod] as [string, string]] : []));
  });
}

async function realPack(release: string, metric: MetricId): Promise<Pack | null> {
  const period = (await periods(release))?.get(metric);
  if (!period) return null;
  return once(`${release}|${metric}`, async () => {
    const { body } = await fetchApi<ValuePack & { productReleaseId?: string }>(
      `/api/v1/value-packs/${metric}/${period}?region=${LONDON_SCOPE.code}`, TIMEOUT_MS);
    if (body?.schemaVersion !== "area-value-pack.v1" || !Array.isArray(body.values) || isFixtureSourceVersion(body.sourceVersion)) return null;
    return { entries: body.values, period: body.period, releaseId: body.productReleaseId ?? null };
  });
}

function demoPack(metric: MetricId): Pack {
  const pack = getValuePack(metric, getMetric(metric).defaultPeriod);
  return { entries: pack.values, period: pack.period, releaseId: null };
}

/** The story built from London's areas; null when the evidence service did not answer. */
export async function loadStory(story: DataStory): Promise<LoadedStory | null> {
  const [loaded, defaults] = await Promise.all([loadAreaPages(), serverDefaults()]);
  if (!loaded) return null;
  const release = defaults.served?.productReleaseId ?? "unknown";
  const pack = loaded.mode === "demo" ? demoPack(story.metric) : await realPack(release, story.metric);
  if (!pack) return null;
  const areas: readonly HierarchyArea[] = loaded.index.data.areas;
  return {
    mode: loaded.mode,
    built: buildStory(story, areas, pack.entries),
    day: loaded.mode === "demo" ? null : releaseDate(pack.releaseId ?? release),
    period: pack.period,
  };
}
