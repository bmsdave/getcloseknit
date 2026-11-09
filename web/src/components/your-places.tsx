"use client";

import Link from "next/link";

import { nearestLine, placesByPriority, routablePlaces, type AreaCommute } from "@/lib/commute";
import type { GeographyId, PreferenceProfile } from "@/lib/contracts";
import { londonOnlyWords } from "@/lib/coverage-reason";
import { flightRowValue } from "@/lib/flights";
import { flightPlaceName } from "@/lib/match-words";

import { KeyNumbers, SectionFrame, type KeyRow } from "./area-section-frame";
import { GoogleRoute } from "./google-route";
import { usePageTailor } from "./page-tailor";
import { useTailor } from "./tailor-card";

/**
 * The household's kinds of place (the nearest gym, park, M&S, a top school), each with its nearest match and
 * walk: Local places' own rows (added for them, ▸), in priority order. Pinned addresses are Getting around's trips.
 */
export function nearestRows(profile: PreferenceProfile, commute: AreaCommute | null): KeyRow[] {
  return placesByPriority(profile).filter((place) => !["point", "any-of", "flight"].includes(place.target.kind)).flatMap((place) => {
    const line = nearestLine(commute?.places.find((entry) => entry.placeId === place.id), place.mode);
    return line ? [{ term: place.label, value: line, mine: true, testId: "your-place" }] : [];
  });
}

/**
 * The household's pinned addresses, door to door (added for them, ▸), #1 first. Once the times are in, a place with
 * no time in its own mode still has its row (another mode's time, or "no time yet"): the #1 place is never left out.
 */
export function tripRows(profile: PreferenceProfile, commute: AreaCommute | null, geographyId?: GeographyId): KeyRow[] {
  const routable = new Set(routablePlaces(profile.places).map((place) => place.id));
  const places = placesByPriority(profile).filter((place) => routable.has(place.id));
  // Times are a neighbourhood's (LSOA's): a wider area's page says so rather than drop the place (G-E14).
  if (geographyId && !geographyId.startsWith("uk:lsoa:")) {
    return places.map((place) => ({ term: place.label, value: "Times per neighbourhood", mine: true, testId: "trip-row" }));
  }
  if (!commute) return [];
  return places.map((place) => {
    const routed = commute.places.find((entry) => entry.placeId === place.id);
    const own = routed?.modes[place.mode]?.minutes ?? undefined;  // null = untimed (over the cap, outside London)
    const other = own === undefined ? (["transit", "cycle", "walk", "car"] as const).find((mode) => routed?.modes[mode]?.minutes != null) : undefined;
    const route = routed?.routes?.[0];
    // The example route starts from the wider neighbourhood's centre while the minutes are from
    // this area: label its changes as a typical route (#163).
    const changes = place.mode === "transit" && own !== undefined && route
      ? ` · ${route.transfers === 0 ? "no changes" : `${route.transfers} change${route.transfers > 1 ? "s" : ""}`} (typical route)` : "";
    // No hub near the place: the minutes My match scores it with (the row's 12′), said as an estimate.
    const estimate = routed?.estimate ? " · estimate" : "";
    // Approximate minutes (a nearest-of-a-kind walk) read "≈"; a pinned place's estimate says so in words.
    const shown = own !== undefined ? place.mode : other;
    const about = shown && !routed?.estimate && routed?.modes[shown]?.confidence === "approximate" ? "≈ " : "";
    const value = own !== undefined ? `${about}${Math.round(own)} min${changes}${estimate}`
      : other ? `${about}${Math.round(routed!.modes[other]!.minutes!)} min ${MODE_WORDS[other]}${estimate}`
      // Over two hours door to door: out of reach, as My match counts it.
      : routed?.modes[place.mode]?.capped ? "Over 2 h"
      // The routing (TfL timetables) is London's alone: My match's minutes there are marked est. (G-E14).
      : routed?.reason ? londonOnlyWords("Door to door") : "No time yet";
    // Google's own route, from the area's routing point in the place's mode: a check, never our minutes.
    const after = routed?.googleMapsUrl
      ? <GoogleRoute url={routed.googleMapsUrl} embedUrl={routed.googleEmbedUrl} place={place.label} /> : undefined;
    return { term: place.label, value, mine: true, testId: "trip-row", after };
  });
}

const MODE_WORDS = { transit: "by public transport", cycle: "by bike", walk: "on foot", car: "by car" } as const;

/**
 * Flights to places (board "Flights · direct"): "Palma · 1 h 20 to Gatwick · direct, all year · ≈ 5 h 40 door to
 * Palma". Minutes are to the airport, as My match scores them; the door line is only a line.
 */
export function flightRows(profile: PreferenceProfile, commute: AreaCommute | null): KeyRow[] {
  if (!commute) return [];
  return placesByPriority(profile).filter((place) => place.target.kind === "flight").flatMap((place) => {
    const name = flightPlaceName({ ...place, kind: "place" });
    const value = flightRowValue(commute.places.find((entry) => entry.placeId === place.id)?.flight, name);
    return value ? [{ term: name, value, mine: true, testId: "flight-row" }] : [];
  });
}

/** The places page's last section: the household's pinned places from this area, or a way to pin one. */
export function YourPlaces({ geographyId }: { geographyId: GeographyId }) {
  const { profile } = useTailor();
  const { commute } = usePageTailor(geographyId, profile);
  const rows = [...tripRows(profile, commute, geographyId), ...flightRows(profile, commute), ...nearestRows(profile, commute)];
  const pinned = (profile.places ?? []).length;
  return (
    <SectionFrame id="your-places" title="Your places" icon="pin"
      headline={pinned > 0 ? `${pinned} pinned` : null}>
      {rows.length > 0
        ? <KeyNumbers testId="your-places-rows" rows={rows} />
        : <p className="area-section__status" data-testid="your-places-empty">{pinned > 0 ? "No trips from here yet." : "No places pinned yet."}</p>}
      <Link className="area-section__more" href="/?layer=personal-match" data-testid="pin-a-place">Pin a place <span aria-hidden="true">→</span></Link>
    </SectionFrame>
  );
}
