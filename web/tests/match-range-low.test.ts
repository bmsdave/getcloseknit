import assert from "node:assert/strict";
import test from "node:test";

import type { GeographyId, MatchCriterion, PreferenceProfile } from "../src/lib/contracts";
import { DEFAULT_PROFILE } from "../src/lib/fixtures";
import { contractProfile, scorePack, type EvidenceRow } from "../src/lib/match-model";
import { addCriterion, cutCounts, freshSearch, rescore } from "../src/lib/match-search";

// 2026-11-09 (F1): East Village to Clifton St, 48 modelled (range 38-59), TfL 40, a 45-minute Must. The API keeps the
// area, unverified (withinRangeLow); the client's own re-score must not drop it again.
const office = (targetMinutes: number): MatchCriterion => ({
  kind: "place", id: "office", label: "Clifton St", target: { kind: "point", latitude: 51.524001, longitude: -0.081165 },
  mode: "transit", targetMinutes, must: true,
});

function search(targetMinutes: number): PreferenceProfile {
  return addCriterion(freshSearch(structuredClone(DEFAULT_PROFILE)), office(targetMinutes));
}

const row = (id: string, minutes: number, rangeLow: number): EvidenceRow => ({
  geographyId: id as GeographyId, name: id, factorId: "place:office", rawValue: minutes, unit: "minutes",
  carrierGeographyId: id as GeographyId, quality: "observed", sourceVersion: "src-tfl-timetables-test", rangeLow,
});

const rows = [row("uk:lsoa:E01000004", 48, 38), row("uk:lsoa:E01000005", 66, 56), row("uk:lsoa:E01000006", 30, 30)];
const byId = (pack: ReturnType<typeof rescore>, id: string) => pack.values.find((result) => result.geographyId === id)!;

test("a Must the median misses but the range's quick end meets stays in through a client re-score", () => {
  const profile = search(45);
  const pack = scorePack(contractProfile(profile), rows);
  const kept = byId(pack, "uk:lsoa:E01000004");
  const office = kept.components.find((component) => component.factorId === "place:office")!;
  assert.equal(kept.excluded, false);
  assert.equal(office.withinRangeLow, true);
  assert.equal(office.rawValue, 48); // the median is still what is shown
  assert.equal(byId(pack, "uk:lsoa:E01000005").excluded, true); // its quick end misses too

  const again = rescore(pack, profile);
  assert.equal(byId(again, "uk:lsoa:E01000004").excluded, false);
  assert.equal(byId(again, "uk:lsoa:E01000005").excluded, true);
  assert.equal(cutCounts(again).get("place:office"), 1); // only the area whose range misses is cut

  // A tighter limit than the quick end (38 > 35) cuts it on the client too.
  const tighter = rescore(pack, search(35));
  assert.equal(byId(tighter, "uk:lsoa:E01000004").excluded, true);
});
