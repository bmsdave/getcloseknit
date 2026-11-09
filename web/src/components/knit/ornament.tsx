"use client";

/**
 * A knitted colour-work band for hero moments (DESIGN.md › Ornaments): Fair
 * Isle houses, OXO diamonds or Selbu roses, knitted stitch by stitch
 * (lib/ornaments.ts). The frame clips the band to clean rounded edges, so no
 * stitch forms the outline. Decorative: hidden from assistive tech.
 *
 * A wide band is a few thousand stitches, hundreds of KB of SVG. The server
 * sends only the empty frame at the band's exact proportions; the browser
 * knits it in after hydration (at once on client navigation), so pages stay
 * light for crawlers and assistants and nothing shifts when the band appears.
 */
import { useMemo, useSyncExternalStore } from "react";

import { ornamentGrid, type OrnamentKind } from "@/lib/ornaments";

import { fabricSize, KnitFabric } from "./index";

const STITCH_W = 10, STITCH_H = 9;
const noSubscribe = () => () => {};

/** True in the browser, false on the server and during hydration. */
function useInBrowser(): boolean {
  return useSyncExternalStore(noSubscribe, () => true, () => false);
}

export function KnitOrnament({ kind = "town", cols = 104, className }: { kind?: OrnamentKind; cols?: number; className?: string }) {
  const grid = useMemo(() => ornamentGrid(kind, cols), [kind, cols]);
  const { width, height } = fabricSize(grid, STITCH_W, STITCH_H);
  const knitted = useInBrowser();
  return (
    <div className={["knit-ornament", `knit-ornament--${kind}`, className].filter(Boolean).join(" ")} aria-hidden="true"
      style={{ aspectRatio: `${width} / ${height}` }}>
      {knitted && <KnitFabric grid={grid} stitchW={STITCH_W} stitchH={STITCH_H} seed={kind.length * 7} />}
    </div>
  );
}
