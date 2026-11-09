"use client";

import type { ReactNode } from "react";

/**
 * The card header's ☰: opens the "How we read these figures" disclosure after the sections and scrolls to it.
 * A plain link without JavaScript; with it, the URL's hash is left alone (the map keeps its own state there).
 */
export function MethodButton({ target, label, children }: { target: string; label: string; children: ReactNode }) {
  return (
    <a className="sc-menu" href={`#${target}`} aria-label={label} title={label} data-testid="school-sources-button"
      onClick={(event) => {
        const details = document.getElementById(target);
        if (!(details instanceof HTMLDetailsElement)) return;
        event.preventDefault();
        details.open = true;
        details.scrollIntoView({ block: "start", behavior: "smooth" });
        details.querySelector("summary")?.focus({ preventScroll: true });
      }}>
      {children}
    </a>
  );
}
