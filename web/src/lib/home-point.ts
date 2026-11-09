import { useSyncExternalStore } from "react";

import { homePointFromLookup, type HomePoint } from "./home-point-lookup";
import { isPostcodeQuery } from "./postcode-search";

/**
 * Home on the schools comparison: the postcode a parent typed and its centre, kept on this device only
 * (never in a link, so Share leaves it out). Distances from it are straight lines from the postcode's
 * centre, never a council's own measure.
 */
export const HOME_POINT_KEY = "close-knit.home-point.v1";
const HOME_POINT_SCHEMA = "home-point.v1";
const CHANGE_EVENT = "close-knit:home-point-change";

export { homePointFromLookup, type HomePoint };

/** The stored point, or null when there is none or it is not one. */
export function parseHomePoint(raw: string | null): HomePoint | null {
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw) as { schemaVersion?: unknown; postcode?: unknown; at?: unknown } | null;
    const at = parsed?.at;
    if (parsed?.schemaVersion !== HOME_POINT_SCHEMA || typeof parsed.postcode !== "string" || !isPostcodeQuery(parsed.postcode)) return null;
    if (!Array.isArray(at) || at.length !== 2 || !at.every((n) => typeof n === "number" && Number.isFinite(n))) return null;
    return { postcode: parsed.postcode, at: [at[0], at[1]] };
  } catch {
    return null;
  }
}

function readRaw(): string | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage.getItem(HOME_POINT_KEY);
  } catch {
    return null;
  }
}

/** Keeps the point on this device (null forgets it); false when storage is blocked. */
export function saveHomePoint(point: HomePoint | null): boolean {
  try {
    if (point) window.localStorage.setItem(HOME_POINT_KEY, JSON.stringify({ schemaVersion: HOME_POINT_SCHEMA, ...point }));
    else window.localStorage.removeItem(HOME_POINT_KEY);
  } catch {
    return false;
  }
  window.dispatchEvent(new Event(CHANGE_EVENT));
  return true;
}

/** Our own route that turns a postcode into its centre (it asks postcodes.io server-side). */
export const HOME_POINT_ROUTE = "/api/v1/home-point";


/**
 * A typed postcode's centre, or null when it is not a postcode or not found. The browser asks only this site
 * (the postcode in a POST body), never a third party.
 */
export async function findHomePoint(query: string, fetchImpl: typeof fetch = fetch): Promise<HomePoint | null> {
  if (!isPostcodeQuery(query)) return null;
  try {
    const response = await fetchImpl(HOME_POINT_ROUTE, {
      method: "POST", headers: { accept: "application/json", "content-type": "application/json" },
      body: JSON.stringify({ postcode: query.trim() }),
    });
    if (!response.ok) return null;
    const body = await response.json() as { postcode?: unknown; at?: unknown };
    return parseHomePoint(JSON.stringify({ schemaVersion: HOME_POINT_SCHEMA, postcode: body.postcode, at: body.at }));
  } catch {
    return null;
  }
}

let cacheRaw: string | null = null;
let cache: HomePoint | null = null;

function snapshot(): HomePoint | null {
  const raw = readRaw();
  if (raw !== cacheRaw) {
    cacheRaw = raw;
    cache = parseHomePoint(raw);
  }
  return cache;
}

function subscribe(onChange: () => void): () => void {
  for (const event of [CHANGE_EVENT, "storage"]) window.addEventListener(event, onChange);
  return () => {
    for (const event of [CHANGE_EVENT, "storage"]) window.removeEventListener(event, onChange);
  };
}

/** The home point, live; null on the server and until one is given. */
export function useHomePoint(): HomePoint | null {
  return useSyncExternalStore(subscribe, snapshot, () => null);
}
