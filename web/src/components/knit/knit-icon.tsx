"use client";

/**
 * A thread icon (DESIGN.md › Icons): the glyph is one round-capped strand laid
 * along a 24×24 path from lib/thread-icons.ts, drawn once, so a page of icons
 * stays light. Legible at 20px, soft at 48px.
 */
import { memo, type CSSProperties } from "react";

import { THREAD_ICONS } from "@/lib/thread-icons";

/** Any unknown name draws a small loop, as the old icons drew a circle. */
const FALLBACK = "place-other";
const WIDTH = 2.3;

export const KNIT_ICON_NAMES = Object.keys(THREAD_ICONS);

type KnitIconProps = { name: string; colour?: string; className?: string; style?: CSSProperties };

/** Icons re-render with their parents (the map's controls on every timeline step) with equal props and a fresh style object. */
function sameIcon(previous: KnitIconProps, next: KnitIconProps): boolean {
  if (previous.name !== next.name || previous.colour !== next.colour || previous.className !== next.className) return false;
  const [a, b] = [previous.style ?? {}, next.style ?? {}] as Record<string, unknown>[];
  const keys = Object.keys(a);
  return keys.length === Object.keys(b).length && keys.every((key) => a[key] === b[key]);
}

export const KnitIcon = memo(function KnitIcon({ name, colour = "var(--icon-yarn, var(--ink))", className = "chart-icon", style }: {
  name: string;
  /** Yarn colour: hex or a token. Defaults to --icon-yarn, else ink. */
  colour?: string;
  /** Keeps the old svg's class so its CSS box (and size) holds. */
  className?: string;
  style?: CSSProperties;
}) {
  const d = THREAD_ICONS[name] ?? THREAD_ICONS[FALLBACK];
  return (
    <svg className={className} viewBox="0 0 24 24" aria-hidden="true" focusable="false"
      style={{ fill: "none", stroke: "none", overflow: "visible", ...style }}>
      <path d={d} fill="none" strokeLinecap="round" strokeLinejoin="round" style={{ stroke: colour }} strokeWidth={WIDTH} />
    </svg>
  );
}, sameIcon);
