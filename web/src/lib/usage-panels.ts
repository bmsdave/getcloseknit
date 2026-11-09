import { useEffect } from "react";

import { observeUsage, track, type UsageName, type UsageProps } from "./usage";

/**
 * One panel's stretch on screen, for panel_open and panel_close (docs/product-analytics.md › Controls and panels):
 * how it opened, whether anything was chosen inside and how long it stayed, so "opened but chose nothing" is one query.
 * Controls are named after their panel (layers.*, show.*, match.*): a click on one counts as a choice unless it only
 * moves around the panel. A tab going away ends the stretch (end: hidden), since a phone that never comes back sends
 * nothing later; coming back with the panel still up starts a new one (from: return). Queries count per visit, so
 * two stretches are one panel use.
 */
export type Panel = "layers" | "show" | "match";

const NOT_A_CHOICE = new Set(["layers.search", "layers.group", "layers.more-views", "show.about", "match.list", "match.sort", "match.fine-tune", "match.criteria"]);
const CHOICE_EVENTS: Partial<Record<UsageName, Panel>> = { match_edit: "match" };
/** A click this recent opened the panel; later than this the page did (an address, a saved setup). */
const OPENED_BY_CLICK_MS = 1000;

interface Stretch {
  from: string;
  at: number;
  choices: number;
  ended: boolean;
}

export function panelLog(send: (name: "panel_open" | "panel_close", props: UsageProps) => void, now: () => number = Date.now) {
  const open = new Map<Panel, Stretch>();
  let last: { control: string; at: number } | null = null;

  const start = (panel: Panel, from: string) => {
    open.set(panel, { from, at: now(), choices: 0, ended: false });
    send("panel_open", { panel, from });
  };
  const end = (panel: Panel, stretch: Stretch, how: "closed" | "hidden") => {
    stretch.ended = true;
    send("panel_close", { panel, from: stretch.from, used: stretch.choices > 0, choices: stretch.choices,
      seconds: Math.round((now() - stretch.at) / 1000), end: how });
  };
  return {
    opened(panel: Panel) {
      if (open.has(panel)) return;
      start(panel, last && now() - last.at <= OPENED_BY_CLICK_MS ? last.control : "auto");
    },
    closed(panel: Panel) {
      const stretch = open.get(panel);
      if (stretch && !stretch.ended) end(panel, stretch, "closed");
      open.delete(panel);
    },
    clicked(control: string) {
      last = { control, at: now() };
      const stretch = open.get(control.split(".")[0] as Panel);
      if (stretch && !NOT_A_CHOICE.has(control)) stretch.choices += 1;
    },
    event(name: UsageName) {
      const stretch = CHOICE_EVENTS[name] && open.get(CHOICE_EVENTS[name]);
      if (stretch) stretch.choices += 1;
    },
    /** The tab went away; safe to call twice (visibilitychange, then pagehide). */
    hidden() {
      for (const [panel, stretch] of open) if (!stretch.ended) end(panel, stretch, "hidden");
    },
    shown() {
      for (const [panel, stretch] of open) if (stretch.ended) start(panel, "return");
    },
  };
}

export const panels = panelLog(track);
observeUsage(panels.event);

/** Reports one panel for as long as `open` holds. */
export function usePanelUsage(panel: Panel, open: boolean): void {
  useEffect(() => {
    if (!open) return;
    panels.opened(panel);
    return () => panels.closed(panel);
  }, [panel, open]);
}
