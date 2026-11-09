"use client";

import Link from "next/link";

import { compareHref, MAX_COMPARE_SCHOOLS } from "@/lib/compare-table";
import { useSaved } from "@/lib/saved-items";

/**
 * "Compare · N": the saved schools side by side, once two are saved (the first six, as an application lists).
 * With `urn`, only while that school is one of them, so a school page offers it after its own heart.
 */
export function CompareSavedSchools({ urn, className = "chip-button" }: { urn?: string; className?: string }) {
  const ids = useSaved().items.filter((item) => item.kind === "school").map((item) => item.id);
  if (ids.length < 2 || (urn && !ids.includes(urn))) return null;
  const shown = urn ? [urn, ...ids.filter((id) => id !== urn)] : ids;
  return (
    <Link className={`${className} compare-saved-schools`} href={compareHref("schools", shown)} data-testid="compare-saved-schools">
      Compare · {Math.min(ids.length, MAX_COMPARE_SCHOOLS)}
    </Link>
  );
}
