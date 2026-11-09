import assert from "node:assert/strict";
import test from "node:test";

import {
  cleanCompareIds, compareHref, compareRow, HOME_NOTE, homesTable, LAST_OFFERED_NOTE, maxCompareColumns, MIXED_PHASE_NOTE, parseCompareQuery, placesTable,
  schoolCompareInput, schoolsTable,
} from "../src/lib/compare-table";
import type { GeographyId } from "../src/lib/contracts";
import { fixtureAreaProfile } from "../src/lib/area-profile-fixture";
import { demoPropertyProfile } from "../src/lib/property-profile-fixture";
import { demoSchoolCard } from "../src/lib/school-card-fixture";
import { DISTANCE_INSUFFICIENT_EXPLANATION } from "../src/lib/school-evidence";

test("a row marks its best value only where better has a direction and the values differ", () => {
  const row = compareRow("Crime", "low", true, [{ text: "62", value: 62 }, { text: "98", value: 98 }, { text: "—", value: null }]);
  assert.deepEqual(row.cells.map((cell) => cell.best), [true, false, false]);
  // v4.5: a longer bar is the better value, so on a lower-is-better row the lowest has the full bar.
  assert.equal(row.cells[0].bar, 1);
  assert.equal(row.cells[1].bar, 62 / 98);
  assert.equal(row.cells[2].bar, null);
  const same = compareRow("Crime", "low", true, [{ text: "5", value: 5 }, { text: "5", value: 5 }]);
  assert.ok(same.cells.every((cell) => !cell.best));
  const plain = compareRow("Type", null, false, [{ text: "Flat", value: null }, { text: "House", value: null }]);
  assert.ok(plain.cells.every((cell) => !cell.best && cell.bar === null));
  // Negative figures get no bar (a bar from zero would mislead).
  assert.ok(compareRow("Progress", "high", true, [{ text: "-0.2", value: -0.2 }, { text: "0.3", value: 0.3 }]).cells.every((cell) => cell.bar === null));
});

test("one kind per link: ids are checked for their kind, once each, at most four", () => {
  assert.deepEqual(cleanCompareIds("places", ["uk:lsoa:E01000001", "uk:lad:E09000001", "uk:lsoa:E01000001", "100001"]),
    ["uk:lsoa:E01000001", "uk:lad:E09000001"]);
  assert.deepEqual(cleanCompareIds("schools", ["100001", "100002", "uk:lsoa:E01000001"]), ["100001", "100002"]);
  assert.equal(cleanCompareIds("homes", ["1", "2", "3", "4", "5"]).length, 4);
  assert.equal(compareHref("schools", ["100001", "100002"]), "/compare?kind=schools&ids=100001,100002");
  assert.equal(compareHref("homes", []), "/compare?kind=homes");
  assert.deepEqual(parseCompareQuery({ kind: "gyms", ids: "uk:lsoa:E01000001,uk:msoa:E02000001" }),
    { kind: "places", ids: ["uk:lsoa:E01000001", "uk:msoa:E02000001"] });
});

test("places side by side: an area and a borough, figures as text, best marked", () => {
  const ids = ["uk:lsoa:E01000001", "uk:lsoa:E01000002"] as GeographyId[];
  const table = placesTable(ids.map((id) => ({ id, profile: fixtureAreaProfile(id, "2025-09") })));
  assert.deepEqual(table.columns.map((column) => column.href), ["/area/lsoa/E01000001", "/area/lsoa/E01000002"]);
  assert.ok(table.rows.length > 0);
  for (const row of table.rows) assert.equal(row.cells.length, 2);
  assert.ok(table.rows.some((row) => row.cells.some((cell) => cell.best)));
  const unknown = placesTable([{ id: "uk:lad:E09000001" as GeographyId, profile: null }]);
  assert.equal(unknown.columns[0].tag, "Borough");
  assert.equal(unknown.rows.length, 0);
});

test("homes side by side: recorded facts and area statistics, never an estimate for a home", () => {
  const profile = demoPropertyProfile("100000000001")?.profile ?? null;
  assert.ok(profile);
  const table = homesTable([{ uprn: "100000000001", profile }, { uprn: "999", profile: null }]);
  assert.equal(table.columns[0].href, "/property/100000000001");
  const labels = table.rows.map((row) => row.label);
  assert.ok(labels.includes("Type"));
  assert.ok(!labels.some((label) => /estimate|worth|value/i.test(label)));
  assert.ok(table.rows.every((row) => row.cells[1].text === "—"));
});

