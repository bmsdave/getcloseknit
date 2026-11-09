/**
 * Which control a click landed on, for ui_click (docs/product-analytics.md › Controls and panels). One listener reads
 * data-control, a fixed id from api/area_api/ui_controls.json, and data-control-value, a code's slug (a layer's id, a
 * tab's id): never the words on the page and never what was typed. On a group it covers every option inside it, unless
 * an option has an id of its own. A <label> is not listed: its click reaches the input as a second click, which counts.
 */
const INTERACTIVE = "button, a[href], input, select, textarea, summary, [role='button'], [role='tab'], [role='switch'], [role='checkbox']";

/** The few Element methods read here, so the rule is testable without a browser. */
export interface ControlTarget {
  closest(selector: string): ControlTarget | null;
  matches(selector: string): boolean;
  getAttribute(name: string): string | null;
}

export interface ControlClick {
  control: string;
  value?: string;
}

export function controlOf(target: ControlTarget | null): ControlClick | null {
  const hit = target?.closest(INTERACTIVE);
  if (!hit || hit.matches(":disabled, [aria-disabled='true']")) return null;
  const node = hit.closest("[data-control]");
  const control = node?.getAttribute("data-control");
  if (!control) return null;
  const value = hit.getAttribute("data-control-value") ?? node?.getAttribute("data-control-value");
  return value ? { control, value } : { control };
}
