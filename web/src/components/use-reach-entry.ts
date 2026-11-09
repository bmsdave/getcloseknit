"use client";

import type { Map as MapLibreMap } from "maplibre-gl";
import { useCallback, useEffect, useRef, useState } from "react";

import type { DataMode } from "@/lib/map-state";
import { showMapToast } from "@/lib/map-toast";
import { isReadyMeta, parseReachQuery, reachQuery, type ReachAddress, type ReadyReachMeta } from "@/lib/reach";
import { loadReachMeta } from "@/lib/reach-data";

/**
 * Whether Reach exists here, and its tick in Show (docs/reach-map.md §5). Meta is asked for when Show opens or a link
 * names reach=, so the visitors who do neither pay nothing. Flag off, not loaded or demo data: no tick, no panel, no mask,
 * and a reach= link shows the map as usual with one toast.
 *
 * One map (§15): England's meta when it is on and loaded (London's own minutes inside London come in its rows), else
 * London's; on London's, a pin outside it still moves every pin to England's: `toEngland`.
 */
export function useReachEntry(map: MapLibreMap | null, mode: DataMode, address: string, setAddress: (query: string) => void) {
  const [meta, setMeta] = useState<ReadyReachMeta | null>(null);
  const [on, setOn] = useState(false);
  // The taps of the pins moved to England, by the pins they belong to: memory only, as the panel's own.
  const [taps, setTaps] = useState<{ pins: string; at: ReachAddress["at"] } | null>(null);
  const booted = useRef(false);
  useEffect(() => {
    if (!map || booted.current) return;
    booted.current = true;
    if (!address) return;
    const refuse = () => {
      setAddress("");
      showMapToast("Reach isn't available yet", { kind: "reach-unavailable" });
    };
    if (mode === "demo") {
      refuse();
      return;
    }
    void oneMapMeta().then((ready) => {
      if (!ready) {
        refuse();
        return;
      }
      setMeta(ready);
      setOn(true);
    }, refuse);
  }, [map, mode, address, setAddress]);
  const ask = useCallback(() => {
    // England's meta, once moved to, stays: Show opening again does not take the pins back to London's.
    if (mode !== "demo") void oneMapMeta().then((next) => { if (next) setMeta((held) => held ?? next); }, () => undefined);
  }, [mode]);
  // A row's orderHash differs from meta's: once more, afresh.
  const reload = useCallback(() => {
    void loadReachMeta({ fresh: true, coverage: meta?.coverage }).then((next) => { if (isReadyMeta(next)) setMeta(next); }, () => undefined);
  }, [meta?.coverage]);
  const toEngland = useCallback(async (next: ReachAddress): Promise<boolean> => {
    const england = await englandMeta();
    if (!england || !next.pins.every((id) => england.order.includes(id))) return false;
    setAddress(reachQuery({ pins: next.pins.map((lsoaId, position) => ({ lsoaId, ...next.settings[position] })), band: next.band,
      minutes: next.minutes, mode: next.mode, view: next.view }));
    setTaps({ pins: next.pins.join(), at: next.at });
    setMeta(england);
    return true;
  }, [setAddress]);
  /** What the panel starts from: the address, with the taps of pins just moved to England. */
  const start = useCallback((query: string): ReachAddress => {
    const parsed = parseReachQuery(query);
    return taps && taps.pins === parsed.pins.join() ? { ...parsed, at: taps.at } : parsed;
  }, [taps]);
  return { meta, on, setOn, ask, reload, toEngland, start };
}

/** England's meta when ready, else London's when ready, else null. */
async function oneMapMeta(): Promise<ReadyReachMeta | null> {
  const england = await englandMeta();
  if (england) return england;
  const london = await loadReachMeta();
  return isReadyMeta(london) ? london : null;
}

async function englandMeta(): Promise<ReadyReachMeta | null> {
  const next = await loadReachMeta({ coverage: "england" }).catch(() => null);
  return next && isReadyMeta(next) ? next : null;
}
