import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";

import type { AreaCommute } from "../src/lib/commute";
import { topGoogleRoute } from "../src/lib/commute";
import type { PreferenceProfile } from "../src/lib/contracts";
import { DEFAULT_PROFILE } from "../src/lib/fixtures";
import { KeyNumbers } from "../src/components/area-section-frame";
import { GoogleRoute } from "../src/components/google-route";
import { tripRows } from "../src/components/your-places";

// Board "Google route": Google's own route as a check beside our minutes, never stored or ranked by.
const MAPS = "https://www.google.com/maps/dir/?api=1&origin=51.530000,-0.120000&destination=51.535300,-0.124600&travelmode=transit";
const EMBED = "https://www.google.com/maps/embed/v1/directions?key=test&origin=51.530000,-0.120000&destination=51.535300,-0.124600&mode=transit";

const profile: PreferenceProfile = {
  ...structuredClone(DEFAULT_PROFILE),
  places: [
    { id: "work", label: "Work", target: { kind: "point", latitude: 51.5353, longitude: -0.1246 }, mode: "transit", targetMinutes: 30, weight: 5, must: false },
    { id: "gym", label: "Gym", target: { kind: "point", latitude: 51.52, longitude: -0.1 }, mode: "cycle", targetMinutes: 20, weight: 3, must: false },
  ],
};

const commute = (extra: Partial<AreaCommute["places"][number]> = {}): AreaCommute => ({
  schemaVersion: "area-commute.v1", geographyId: "uk:lsoa:E01000001", network: { id: "n" }, caveats: [], places: [
    { placeId: "work", label: "Work", hub: null, routes: [], paths: {}, googleMapsUrl: MAPS, googleEmbedUrl: null,
      modes: { transit: { minutes: 31, range: [28, 35], confidence: "timetable" } }, ...extra },
    { placeId: "gym", label: "Gym", hub: null, routes: [], paths: {}, googleMapsUrl: MAPS.replace("transit", "bicycling"),
      modes: { cycle: { minutes: 14, range: [14, 14], confidence: "routed" } } },
  ],
});

test("each trip row links Google's exact route in a new tab; London's minutes stay plain", () => {
  const rows = tripRows(profile, commute());
  assert.deepEqual(rows.map((row) => row.value), ["31 min", "14 min"]);
  const html = renderToStaticMarkup(createElement(KeyNumbers, { rows, testId: "t" }));
  assert.equal(html.split("Exact route in Google").length - 1, 2);
  assert.match(html, /href="https:\/\/www\.google\.com\/maps\/dir\/\?api=1&amp;origin=51\.530000,-0\.120000&amp;destination=51\.535300,-0\.124600&amp;travelmode=transit"/);
  assert.match(html, /target="_blank" rel="noopener noreferrer"/);
  // Flag off (no embed URL): the link only.
  assert.doesNotMatch(html, /Show Google route|<iframe/);
});

test("approximate minutes read ≈; an estimate keeps its own word", () => {
  const approximate = commute({ modes: { transit: { minutes: 52, range: [45, 60], confidence: "approximate" } } });
  assert.equal(tripRows(profile, approximate)[0].value, "≈ 52 min");
  const estimate = commute({ estimate: true, modes: { transit: { minutes: 12, range: [12, 12], confidence: "approximate" } } });
  assert.equal(tripRows(profile, estimate)[0].value, "12 min · estimate");
  // No link from the API (no area point): no Google line.
  assert.equal(tripRows(profile, commute({ googleMapsUrl: null }))[0].after, undefined);
});

test("with the embed flag on, the frame is created only after the click", () => {
  const html = renderToStaticMarkup(createElement(GoogleRoute, { url: MAPS, embedUrl: EMBED, place: "Work" }));
  assert.match(html, />Show Google route</);
  assert.doesNotMatch(html, /<iframe|embed\/v1/);
  const source = readFileSync(new URL("../src/components/google-route.tsx", import.meta.url), "utf8");
  // One panel open on the page at a time, captioned as Google's time, with a Hide.
  assert.match(source, /openId === id/);
  assert.match(source, /Google, leaving now · its time, not ours/);
  assert.match(source, />Hide</);
});

test("My match's card links the #1 place only, with no panel", () => {
  assert.deepEqual(topGoogleRoute(profile, commute()), { placeId: "work", url: MAPS });
  // The #1 place has no link: never the #2 place's instead.
  assert.equal(topGoogleRoute(profile, commute({ googleMapsUrl: null })), null);
  assert.equal(topGoogleRoute(profile, null), null);
  const overlays = readFileSync(new URL("../src/components/match/match-overlays.tsx", import.meta.url), "utf8");
  const popup = overlays.slice(overlays.indexOf("export function fitPopup"), overlays.indexOf("/** True once the map is zoomed"));
  assert.match(popup, /row\.id === `place:\$\{google\.placeId\}`/);
  assert.match(popup, /target="_blank" rel="noopener noreferrer"/);
  assert.doesNotMatch(popup, /iframe|Show Google route/);
});

test("privacy page names click-to-load Google", () => {
  const privacy = readFileSync(new URL("../src/app/privacy/page.tsx", import.meta.url), "utf8");
  assert.match(privacy, /Google Maps loads only when you click/);
});
