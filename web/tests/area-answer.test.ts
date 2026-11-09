import assert from "node:assert/strict";
import test from "node:test";

import { areaFaq, areaIntro, buildAreaAnswer, postcodeFaq, rankUnits, type PostcodeFaqInput } from "../src/lib/area-answer";
import { buildIndex, faqJsonLd, type AreaPagesData, type HierarchyArea } from "../src/lib/area-pages";
import { browseAreas, busiestAreas } from "../src/lib/browse-areas";
import { carrierOfId, type GeographyId, type ValuePackEntry } from "../src/lib/contracts";
import { REGIONS } from "../src/lib/scope-name";
import type { AreaStandouts, StandoutTile, StandoutTileId } from "../src/lib/standouts";

function tile(id: StandoutTileId, fields: Partial<StandoutTile>): StandoutTile {
  return {
    id, label: id, section: "price", topic: id, available: true, value: null, display: null, standing: null,
    regionPercentile: null, extreme: null, detail: null, trend: null, period: null, coverage: null, ...fields,
  };
}

function standouts(tiles: StandoutTile[], region = { code: "E12000007", name: "London" }, carrier: "lad" | "msoa" = "msoa"): AreaStandouts {
  return { schemaVersion: "area-standouts.v1", geographyId: "uk:msoa:E02000910", carrier, verdict: "", tags: [], tiles, rankScope: region, caveats: [] };
}

// Walthamstow Central (E02000910) as the live API served it: every tile with a value and a London standing.
const STRONG = standouts([
  tile("price", { value: 8000, display: "£8,000/m²", regionPercentile: 75, trend: { percent: 4.1, years: 1 }, period: "2026-08" }),
  tile("safety", { value: 77.5, display: "More crime than 54%", standing: 46, period: "2026-08" }),
  tile("schools", { value: 23, display: "23 within 1.5 km", standing: 84, detail: "2 Outstanding" }),
  tile("station-walk", { value: 9, display: "9 min median", standing: 63, detail: "typical walk" }),
  tile("nature", { value: 41, display: "41% green", standing: 29 }),
]);

// Cambridge (E07000008): ranks among East of England's councils, green space London-only, no walk rank.
const MIXED = standouts([
  tile("price", { value: 5700, display: "£5,700/m²", regionPercentile: 92, trend: { percent: -1.3, years: 1 }, period: "2026-08" }),
  tile("safety", { value: 94.2, display: "More crime than 86%", standing: 14, period: "2026-08" }),
  tile("schools", { value: 34, display: "34 state schools", standing: 74, detail: "1 Outstanding" }),
  tile("station-walk", { value: 25, display: "25 min median", standing: null, detail: "typical walk" }),
  tile("nature", { available: false, coverage: "london-only" }),
], { code: "E12000006", name: "East of England" }, "lad");