test("England places: ?areas= and old borough ids open, a region frame, level words, a Safety reason (G-E20)", () => {
  assert.deepEqual(parseCompareQuery({ areas: "uk:msoa:E02000562,uk:borough:E08000003" }).ids,
    ["uk:msoa:E02000562", "uk:lad:E08000003"]);
  assert.deepEqual(parseCompareQuery({ ids: "uk:lsoa:E01000001", areas: "uk:lsoa:E01000002" }).ids, ["uk:lsoa:E01000001"]);
  const tile = (available: boolean) => ({
    id: "safety" as const, label: "Safety", section: "safety" as const, topic: "safety", available, value: available ? 50 : null,
    display: available ? "More crime than 53%" : null, standing: available ? 47 : null, regionPercentile: null, extreme: null,
    detail: null, trend: null, period: null,
  });
  const standouts = (region: string, available: boolean) => ({
    schemaVersion: "area-standouts.v1" as const, geographyId: "uk:msoa:E02000562" as GeographyId, verdict: "", tags: [],
    tiles: [tile(available)], caveats: [], rankScope: { code: "E12000002", name: region },
  });
  const table = placesTable([
    { id: "uk:msoa:E02000562" as GeographyId, profile: null, standouts: standouts("London", true) },
    { id: "uk:msoa:E02001089" as GeographyId, profile: null, standouts: standouts("North West", false) },
    { id: "uk:lad:E08000003" as GeographyId, profile: null },
  ]);
  assert.deepEqual(table.columns.map((column) => column.tag), ["Neighbourhood · London", "Neighbourhood · North West", "Council"]);
  const safety = table.rows.find((row) => row.label === "Safety");
  assert.deepEqual(safety?.cells.map((cell) => cell.text), ["More crime than 53%", "No crime data", "—"]);
});

test("schools take six columns (a London application lists six); other kinds stay at four", () => {
  const urns = ["100001", "100002", "100003", "100004", "100005", "100006", "100007"];
  assert.deepEqual(cleanCompareIds("schools", urns), urns.slice(0, 6));
  assert.equal(maxCompareColumns("schools"), 6);
  assert.equal(maxCompareColumns("places"), 4);
  assert.equal(cleanCompareIds("homes", urns).length, 4);
});

const schoolInputs = () => [
  schoolCompareInput("100001", demoSchoolCard("100001")),
  schoolCompareInput("100002", demoSchoolCard("100002")),
  schoolCompareInput("100003", null),
];

test("schools side by side: Ofsted, results against the region, last distance offered by year with each council's source", () => {
  const table = schoolsTable(schoolInputs());
  assert.deepEqual(table.columns.map((column) => column.href), ["/school/100001", "/school/100002", "/school/100003"]);
  assert.equal(table.rows[0].label, "Ofsted");
  assert.deepEqual(table.rows.filter((row) => row.section).map((row) => row.section), ["Results", "Last distance offered"]);
  // A result: the school's figure, the region's median under it, the bar its percentile.
  const results = table.rows.find((row) => row.label === "Expected standard, RWM")!;
  assert.equal(results.cells[0].text, "79%");
  assert.equal(results.cells[0].note, "London 72%");
  assert.equal(results.cells[0].bar, 0.81);
  assert.equal(results.cells[2].text, "—");
  // The newest four years any school has, newest first, on one scale; no "Best" on a cutoff.
  const years = table.rows.filter((row) => /^\d{4}\/\d{2}$/.test(row.label));
  assert.deepEqual(years.map((row) => row.label), ["2026/27", "2025/26", "2024/25", "2023/24"]);
  assert.equal(years[0].cells[0].text, "640 m");
  assert.equal(years[0].cells[1].text, "1.4 km");
  assert.equal(years[3].cells[0].text, "All offered");
  assert.ok(years.every((row) => row.cells.every((cell) => !cell.best && cell.tick === undefined)));
  assert.equal(years[0].cells[1].bar, 1);
  const source = table.rows.find((row) => row.label === "Source")!;
  assert.deepEqual(source.cells.map((cell) => cell.text), ["Westminster City Council", "Islington Council", "—"]);
  assert.ok(source.cells[0].href && source.cells[1].href && !source.cells[2].href);
  // No home yet: no home rows, only the definition under the table.
  assert.ok(!table.rows.some((row) => row.label === "From home" || row.label === "Home inside"));
  // The fixtures hold a primary and a secondary: one line says they measure different things.
  assert.deepEqual(table.notes, [MIXED_PHASE_NOTE, LAST_OFFERED_NOTE]);
});

