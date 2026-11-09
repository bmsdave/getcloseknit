/**
 * Share images: an area's or a sector's link-preview card redrawn as a 4:5 post (1080×1350) and a
 * 9:16 story (1080×1920), at <page>/share/portrait.png and …/story.png, saved from the page's
 * Save image and Save story (components/save-image.tsx). og-card.tsx draws them; this file holds the
 * pure parts, safe in the browser: the formats, paths and file names, and the knitted street along
 * the bottom (scripts/knit-share.tsx writes it to public/og/share-street.svg).
 */
import { pixels, type Grid } from "./knit";

export const SHARE_FORMATS = {
  portrait: { width: 1080, height: 1350 },
  story: { width: 1080, height: 1920 },
} as const;
export type ShareFormat = keyof typeof SHARE_FORMATS;
export const SHARE_FORMAT_IDS = Object.keys(SHARE_FORMATS) as ShareFormat[];

/** The site every image names, whatever origin served it. */
export const SHARE_SITE = "getcloseknit.com";

/** "portrait.png" → "portrait"; anything else is not a share image. */
export function shareFormatFromFile(file: string): ShareFormat | null {
  const match = /^(portrait|story)\.png$/.exec(file);
  return match ? (match[1] as ShareFormat) : null;
}

/** The image beside its page: /area/lsoa/E01000001 → /area/lsoa/E01000001/share/portrait.png. */
/** The kind of page an image is saved from (area, postcode, sector), never which one: share_save's `page`. */
export function sharePageKind(pagePath: string): string {
  return pagePath.split("/")[1] || "other";
}

export function shareImagePath(pagePath: string, format: ShareFormat): string {
  return `${pagePath.replace(/\/+$/, "")}/share/${format}.png`;
}

/** "Highbury · N5" → "close-knit-highbury-n5-portrait.png". */
export function shareFileName(title: string, format: ShareFormat): string {
  const slug = title.normalize("NFKD").replace(/[̀-ͯ]/g, "").toLowerCase()
    .replace(/[^a-z0-9]+/g, "-").slice(0, 60).replace(/^-+|-+$/g, "");
  return `close-knit-${slug || "area"}-${format}.png`;
}

// The street: five houses in the logo's colour-work (DESIGN.md › Logo), standing on a band of the
// yarn box knitted in blocks whose edges step a stitch per row. No olive, no green.
const YARN = { cherry: "#e2453c", sun: "#f6c445", tangerine: "#f28b30", sky: "#4aa3df", cobalt: "#2f5bd3", pink: "#f08bb0" };
const BAND = [YARN.cherry, YARN.sun, YARN.tangerine, YARN.sky, YARN.cobalt, YARN.pink];
const WINDOW = "#ffffff";
const DOOR = "#22252c";

const ROOF = [
  ".....RRR.....",
  "....RRRRR....",
  "...RRRRRRR...",
  "..RRRRRRRRR..",
  ".RRRRRRRRRRR.",
];
const FLOOR = ["..SSSSSSSSS..", "..SWSSSSSWS..", "..SSSSSSSSS.."];
const GROUND_FLOOR = ["..PPPPDPPPP..", "..PWPPDPPWP..", "..PPPPDPPPP.."];
const SKY_ROW = ".............";

/** One house, `floors` above the ground floor, its roof lifted to line up with the tallest (`rows`). */
function house(floors: number, rows: number): string[] {
  const body = [...ROOF, ...Array.from({ length: floors }, () => FLOOR).flat(), ...GROUND_FLOOR];
  return [...Array.from({ length: rows - body.length }, () => SKY_ROW), ...body];
}

const HOUSES: readonly { floors: number; roof: string; walls: string; ground: string }[] = [
  { floors: 1, roof: YARN.cherry, walls: YARN.sun, ground: YARN.sky },
  { floors: 2, roof: YARN.cobalt, walls: YARN.pink, ground: YARN.tangerine },
  { floors: 1, roof: YARN.tangerine, walls: YARN.sky, ground: YARN.cobalt },
  { floors: 2, roof: YARN.sun, walls: YARN.cherry, ground: YARN.pink },
  { floors: 1, roof: YARN.sky, walls: YARN.tangerine, ground: YARN.cherry },
];
export const STREET_BAND_ROWS = 3;
const BLOCK = ROOF[0].length;
/** The stitch cell scripts/knit-share.tsx knits the street with (user units, as <KnitFabric>). */
export const STREET_STITCH = { w: 12, h: 9.5 } as const;

/** The knitted street: houses on a transparent ground (null cells), then the yarn band they stand on. */
export function shareStreetGrid(): Grid {
  const rows = ROOF.length + Math.max(...HOUSES.map((h) => h.floors)) * FLOOR.length + GROUND_FLOOR.length;
  const parts = HOUSES.map((h) => pixels(house(h.floors, rows), { R: h.roof, S: h.walls, P: h.ground, W: WINDOW, D: DOOR }));
  const street = Array.from({ length: rows }, (_, r) => parts.flatMap((part) => part[r]));
  const cols = street[0].length;
  const band = Array.from({ length: STREET_BAND_ROWS }, (_, r) =>
    Array.from({ length: cols }, (_, c) => BAND[Math.floor((c + r) / BLOCK) % BAND.length]));
  return [...street, ...band];
}

/** Height over width of the knitted street as <KnitFabric> lays it out (rows plus the top loops' 0.4). */
export function shareStreetAspect(grid: Grid = shareStreetGrid()): number {
  return (grid.length * STREET_STITCH.h + STREET_STITCH.h * 0.4) / ((grid[0]?.length ?? 1) * STREET_STITCH.w);
}
