/**
 * Writes public/og/share-street.svg: the knitted street along the bottom of every share image
 * (lib/share-image.ts), stitched by <KnitFabric> like public/icon.svg, so next/og draws it as a picture.
 * tests/share-image.test.ts fails while the file is stale.
 *   npx tsx scripts/knit-share.tsx
 */
import { writeFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { renderToStaticMarkup } from "react-dom/server";

import { KnitFabric } from "../src/components/knit";
import { STREET_STITCH, shareStreetGrid } from "../src/lib/share-image";

export const SHARE_STREET_FILE = new URL("../public/og/share-street.svg", import.meta.url);

export function shareStreetSvg(): string {
  const fabric = renderToStaticMarkup(<KnitFabric grid={shareStreetGrid()} stitchW={STREET_STITCH.w} stitchH={STREET_STITCH.h} seed={11} />);
  return `${fabric.replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" ')}\n`;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const svg = shareStreetSvg();
  writeFileSync(SHARE_STREET_FILE, svg);
  console.log(`share-street.svg ${svg.length} bytes`);
}
