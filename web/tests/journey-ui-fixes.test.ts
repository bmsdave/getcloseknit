// Fixes from walking getcloseknit.com (CUJ A/B, 2026-10-28): one test per item.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import test from "node:test";

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";

import { placeOptionsFrom } from "../src/components/match/use-place-options";
import { collapseCredit } from "../src/lib/map-credit";
import { keepTypedText } from "../src/components/site-search";
import { PortalAlerts } from "../src/components/watch-listings";
import { HomesHere } from "../src/components/homes-here";
import type { GeographyId } from "../src/lib/contracts";
import { DEFAULT_PROFILE } from "../src/lib/fixtures";
import { busiestDistricts } from "../src/lib/listing-links";

const source = (path: string) => readFileSync(join(import.meta.dirname, "../src", path), "utf8");

test("1. Share search's review scrolls into view when it opens", () => {
  const panel = source("components/personal-match-panel.tsx");
  const preview = panel.slice(panel.indexOf("function SharePreview"));
  assert.match(preview, /scrollIntoView\?\.\(\{ block: "nearest"/);
  assert.match(preview, /<div ref=\{box\} className="share-preview"/);
});

test("3. borough, council and postcode pages carry the Homes here portal links", () => {
  assert.deepEqual(busiestDistricts([
    { postcodeDistrict: "E8" }, { postcodeDistrict: "e5" }, { postcodeDistrict: "E8" }, { postcodeDistrict: null },
    { postcodeDistrict: "N16" }, { postcodeDistrict: "E5" }, { postcodeDistrict: "E9" }, { postcodeDistrict: "nope" },
  ]), ["E5", "E8", "E9"]);
  assert.match(source("components/borough-page.tsx"), /<HomesHere geographyId=\{geography\} from="borough_page" outcodes=\{outcodes\} \/>/);
  assert.match(source("app/postcode/[code]/page.tsx"), /\{page\.geography && \(\s*<HomesHere/);
  // With a search, the links count through /go; with none, the portals open with no ceiling.
  const html = renderToStaticMarkup(createElement(HomesHere,
    { geographyId: "uk:lad:E09000012" as GeographyId, from: "borough_page", outcodes: ["E8"], profile: DEFAULT_PROFILE }));
  assert.match(html, /href="\/go\/onthemarket\?kind=listings&amp;outcode=E8&amp;market=buy&amp;max_price=650000&amp;beds=2&amp;from=web"/);
});

test("4. text typed before hydration is kept", () => {
  assert.equal(keepTypedText("kings cr", ""), true);
  assert.equal(keepTypedText("kings cr", "kings cr"), false);
  assert.equal(keepTypedText("   ", ""), false);
});

test("5–6. Watch: Buy | Rent are pills and Beds is the knit select", () => {
  const html = renderToStaticMarkup(createElement(PortalAlerts,
    { place: "N7 6AA", filter: { market: "buy", maxPrice: 600_000, minBedrooms: 2 }, onFilter: () => undefined }));
  assert.match(html, /<span class="knit-select"><select id="[^"]+" data-testid="watch-beds"/);
  assert.match(html, /knit-select__chevron/);
  const css = source("styles/home-actions.css");
  assert.match(css, /\.watch-alert__market \.chip-button \{[^}]*min-width: 72px; padding: 0 18px;/);
});

test("7. place suggestions list each line once", () => {
  const area = (id: string, label: string) => ({ geographyId: id, label, center: [-0.12, 51.53] as [number, number] });
  const options = placeOptionsFrom(
    [{ stationId: "940GZZLUKSX", name: "King's Cross St Pancras", center: [-0.12, 51.53] }],
    [
      area("uk:lsoa:E01000914", "King's Cross & Bloomsbury North · WC1H"),
      area("uk:lsoa:E01000915", "King's Cross & Bloomsbury North · WC1X"),
      area("uk:lsoa:E01000916", "King's Cross & Bloomsbury North · WC1H"),
      area("uk:lsoa:E01000917", "King's Cross & Bloomsbury North · WC1H"),
      area("uk:lsoa:E01000918", "Somers Town · NW1"),
    ],
  );
  assert.deepEqual(options.map((option) => option.text), [
    "Station: King's Cross St Pancras",
    "King's Cross & Bloomsbury North · WC1H",
    "King's Cross & Bloomsbury North · WC1X",
    "Somers Town · NW1",
  ]);
  assert.equal(options[1].key, "uk:lsoa:E01000914");
});

test("8. /property: the closed ⋯ menu takes no box, the open one fits a phone", () => {
  const css = source("styles/property.css");
  assert.match(css, /\.property-more:not\(\[open\]\) > \.property-more__menu \{ display: none; \}/);
  assert.match(css, /\.property-more__menu \{[^}]*max-width: calc\(100vw - 32px\)/);
});

test("9. Confirm share is the primary action; the mini-map credit starts compact", () => {
  // share-review.tsx imports its CSS, so it is read, not rendered, here.
  assert.match(source("components/share-review.tsx"), /<button type="button" className="primary-action" data-testid="share-review-confirm"/);
  assert.match(source("components/personal-match-panel.tsx"), /<button type="button" className="primary-action" onClick=\{onConfirm\}>Confirm share/);
  assert.doesNotMatch(source("styles/knit-ui.css"), /\.share-preview-actions button:first-child/);

  const classes = new Set(["maplibregl-ctrl-attrib", "maplibregl-compact", "maplibregl-compact-show"]);
  const credit = { classList: { remove: (name: string) => classes.delete(name) } };
  assert.equal(collapseCredit({ getContainer: () => ({ querySelector: () => credit }) as unknown as HTMLElement }), true);
  assert.deepEqual([...classes], ["maplibregl-ctrl-attrib", "maplibregl-compact"]);
});