test("a strong area's answer: every fact with its London rank and source, no verdict word", () => {
  const answer = buildAreaAnswer("Walthamstow Central", STRONG, "msoa");
  assert.equal(answer.question, "Is Walthamstow Central a good place to live?");
  assert.equal(answer.lead,
    "More crime than 54% of London's areas, prices up 4.1% in a year, 23 schools within 1.5 km (2 Outstanding), and a 9-minute typical walk to a station.");
  assert.equal(answer.asOf, "2026-08", "the newest month behind the line's figures");
  const fact = (id: string) => answer.facts.find((entry) => entry.id === id)!;
  assert.equal(fact("crime").value, "77.5 crimes per 1,000 residents a year");
  assert.equal(fact("price").value, "£8,000 per m², up 4.1% in a year");
  assert.equal(fact("price").rank, "pricier than 75% of London's areas");
  assert.equal(fact("schools").rank, "primaries nearby stronger than in 84% of London's areas");
  assert.equal(fact("green").rank, "less green than 71% of London's areas");
  assert.equal(fact("commute").rank, "a shorter walk than 63% of London's areas");
  assert.ok(answer.facts.every((entry) => entry.missing === null));
  assert.equal(answer.rankNote, "Ranks among London's areas.");
  assert.equal(answer.sources.length, 5);
  assert.match(answer.sources.join(" "), /police\.uk, 12 months to August 2026/);
  assert.match(answer.sources.join(" "), /never a home's value/);
  assert.match(answer.sources.join(" "), /Powered by TfL Open Data/);
  const words = JSON.stringify(answer).toLowerCase();
  for (const verdict of ["good place", "great", "nice", "safe area", "recommend", "best"]) {
    assert.ok(!words.replace("is walthamstow central a good place to live?", "").includes(verdict), verdict);
  }
});

test("a mixed area's answer: regional council ranks, and the rows we can't fill say why", () => {
  const answer = buildAreaAnswer("Cambridge", MIXED, "lad");
  assert.equal(answer.lead, "More crime than 86% of East of England's councils, prices down 1.3% in a year, 34 state schools (1 Outstanding), and a 25-minute typical walk to a station.");
  const fact = (id: string) => answer.facts.find((entry) => entry.id === id)!;
  assert.equal(fact("green").value, null);
  assert.equal(fact("green").missing, "Not published outside London yet");
  assert.equal(fact("commute").value, "25 min walk to a station");
  assert.equal(fact("commute").rank, null);
  assert.equal(fact("commute").missing, "No East of England rank yet");
  assert.equal(answer.rankNote, "Ranks among East of England's councils.");
  assert.ok(!answer.sources.some((source) => /Sentinel|TfL/.test(source)));
  assert.equal(rankUnits("lad", "London"), "London's boroughs");
  assert.equal(rankUnits("lsoa", "North West"), "North West's neighbourhoods");
});

test("missing data: no standouts is no lead, every row says so, and the FAQ leaves the questions out", () => {
  const answer = buildAreaAnswer("Nowhere", null, "lsoa");
  assert.equal(answer.lead, null);
  assert.equal(answer.asOf, null);
  assert.equal(answer.facts.length, 5);
  assert.ok(answer.facts.every((entry) => entry.value === null && entry.missing === "No figure for this area yet"));
  assert.deepEqual(answer.sources, []);
  assert.deepEqual(areaFaq("Nowhere", null, "lsoa"), []);
  assert.equal(areaIntro(null, "lsoa"), null);
  // A neighbourhood's own station is named, and its walk is no "typical" one.
  const named = standouts([
    tile("station-walk", { value: 3, display: "3 min", standing: 99, detail: "Bank, zone 1", period: "2026-10" }),
    tile("nature", { value: 23, display: "23% green", standing: 10, period: "2027-01" }),
  ]);
  const city = buildAreaAnswer("City", named, "lsoa");
  assert.equal(city.lead, "A 3-minute walk to Bank.");
  assert.equal(city.asOf, "2026-10", "only the sources behind the line date it");
  assert.match(city.sources.join(" "), /OpenStreetMap paths, October 2026\. Powered by TfL/, "each source's month in the sources");
  assert.equal(areaIntro(named, "lsoa"), "Bank station is a 3-minute walk.");
  // A Nature tile that is the walk to a reserve says so, never "% green".
  const reserve = standouts([tile("nature", { value: 6, display: "Reserve 6 min", standing: 58, detail: "St James's Park" })]);
  const green = buildAreaAnswer("City", reserve, "lsoa").facts.find((entry) => entry.id === "green")!;
  assert.equal(green.value, "Nature reserve 6 min walk");
  assert.equal(green.detail, "St James's Park");
  assert.equal(areaFaq("City", reserve, "lsoa")[0].answer, "Nature reserve 6 min walk to St James's Park; greener than 58% of London's neighbourhoods.");
});

test("intros carry the page's own figures", () => {
  assert.equal(areaIntro(MIXED, "lad", 68.2),
    "Homes here sell for a typical £5,700 per m², down 1.3% in a year. Police record 94.2 crimes per 1,000 people a year (East of England 68.2), and there are 34 state schools.");
  assert.equal(areaIntro(STRONG, "msoa"),
    "Homes here sell for a typical £8,000 per m², up 4.1% in a year. 23 schools within 1.5 km. The typical home is a 9-minute walk from a station.");
});

test("area FAQ: 3–5 questions each leading with its figure, valid FAQPage JSON-LD for exactly them", () => {
  const faq = areaFaq("Walthamstow Central", STRONG, "msoa");
  assert.deepEqual(faq.map((item) => item.id), ["safety", "price", "schools", "station", "green"]);
  assert.match(faq[0].answer, /^Police recorded about 77\.5 crimes for every 1,000 residents in the 12 months to August 2026; more crime than 54%/);
  assert.match(faq[1].answer, /never a home's value/);
  const cambridge = areaFaq("Cambridge", MIXED, "lad", [{ id: "deprivation", question: "Is Cambridge a deprived area?", answer: "…" }]);
  assert.deepEqual(cambridge.map((item) => item.id), ["safety", "price", "schools", "station", "deprivation"]);
  assert.ok(!cambridge.some((item) => item.id === "green"));
  const parsed = JSON.parse(faqJsonLd(faq));
  assert.equal(parsed["@context"], "https://schema.org");
  assert.equal(parsed["@type"], "FAQPage");
  assert.equal(parsed.mainEntity.length, faq.length);
  parsed.mainEntity.forEach((question: { "@type": string; name: string; acceptedAnswer: { "@type": string; text: string } }, i: number) => {
    assert.equal(question["@type"], "Question");
    assert.equal(question.name, faq[i].question);
    assert.equal(question.acceptedAnswer["@type"], "Answer");
    assert.equal(question.acceptedAnswer.text, faq[i].answer);
  });
});

const POSTCODE: PostcodeFaqInput = {
  postcode: "E17 7QP", areaName: "Walthamstow Central", region: "London",
  lastSale: { price: 780_000, date: "2025-10-14" },
  band: { name: "Walthamstow Central", p25: 720_000, p75: 1_000_000, sales: 45, from: "2025-08", to: "2026-07" },
  crime: { value: 82, regionPercentile: 70 },
  flood: { value: "Very low", detail: "All 37 homes · surface water very low", own: true },
  station: { name: "Walthamstow Queen's Road", distance: "180 m", minutes: 3 },
  schools: { primary: 8, secondary: 2 },
};

test("postcode FAQ: five questions from the page's figures; the price answer never values a home", () => {
  const faq = postcodeFaq(POSTCODE);
  assert.deepEqual(faq.map((item) => item.id), ["price", "safety", "flood", "station", "schools"]);
  assert.match(faq[0].answer, /^The last recorded sale here was £780k, in October 2025\. Across Walthamstow Central, homes sold for a middle half of £720k–£1m from August 2025 to July 2026 \(45 sales\)\./);
  assert.match(faq[0].answer, /We never value a home: these are achieved prices and area price bands only\./);
  assert.match(faq[1].answer, /82 crimes per 1,000 people a year in Walthamstow Central, higher than most of London/);
  assert.match(faq[2].answer, /very low \(all 37 homes · surface water very low\)/);
  assert.equal(faq[3].question, "How far is E17 7QP from a station?");
  const parsed = JSON.parse(faqJsonLd(faq));
  assert.equal(parsed["@type"], "FAQPage");
  assert.equal(parsed.mainEntity.length, 5);
  // Fewer than three answers is no FAQ at all.
  assert.deepEqual(postcodeFaq({ ...POSTCODE, crime: null, flood: null, station: null }), []);
});

function area(geographyId: GeographyId, name: string, parentId: GeographyId | null, regionCode = "E12000007"): HierarchyArea {
  return { geographyId, name, carrier: carrierOfId(geographyId), parentId, regionCode, schools: null };
}

function price(geographyId: GeographyId, sampleCount: number, quality: ValuePackEntry["quality"] = "observed"): ValuePackEntry {
  return {
    geographyId, name: geographyId, metricId: "price-per-square-metre", period: "2026-08", value: 8000, regionPercentile: null,
    countryPercentile: null, sampleCount, quality, sourceVersion: "src-test", carrier: carrierOfId(geographyId),
  };
}

test("browse links: every served region, every London borough, the busiest areas one per borough", () => {
  const londonBoroughs = Array.from({ length: 33 }, (_, i) => area(`uk:lad:E090000${String(i + 1).padStart(2, "0")}`, `Borough ${i + 1}`, null));
  const others = REGIONS.filter((region) => region.code !== "E12000007")
    .map((region, i) => area(`uk:lad:E0600000${i + 1}`, `Council ${i + 1}`, null, region.code));
  const data: AreaPagesData = {
    mode: "real",
    areas: [
      ...londonBoroughs,
      area("uk:msoa:E02000001", "A 001", "uk:lad:E09000001"), area("uk:msoa:E02000002", "A 002", "uk:lad:E09000001"),
      area("uk:msoa:E02000003", "B 001", "uk:lad:E09000002"),
      area("uk:lsoa:E01000001", "A 001A", "uk:msoa:E02000001"), area("uk:lsoa:E01000002", "A 002A", "uk:msoa:E02000002"),
      area("uk:lsoa:E01000003", "B 001A", "uk:msoa:E02000003"), area("uk:lsoa:E01000004", "B 001B", "uk:msoa:E02000003"),
    ],
    values: {
      "price-per-square-metre": [
        price("uk:lsoa:E01000001", 50), price("uk:lsoa:E01000002", 90),
        price("uk:lsoa:E01000003", 30), price("uk:lsoa:E01000004", 500, "fallback"),
      ],
    },
    crime: { msoa: [], borough: [] },
    periods: {},
  };
  const index = buildIndex(data);
  // A 002 (90 sales) beats A 001 (50) for borough 1; B 001's borrowed figure adds nothing.
  assert.deepEqual(busiestAreas(index).map(({ area: entry, sales }) => [entry.name, sales]), [["A 002", 90], ["B 001", 30]]);
  const links = browseAreas([...londonBoroughs, ...others], index);
  assert.equal(links.regions.length, REGIONS.length);
  assert.deepEqual(links.regions[0], { href: "/area/london", label: "London · 33 boroughs" });
  assert.ok(links.regions.slice(1).every((link) => link.href.startsWith("/area/england#")));
  assert.equal(links.boroughs.length, 33);
  assert.equal(new Set(links.boroughs.map((link) => link.href)).size, 33);
  assert.ok(links.boroughs.every((link) => /^\/area\/lad\/E09\d{6}$/.test(link.href)));
  assert.equal(links.councils, 33 + others.length);
  assert.deepEqual(links.busiest.map((link) => link.href), ["/area/msoa/E02000002", "/area/msoa/E02000003"]);
  assert.deepEqual(browseAreas(londonBoroughs, null).busiest, []);
});
