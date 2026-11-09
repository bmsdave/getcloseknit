import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

// The MCP Apps widget (ChatGPT, Claude) is one HTML file with an inline script. Run that script with a
// minimal DOM stand-in and call its renderers on find_areas payloads as /mcp sends them.
const html = readFileSync(new URL("../../api/area_api/widgets/home-search.html", import.meta.url), "utf8");
const script = html.slice(html.indexOf("<script>") + "<script>".length, html.lastIndexOf("</script>"));

function widget() {
  const element = () => ({ style: { setProperty() {} }, dataset: {}, classList: { toggle() {} },
    addEventListener() {}, append() {}, insertAdjacentHTML() {} });
  const document = { documentElement: element(), body: element(), head: element(),
    getElementById: () => null, createElement: element, addEventListener() {} };
  const context = vm.createContext({ window: { addEventListener() {}, parent: { postMessage() {} }, open() {} },
    document, ResizeObserver: class { observe() {} }, URL, Blob, console });
  vm.runInContext(script, context);
  return context as unknown as { shortlist: (envelope: unknown) => string };
}

// One area of a ChatGPT run on 2026-10-30 (safety first, work near King's Cross), as /mcp returned it.
const envelope = {
  schemaVersion: "tool-find-areas.v1",
  value: {
    market: "buy", maxBudget: 900000, bedrooms: 3, rankBasis: "standing",
    profile: { criteria: [
      { kind: "range", layer: "crime", scale: "percentile", max: 50, softMax: 75, must: false },
      { kind: "budget", must: false },
      { kind: "place", id: "king-s-cross-work", label: "King's Cross work", mode: "transit", targetMinutes: 30, must: false },
    ] },
    areas: [{
      rank: 1, geographyId: "E02000377", name: "Hornchurch", title: "Hornchurch · RM11", borough: "Havering",
      outcodes: ["RM11"], score: 0, standing: 89.7, meets: "2 of 3", estimatedPrice: 390000, budgetFit: "within",
      factors: [
        { factorId: "range:crime", rawValue: 11.73, unit: "per 1,000", fit: 1, fitKind: "in" },
        { factorId: "affordability", rawValue: 390000, unit: "£ ballpark", fit: 1, fitKind: "in" },
        { factorId: "place:king-s-cross-work", rawValue: 67.4, unit: "minutes", fit: 0, fitKind: "out" },
        { factorId: "range:station-access", rawValue: 9.6, unit: "minutes", fit: 0.6, fitKind: "edge" },
      ],
    }],
  },
};

test("shortlist cards name criteria in words, never by their range: or place: ids", () => {
  const card = widget().shortlist(envelope);
  assert.doesNotMatch(card, /Range:|range:|place:/);
  assert.match(card, /Crime <b>12\/1,000<\/b>/);
  assert.match(card, /Station <b>~10 min<\/b>/);
  assert.match(card, /King(&#39;|')s Cross work <b>over an hour<\/b>/);
  assert.doesNotMatch(card, /£ ballpark/);
});

test("each fact is toned by its fit, so a missed commute shows as weak", () => {
  const card = widget().shortlist(envelope);
  assert.match(card, /class="fact good">Crime/);
  assert.match(card, /class="fact weak">King/);
  assert.match(card, /class="fact ok">Station/);
});

test("cards rank by standing and say how many criteria they meet, not the raw score", () => {
  const card = widget().shortlist(envelope);
  assert.doesNotMatch(card, /score 0/);
  assert.match(card, /standing 90/);
  assert.match(card, /meets 2 of 3/);
});

test("find_areas levels render as plain lists above the cards, chips built from f and factOrder", () => {
  const item = { id: "uk:lad:E09000031", name: "Waltham Forest", fits: 38, total: 144, price: [585000, 745000],
    band: [31, 7], f: { cr: [61, 6], "king-s-cross-work": [34, 7, "md"], pt: [1.4] } };
  const value = { ...envelope.value, factOrder: ["king-s-cross-work", "cr", "pt"],
    defs: { cr: { unit: "/1k", ref: 78 }, "king-s-cross-work": { unit: "min", ref: 47 }, pt: { unit: "%" } },
    levels: [{ level: "lad", label: "Boroughs", items: [item] },
      { level: "msoa", label: "Neighbourhoods", items: [{ ...item, id: "uk:msoa:E02000898", name: "Highams Park",
        near: "Highams Park", outcode: "E4", lad: "Waltham Forest" }] },
      { level: "lsoa", label: "Areas", in: "areas" }],
    standouts: [{ id: "uk:lsoa:E01003520", name: "Forest Gate North · E7", lad: "Newham", price: 655000,
      band: "within", f: { cr: [64, 6] } }],
    nearby: { id: "uk:lad:E07000072", name: "Epping Forest", fits: 31, total: 78 } };
  const html = widget().shortlist({ ...envelope, value });
  assert.match(html, /<h4>Boroughs<\/h4>/);
  assert.match(html, /38 of 144 fit/);
  assert.match(html, /around Highams Park · E4 · Waltham Forest/);
  assert.match(html, /King(&#39;|')s Cross work <b>34 min<\/b> 7\/10 \(47 min\)/);
  assert.match(html, /class="fact ok">crime <b>61<\/b> 6\/10 \(78\)/);
  assert.match(html, /data-say="Show me areas in Highams Park \(E4\)\."/);
  assert.match(html, /Also worth a look/);
  assert.match(html, /Just outside: Epping Forest, 31 of 78 fit/);
  assert.ok(html.indexOf("Boroughs") < html.indexOf('class="rank"'));
});

test("a shortlist without levels draws no lists", () => {
  assert.doesNotMatch(widget().shortlist(envelope), /<h4>|Also worth a look/);
});
