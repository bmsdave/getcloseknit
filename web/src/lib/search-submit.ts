import type { SearchResult } from "./fixtures";

/**
 * The row Enter takes, or "wait" when the list on screen is not for the query in the box
 * (the new query is still in its debounce or in flight) or is empty.
 */
export function pickOnSubmit(
  results: SearchResult[],
  resultsFor: string,
  query: string,
  activeIndex: number,
): SearchResult | "wait" {
  if (resultsFor !== query) return "wait";
  return results[Math.max(activeIndex, 0)] ?? "wait";
}
