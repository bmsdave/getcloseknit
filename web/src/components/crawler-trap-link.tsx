import { TRAP_PATH } from "@/lib/crawler-trap";

/**
 * The crawler trap's link on every page (lib/crawler-trap.ts): hidden, out of the accessibility tree and the tab
 * order, and nofollow, so people never see or follow it. A plain <a>, never next/link, which would prefetch it.
 */
export function CrawlerTrapLink() {
  return <a href={TRAP_PATH} hidden aria-hidden="true" tabIndex={-1} rel="nofollow">Full index</a>;
}
