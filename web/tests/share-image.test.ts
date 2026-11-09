import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { SHARE_STREET_FILE, shareStreetSvg } from "../scripts/knit-share";
import { renderShareImage, splitFigure, type CardInput } from "../src/lib/og-card";
import {
  SHARE_FORMATS, STREET_BAND_ROWS, shareFileName, shareFormatFromFile, shareImagePath, sharePageKind, shareStreetGrid,
} from "../src/lib/share-image";

const CARD: CardInput = {
  eyebrow: "Neighbourhood in London",
  title: "Highbury · N5",
  figure: "£9,850 per m²",
  aside: "+12.3% in 5 years",
  source: "Sold prices: HM Land Registry · floor areas: EPC · Jun 2026",
  demo: true,
};

/** A PNG's size from its IHDR chunk. */
function pngSize(bytes: Buffer): { width: number; height: number } {
  assert.equal(bytes.subarray(1, 4).toString("ascii"), "PNG", "a PNG");
  return { width: bytes.readUInt32BE(16), height: bytes.readUInt32BE(20) };
}

test("share images are a 4:5 post and a 9:16 story, 1080 wide", () => {
  assert.deepEqual(SHARE_FORMATS.portrait, { width: 1080, height: 1350 });
  assert.deepEqual(SHARE_FORMATS.story, { width: 1080, height: 1920 });
});

test("only portrait.png and story.png are share images", () => {
  assert.equal(shareFormatFromFile("portrait.png"), "portrait");
  assert.equal(shareFormatFromFile("story.png"), "story");
  for (const file of ["landscape.png", "portrait.jpg", "portrait", "portrait.png.png", "../portrait.png", ""]) {
    assert.equal(shareFormatFromFile(file), null, file);
  }
});

test("the image sits beside its page, saved under the place's name", () => {
  assert.equal(shareImagePath("/area/lsoa/E01000001", "portrait"), "/area/lsoa/E01000001/share/portrait.png");
  assert.equal(shareImagePath("/sector/w5-1/", "story"), "/sector/w5-1/share/story.png");
  assert.equal(shareFileName("Highbury · N5", "portrait"), "close-knit-highbury-n5-portrait.png");
  assert.equal(shareFileName("Bromley-by-Bow & St Leonard’s", "story"), "close-knit-bromley-by-bow-st-leonard-s-story.png");
  assert.equal(shareFileName("Café Élan", "portrait"), "close-knit-cafe-elan-portrait.png");
  assert.equal(shareFileName("···", "portrait"), "close-knit-area-portrait.png");
  assert.match(shareFileName("x".repeat(200), "story"), /^close-knit-x{60}-story\.png$/);
});

test("a figure's number is drawn large and its unit beside it", () => {
  assert.deepEqual(splitFigure("£9,850 per m²"), ["£9,850", "per m²"]);
  assert.deepEqual(splitFigure("£8,240/m²"), ["£8,240", "per m²"]);
  assert.deepEqual(splitFigure("£765/sq ft"), ["£765", "per sq ft"]);
  assert.deepEqual(splitFigure("72%"), ["72%", null]);
});

test("the street is knitted in the yarn box only: no olive, no green", () => {
  const grid = shareStreetGrid();
  const cols = grid[0].length;
  assert.ok(grid.every((row) => row.length === cols), "rectangular");
  const allowed = new Set(["#e2453c", "#f6c445", "#f28b30", "#4aa3df", "#2f5bd3", "#f08bb0", "#ffffff", "#22252c"]);
  for (const cell of grid.flat()) {
    if (cell === null) continue;
    assert.equal(typeof cell, "string", "plain knit stitches");
    assert.ok(allowed.has(cell as string), `${String(cell)} is in the yarn box`);
  }
  assert.ok(grid[0].some((cell) => cell === null), "houses stand on the page, not on a knitted backdrop");
  const band = grid.slice(-STREET_BAND_ROWS);
  assert.ok(band.every((row) => row.every((cell) => cell !== null)), "the band they stand on is whole");
  assert.ok(new Set(band.flat()).size >= 6, "the band carries every yarn");
});

test("public/og/share-street.svg is what scripts/knit-share.tsx knits", () => {
  assert.equal(readFileSync(SHARE_STREET_FILE, "utf8"), shareStreetSvg(), "run: npx tsx scripts/knit-share.tsx");
});

test("each format renders a PNG of its size, named for saving", async () => {
  for (const format of ["portrait", "story"] as const) {
    const response = await renderShareImage(format, CARD);
    assert.equal(response.headers.get("Content-Type"), "image/png");
    assert.match(response.headers.get("Content-Disposition") ?? "", new RegExp(`filename="close-knit-highbury-n5-${format}\\.png"`));
    assert.match(response.headers.get("Cache-Control") ?? "", /public/);
    assert.deepEqual(pngSize(Buffer.from(await response.arrayBuffer())), SHARE_FORMATS[format]);
  }
});

test("a saved image is counted by its page's kind, never the page", () => {
  assert.equal(sharePageKind("/area/lsoa/E01000001"), "area");
  assert.equal(sharePageKind("/postcode/SW1A1AA"), "postcode");
  assert.equal(sharePageKind("/sector/W5-1"), "sector");
});