test("with a home postcode: the straight line from it, a tick on each year's bar, years inside in school-evidence's words", () => {
  const inputs = schoolInputs();
  const home = inputs[0].at!;
  const table = schoolsTable(inputs, home);
  const fromHome = table.rows.find((row) => row.label === "From home")!;
  assert.equal(fromHome.cells[0].text, "0 m");
  // A plain fact, never "best": no Best check on the nearest.
  assert.ok(fromHome.cells.every((cell) => !cell.best));
  assert.equal(fromHome.cells[2].text, "—");
  const year = table.rows.find((row) => row.label === "2026/27")!;
  assert.equal(year.cells[0].tick, 0);
  assert.ok(year.cells[1].tick! > 0 && year.cells[1].tick! <= 1);
  // The fixture's oldest shown year is "All offered" (no distance): three published years, home inside all three.
  const inside = table.rows.find((row) => row.label === "Home inside")!;
  assert.equal(inside.cells[0].text, "3 of 3 years");
  assert.equal(inside.cells[2].text, "—");
  assert.deepEqual(table.notes, [MIXED_PHASE_NOTE, LAST_OFFERED_NOTE, HOME_NOTE, DISTANCE_INSUFFICIENT_EXPLANATION]);
  // Never eligibility, a chance or a promise in a cell.
  const texts = table.rows.flatMap((row) => [row.label, ...row.cells.flatMap((cell) => [cell.text, cell.note ?? ""])]);
  assert.ok(texts.every((text) => !/eligib|guarantee|chance|likely|will get|catchment/i.test(text)));
});

test("home inside: councils measuring differently across years say so instead of counting", () => {
  const input = { ...schoolCompareInput("100003", null), at: [-0.1, 51.5] as [number, number], offered: {
    council: "Camden Council", sourceUrl: "https://example.org/camden", rows: [
      { year: "2026/27", metres: 900, text: "900 m", method: "straight line" },
      { year: "2025/26", metres: 800, text: "800 m", method: "walking route" },
    ],
  } };
  const table = schoolsTable([input], [-0.1, 51.5]);
  assert.equal(table.rows.find((row) => row.label === "Home inside")!.cells[0].text, "Rules differ");
});

test("a small cohort's result shows its figure and the card's reason, as the school page does", () => {
  const card = demoSchoolCard("100001")!;
  const reason = "Small cohort: 12 pupils in 2024/25 (under 30)";
  const small = {
    ...card,
    kpis: card.kpis.map((kpi, index) => (index === 0 ? { ...kpi, cohortSize: 12, percentile: null, score10: null, missingReason: reason } : kpi)),
  };
  const table = schoolsTable([schoolCompareInput("100001", small), schoolCompareInput("100002", demoSchoolCard("100002"))]);
  const row = table.rows.find((entry) => entry.label === card.kpis[0].label)!;
  assert.equal(row.cells[0].text, card.kpis[0].valueText);
  assert.equal(row.cells[0].note, `London 72% · ${reason}`);
  assert.equal(row.cells[0].bar, null);
  assert.equal(row.cells[0].best, false);
  // A result the card has no figure for stays out ("—").
  const none = {
    ...card,
    kpis: card.kpis.map((kpi, index) => (index === 0
      ? { ...kpi, value: null, valueText: "Not enough data", percentile: null, missingReason: "No results published" } : kpi)),
  };
  assert.equal(schoolCompareInput("100001", none).results.some((result) => result.measure === card.kpis[0].measure), false);
});

test("primary and secondary schools in one table: a one-line note says they measure different things", () => {
  const [primary, secondary] = schoolInputs();
  assert.deepEqual([primary.tag, secondary.tag], ["Primary", "Secondary"]);
  assert.ok(schoolsTable([primary, secondary]).notes!.includes(MIXED_PHASE_NOTE));
  assert.ok(!schoolsTable([primary, { ...secondary, tag: "Primary" }]).notes!.includes(MIXED_PHASE_NOTE));
});
