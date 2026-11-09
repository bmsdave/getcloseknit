import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import {
  articleJsonLd, geometryCentre, gssIdentifier, indexNowKey, organizationJsonLd, placeJsonLd, publisherRef, SITE_SAME_AS, websiteJsonLd,
} from "../src/lib/seo";

const origin = "https://x.test";
const read = (path: string) => readFileSync(new URL(`../src/${path}`, import.meta.url), "utf8");

test("an area's Place carries its GSS code, the chain of places it sits in up to England, and its publisher", () => {
  const place = JSON.parse(placeJsonLd(origin, {
    name: "Brixton Hill", path: "/area/lsoa/E01003000", description: "d", identifier: gssIdentifier("uk:lsoa:E01003000"),
    parents: [{ name: "Lambeth", path: "/area/lad/E09000022", administrative: true }, { name: "Lambeth 017", path: "/area/msoa/E02000617" }],
  }));
  assert.deepEqual(place.identifier, { "@type": "PropertyValue", propertyID: "ONS GSS code", value: "E01003000" });
  const chain: string[] = [];
  for (let at = place.containedInPlace; at; at = at.containedInPlace) chain.push(`${at["@type"]}:${at.name}`);
  assert.deepEqual(chain, ["Place:Lambeth 017", "AdministrativeArea:Lambeth", "City:London", "Country:England"], "innermost first");
  assert.equal(place.containedInPlace.url, `${origin}/area/msoa/E02000617`);
  assert.deepEqual(place.subjectOf, { "@type": "WebPage", url: `${origin}/area/lsoa/E01003000`, publisher: publisherRef(origin) });
  assert.equal("geo" in place, false, "no point unless the page has one");
});

test("GSS identifiers only for real ONS codes; a region outside London and an unknown one", () => {
  assert.equal(gssIdentifier("uk:lad:E08000003")?.value, "E08000003");
  assert.equal(gssIdentifier("uk:sector:W5-1"), null);
  assert.equal(gssIdentifier("london"), null);
  const north = JSON.parse(placeJsonLd(origin, { name: "Manchester", path: "/area/lad/E08000003", description: "d", region: "North West", administrative: true }));
  assert.deepEqual(north.containedInPlace, { "@type": "AdministrativeArea", name: "North West", containedInPlace: { "@type": "Country", name: "England" } });
  const unknown = JSON.parse(placeJsonLd(origin, { name: "S", path: "/sector/x", description: "d", region: null }));
  assert.deepEqual(unknown.containedInPlace, { "@type": "Country", name: "England" }, "never London by default when the region is unknown");
});

test("a sector's point is its outline's middle, inside the UK; none without an outline", () => {
  const polygon = { type: "Polygon" as const, coordinates: [[[-0.32, 51.52], [-0.30, 51.52], [-0.30, 51.53], [-0.32, 51.53], [-0.32, 51.52]]] };
  assert.deepEqual(geometryCentre(polygon), { latitude: 51.525, longitude: -0.31 });
  assert.deepEqual(geometryCentre({ type: "MultiPolygon", coordinates: [polygon.coordinates, [[[-0.28, 51.54], [-0.28, 51.55], [-0.29, 51.54], [-0.28, 51.54]]]] }),
    { latitude: 51.535, longitude: -0.3 });
  assert.equal(geometryCentre(null), null);
  assert.equal(geometryCentre({ type: "Polygon", coordinates: [[[0, 0], [0.1, 0], [0, 0.1], [0, 0]]] }), null, "never 0,0");
  const place = JSON.parse(placeJsonLd(origin, { name: "W5 1", path: "/sector/w5-1", description: "d", latitude: 51.525, longitude: -0.31 }));
  assert.deepEqual(place.geo, { "@type": "GeoCoordinates", latitude: 51.525, longitude: -0.31 });
});

test("the home page names its publisher: an Organization with logo, About and sameAs, the WebSite's publisher", () => {
  const organization = JSON.parse(organizationJsonLd(origin));
  assert.equal(organization["@type"], "Organization");
  assert.equal(organization["@id"], `${origin}/#organization`);
  assert.equal(organization.logo, `${origin}/icon.png`);
  assert.deepEqual(organization.sameAs, [...SITE_SAME_AS]);
  assert.ok(organization.sameAs.every((url: string) => url.startsWith("https://")));
  const site = JSON.parse(websiteJsonLd(origin));
  assert.equal(site["@type"], "WebSite", "still the first block e2e/seo.spec.ts reads");
  assert.equal(site.publisher["@id"], organization["@id"]);
  const home = read("app/page.tsx");
  assert.ok(home.indexOf("websiteJsonLd(origin") < home.indexOf("organizationJsonLd(origin)"), "WebSite first, then the Organization");
});

test("a guide article is an Article by the site, on its own page", () => {
  const article = JSON.parse(articleJsonLd(origin, { title: "Crime", description: "What the crime figure counts.", path: "/guide/crime" }));
  assert.equal(article["@type"], "Article");
  assert.equal(article.headline, "Crime");
  assert.equal(article.mainEntityOfPage["@id"], `${origin}/guide/crime`);
  assert.deepEqual(article.publisher, publisherRef(origin));
  assert.match(read("app/guide/[slug]/page.tsx"), /articleJsonLd\(origin, \{ title: article\.title, description: article\.answer/);
});

test("the IndexNow key file serves a well-formed key only, read per request", () => {
  assert.equal(indexNowKey("0123456789abcdef"), "0123456789abcdef");
  assert.equal(indexNowKey(" 0123-4567-89ab \n"), "0123-4567-89ab");
  for (const bad of [undefined, "", "short", "has space in it", "x".repeat(129), "<script>alert(1)</script>"]) assert.equal(indexNowKey(bad), null, String(bad));
  const route = read("app/indexnow-key.txt/route.ts");
  assert.match(route, /await connection\(\)/, "the container's env, not the build's");
  assert.match(route, /status: 404/);
});

test("area pages pass their GSS code and trail; sector pages a Place and a BreadcrumbList", () => {
  const area = read("app/area/[carrier]/[code]/page.tsx");
  assert.match(area, /identifier: gssIdentifier\(geography\), parents/);
  const sector = read("app/sector/[slug]/page.tsx");
  assert.match(sector, /geometryCentre\(sector\.geometry\)/);
  assert.match(sector, /breadcrumbJsonLd\(origin, \[/);
  assert.match(sector, /propertyID: "postcode sector"/);
});
