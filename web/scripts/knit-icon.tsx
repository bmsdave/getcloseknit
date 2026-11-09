/**
 * Writes public/icon.svg (favicon, PWA icon) from the same house as <KnitLogo> (DESIGN.md › Logo),
 * with fixed Day colours so it renders anywhere.
 *   npx tsx scripts/knit-icon.tsx
 */
import { writeFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";

import { KnitLogo } from "../src/components/knit";

const DAY: Record<string, string> = { "var(--wool)": "#eef3f8", "var(--logo-window)": "#ffffff", "var(--logo-ground)": "#2f5bd3" };
const house = renderToStaticMarkup(<KnitLogo title="" />)
  .replace(/style="fill:(var\(--[a-z-]+\))"/g, (_, token: string) => `fill="${DAY[token]}"`)
  .replace(/ class="[^"]*"| aria-hidden="true"/g, "")
  .replace("<svg ", '<svg x="4" y="4" width="120" height="120" ');
const icon = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">` +
  `<clipPath id="tile"><rect width="128" height="128" rx="28"/></clipPath>` +
  `<g clip-path="url(#tile)"><rect width="128" height="128" fill="#eef3f8"/>${house}</g></svg>\n`;
writeFileSync(new URL("../public/icon.svg", import.meta.url), icon);
console.log(`icon.svg ${icon.length} bytes`);
