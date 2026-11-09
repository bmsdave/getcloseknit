import type { PostcodeLookup } from "./postcode-search";

/** The schools comparison's home (lib/home-point.ts). No React here: the server route imports it too. */
export interface HomePoint {
  postcode: string;
  /** [lon, lat] */
  at: [number, number];
}

/** A postcode lookup as a home point; null without a centre. */
export function homePointFromLookup(found: PostcodeLookup | null): HomePoint | null {
  if (!found || found.longitude === null || found.latitude === null) return null;
  return { postcode: found.postcode, at: [found.longitude, found.latitude] };
}
