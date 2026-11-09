"use client";

import * as maplibregl from "maplibre-gl";
import type { Map as MapLibreMap } from "maplibre-gl";
import { useEffect, useMemo, useRef, useState, useSyncExternalStore, type CSSProperties } from "react";
import { renderToStaticMarkup } from "react-dom/server";

import type { GeographyId } from "@/lib/contracts";
import { loadedMapCoverage, subscribeMapCoverage } from "@/lib/map-coverage";
import {
  applyReachTheme, createReachPainter, mountReachMask, REACH_MASK_MIN_ZOOM, resolveReachPin, unmountReachMask, type ReachPainter,
} from "@/lib/map-reach-layer";
import { closeMapSheet, openMapSheet } from "@/lib/map-sheets";
import {
  blendReachRows, combinePins, DEFAULT_REACH_MODE, MAX_REACH_PINS, REACH_MAX_MINUTES, REACH_MIN_MINUTES, REACH_MINUTES_STEP, reachCredit, reachMask,
  reachPinsHoverLines, reachPinsLegendLine, reachPinWeights, reachQuery, reachRules, reachWalkMinutes, type ReachAddress, type ReachBandId,
  type ReachModeId, type ReachPin, type ReachPinSettings, type ReachRow, type ReachView, type ReadyReachMeta,
} from "@/lib/reach";
import { fetchReachRow, ReachNotLoaded } from "@/lib/reach-data";
import { onUiThemeChange, resolvedUiTheme } from "@/lib/ui-themes";

import { Dot } from "./knit";
import { controllerOf } from "./map-controller/controller";
import { fillBeforeLayer, writeAreaState } from "./map-controller/paint";
import { MapSheet, useOpenMapSheet } from "./map-sheet";
import { SubGroup } from "./show-sub-options";
import { useTapToPlace } from "./use-tap-to-place";

const SHEET_ID = "reach";
const NONE: readonly number[] = [];
const OUTSIDE = { london: "Reach covers London only", england: "Reach covers England only" } as const;
const LOAD_FAILED = "Couldn't load reach";
const NOT_HERE_YET = "This time isn't ready here yet: try another";

type HeldPin = ReachPin & ReachPinSettings;

/**
 * Reach (docs/reach-map.md §5, §12): up to three pins, each with its own way, band and limit, shown as a veil over
 * whatever colours the map: the areas within every pin's limit, or the fairest of them. A tap becomes its LSOA here in
 * the browser and only LSOA ids are requested; with exact pins on (meta.pinBlend) the tap's minutes blend its nearest
 * area centres' rows, again here. The tap itself stays in `pins` and in its marker. A slider move repaints from the
 * rows already held (lib/map-reach-layer.ts) and sends nothing; a release writes the address. The camera never
 * follows a pin: the address carries the camera.
 */
export function ReachPanel({ map, meta, start, selected, zoom, collapsed, onToggle, onAddress, onReloadMeta, onOutside }: {
  map: MapLibreMap;
  meta: ReadyReachMeta;
  /** What the address asked for: read once. */
  start: ReachAddress;
  selected: GeographyId | null;
  zoom: number;
  /** Folded to one line (the host folds it when My match opens); the mask stays painted. */
  collapsed: boolean;
  onToggle: () => void;
  onAddress: (query: string) => void;
  onReloadMeta: () => void;
  /** A pin outside London's matrix: the host moves every pin to England's, true when it could. */
  onOutside?: (next: ReachAddress) => Promise<boolean>;
}) {
  const coverage = meta.coverage ?? "london";
  const index = useMemo(() => new Map(meta.order.map((id, position) => [id, position])), [meta.order]);
  const settle = (settings: ReachPinSettings): ReachPinSettings => ({
    band: meta.bands.some((entry) => entry.id === settings.band && entry.status === "ready") ? settings.band : meta.defaultBand,
    mode: meta.modes?.some((entry) => entry.id === settings.mode && entry.status === "ready") ? settings.mode : DEFAULT_REACH_MODE,
    minutes: settings.minutes,
  });
  const [pins, setPins] = useState<HeldPin[]>(() => start.pins.flatMap((lsoaId, position) => (
    index.has(lsoaId) ? [{ lsoaId, at: start.at?.[position] ?? null, ...settle(start.settings[position] ?? start) }] : [])));
  // The settings the controls show with no pin yet: the next pin starts with them.
  const [draft, setDraft] = useState<ReachPinSettings>(() => settle(start));
  const [active, setActive] = useState(0);
  const [view, setView] = useState<ReachView>(start.view);
  // The address is written on release, as the colour range's (legend-range.tsx).
  const [sliding, setSliding] = useState(false);
  const [loaded, setLoaded] = useState<{ ids: string; rows: ReachRow[] } | null>(null);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [placing, setPlacing] = useState(pins.length === 0);
  const [notice, setNotice] = useState<string | null>(null);
  const [painter, setPainter] = useState<ReachPainter | null>(null);
  const reloaded = useRef(false);
  const shownMask = useRef<Uint8Array | null>(null);
  const sheetOpen = useOpenMapSheet() === SHEET_ID;
  const tiles = useSyncExternalStore(subscribeMapCoverage, () => loadedMapCoverage().areaTiles, () => null);

  const focus = Math.min(active, Math.max(0, pins.length - 1));
  const editing: ReachPinSettings = pins[focus] ?? draft;
  const { band, mode, minutes } = editing;
  const current = meta.bands.find((entry) => entry.id === band) ?? null;
  const street = mode !== DEFAULT_REACH_MODE;
  const way = meta.modes?.find((entry) => entry.id === mode) ?? null;
  const versionOf = (pin: ReachPinSettings) => (pin.mode !== DEFAULT_REACH_MODE
    ? meta.modes?.find((entry) => entry.id === pin.mode)?.version ?? null
    : meta.bands.find((entry) => entry.id === pin.band && entry.status === "ready")?.version ?? null);
  const weakOf = (pin: ReachPinSettings) => pin.mode === DEFAULT_REACH_MODE && meta.bands.find((entry) => entry.id === pin.band)?.confidence === "low";
  // A street mode has no trains to miss, and only withheld modes are left out of the choice.
  const choices = useMemo(() => meta.modes?.filter((entry) => entry.status !== "withheld") ?? [], [meta.modes]);
  const anyTransit = (pins.length ? pins : [draft]).some((pin) => pin.mode === DEFAULT_REACH_MODE);
  const low = anyTransit ? meta.nationalRailOnly : NONE;
  const blend = meta.pinBlend ?? null;
  // What the rows depend on: the pin, its way and band, and the tap when exact pins blend it. Never the minutes.
  const fetchKey = pins.map((pin) => [pin.lsoaId, pin.mode, pin.band, blend && pin.at ? pin.at.join("/") : ""].join(":")).join("|");
  const limitsKey = pins.map((pin) => pin.minutes).join();
  const ids = pins.map((pin) => pin.lsoaId).join();
  const heldPins = useRef(pins);
  heldPins.current = pins;

  useEffect(() => {
    const controller = controllerOf(map);
    if (!controller || !tiles) return;
    const made = createReachPainter(meta.order, (id, state) => writeAreaState(controller, id, state));
    const mount = () => mountReachMask(map, tiles, resolvedUiTheme(), fillBeforeLayer(map));
    const reload = () => { mount(); made.rewrite(); };
    mount();
    setPainter(made);
    map.on("style.load", reload);
    const unsubscribe = onUiThemeChange(() => applyReachTheme(map, resolvedUiTheme()));
    return () => {
      unsubscribe();
      if (!controllerOf(map)) return;
      map.off("style.load", reload);
      made.clear();
      unmountReachMask(map);
    };
  }, [map, tiles, meta.order]);

  useEffect(() => { painter?.markLow(low); }, [painter, low]);

  // The only requests here: a new pin, way or band. The minutes are not in the list, on purpose.
  useEffect(() => {
    const held = heldPins.current;
    if (held.length === 0 || held.some((pin) => !versionOf(pin))) {
      setLoaded(held.length === 0 ? null : (previous) => previous);
      setLoading(false);
      setFailed(false);
      return;
    }
    let live = true;
    setLoading(true);
    setFailed(false);
    const rowOf = (pin: HeldPin): Promise<ReachRow> => {
      const version = versionOf(pin)!;
      if (!blend || !pin.at) return fetchReachRow(pin.lsoaId, pin.band, version, fetch, pin.mode, coverage);
      const at = pin.at;
      const weights = reachPinWeights(meta.points, at, blend);
      return Promise.all(weights.map((entry) => fetchReachRow(meta.order[entry.index], pin.band, version, fetch, pin.mode, coverage))).then((rows) => (
        blendReachRows(rows, weights.map((entry) => entry.weight), meta.points.map((point) => (point ? reachWalkMinutes(at, point, blend) : null)), blend, pin.lsoaId, pin.mode,
          (blend.paceModes ?? []).includes(pin.mode) ? weights.map((entry) => {
            const centre = meta.points[entry.index];
            return meta.points.map((point) => (point && centre ? reachWalkMinutes(centre, point, blend) : null));
          }) : null)));
    };
    const key = held.map((pin) => pin.lsoaId).join();
    void Promise.all(held.map(rowOf)).then((found) => {
      if (!live) return;
      setLoading(false);
      // The old mask stays until a row loads.
      if (found.some((row) => row.orderHash !== meta.orderHash)) {
        setFailed(true);
        if (!reloaded.current) onReloadMeta();
        reloaded.current = true;
        return;
      }
      setLoaded({ ids: key, rows: found });
    }, (error) => {
      if (!live) return;
      setLoading(false);
      if (error instanceof ReachNotLoaded) setNotice(NOT_HERE_YET);
      else setFailed(true);
    });
    return () => { live = false; };
    // versionOf and blend read meta, which is in the list.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fetchKey, meta, attempt, onReloadMeta]);

  const rows = useMemo(() => (loaded && loaded.ids === ids ? loaded.rows : null), [loaded, ids]);
  const areas = useMemo(() => (rows ? combinePins(rows.map((row) => row.p50), limitsKey.split(",").map(Number)) : null), [rows, limitsKey]);
  const shownView: ReachView = pins.length > 1 ? view : "all";
  const mask = useMemo(() => {
    if (pins.length === 0) return new Uint8Array(meta.order.length);
    return areas ? reachMask(areas, shownView) : null;
  }, [areas, shownView, pins.length, meta.order.length]);
  const shown = mask ? mask.reduce((count, value) => count + (value === 0 ? 1 : 0), 0) : -1;

  useEffect(() => {
    // A pin still loading keeps the mask that was shown.
    if (!mask || mask === shownMask.current) return;
    shownMask.current = mask;
    painter?.show(mask, 0);
  }, [painter, mask]);
  useEffect(() => { if (painter && shownMask.current) painter.show(shownMask.current, 0); }, [painter]);

  useEffect(() => {
    const controller = controllerOf(map);
    if (!controller) return;
    const hover = rows ? rows.map((row, position) => ({ row, weak: weakOf(pins[position]), rules: reachRules(meta, pins[position].mode) })) : [];
    const exact = !!blend && pins.some((pin) => pin.at);
    controller.reachTooltip = (id) => reachPinsHoverLines(id, hover, areas, shownView, meta.order, exact);
    return () => { controller.reachTooltip = null; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [map, rows, areas, shownView, meta, blend, fetchKey]);

  useEffect(() => {
    const several = pins.length > 1;
    const markers = pins.map((pin, position) => {
      const element = document.createElement("div");
      element.className = "reach-pin";
      element.dataset.testid = "reach-pin";
      element.setAttribute("aria-hidden", "true");
      element.innerHTML = renderToStaticMarkup(<Dot colour="var(--ink)" size={22} />);
      const words = [several ? `Pin ${position + 1}` : null, pin.at ? null : "Area centre"].filter(Boolean).join(" · ");
      if (words) {
        const label = document.createElement("span");
        label.className = "knit-place-label";
        label.textContent = words;
        element.append(label);
      }
      return new maplibregl.Marker({ element }).setLngLat(pin.at ?? meta.points[index.get(pin.lsoaId)!]).addTo(map);
    });
    return () => markers.forEach((marker) => marker.remove());
    // Markers follow the pins and their taps, not their settings.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [map, ids, pins.map((pin) => pin.at?.join("/") ?? "").join(), meta.points, index]);

  const addressKey = pins.map((pin) => [pin.lsoaId, pin.mode, pin.band, pin.minutes].join(":")).join("|");
  useEffect(() => {
    if (sliding) return;
    onAddress(reachQuery({ pins: heldPins.current, band: draft.band, minutes: draft.minutes, mode: draft.mode, view }));
  }, [addressKey, sliding, view, draft, onAddress]);
  useEffect(() => () => onAddress(""), [onAddress]);

  useTapToPlace(map, placing, (point) => {
    setPlacing(false);
    const at: [number, number] = [point.longitude, point.latitude];
    void resolveReachPin(map, at, new Set(meta.order)).then(async (result) => {
      if (result.kind === "outside" && result.id && onOutside && pins.length < MAX_REACH_PINS) {
        // Every pin moves to England's matrix with this one; the panel starts again there (the host's key).
        const next = [...pins, { ...(pins[focus] ?? draft), lsoaId: result.id as GeographyId, at }];
        const moved = await onOutside({
          pins: next.map((pin) => pin.lsoaId), band: draft.band, minutes: draft.minutes, mode: draft.mode, view,
          settings: next.map(({ band: b, mode: m, minutes: n }) => ({ band: b, mode: m, minutes: n })), at: next.map((pin) => pin.at),
        });
        if (moved) return;
      }
      setNotice(result.kind === "pin" ? null : result.kind === "again" ? "Tap again" : result.kind === "zoom" ? null : OUTSIDE[coverage]);
      if (result.kind === "pin") addPin({ lsoaId: result.id as GeographyId, at });
      else if (result.kind === "again" || pins.length === 0) setPlacing(true);
    });
  });

  function addPin(pin: ReachPin) {
    setPins((held) => {
      // A second tap in the same area is a new pin only when exact pins tell the two apart.
      if (held.length >= MAX_REACH_PINS || (!blend || !pin.at) && held.some((entry) => entry.lsoaId === pin.lsoaId)) return held;
      return [...held, { ...(held[focus] ?? draft), ...pin } as HeldPin];
    });
    setActive(MAX_REACH_PINS);  // the newest pin: focus stops at the last one
  }

  function edit(change: Partial<ReachPinSettings>) {
    if (pins.length === 0) setDraft((held) => ({ ...held, ...change }));
    else setPins((held) => held.map((pin, position) => (position === focus ? { ...pin, ...change } : pin)));
  }

  const slide = (value: number) => {
    setSliding(true);
    edit({ minutes: value });
  };
  const release = () => setSliding(false);
  const canPinSelected = !!selected && index.has(selected) && pins.length < MAX_REACH_PINS && !pins.some((pin) => pin.lsoaId === selected);
  const status = notice ?? (failed ? LOAD_FAILED : zoom < REACH_MASK_MIN_ZOOM ? "Zoom in to see reach" : loading ? "Loading reach" : null);
  const at = (minutes - REACH_MIN_MINUTES) / (REACH_MAX_MINUTES - REACH_MIN_MINUTES);
  const several = pins.length > 1;
  const labelOf = (pin: ReachPinSettings) => [
    pin.mode === DEFAULT_REACH_MODE ? meta.bands.find((entry) => entry.id === pin.band)?.label : meta.modes?.find((entry) => entry.id === pin.mode)?.label,
    `${pin.minutes} min`,
  ].filter(Boolean).join(" · ");

  const summary = several ? reachPinsLegendLine(pins, shownView, shown) : [
    `≤${minutes} min`, way?.label, street ? null : current?.label,
  ].filter(Boolean).join(" · ");

  const details = (
    <div className="reach-panel__details" data-testid="reach-details">
      {pins.length > 0 && (
        <ul className="reach-panel__pins" aria-label="Pins">
          {pins.map((pin, position) => (
            <li key={`${pin.lsoaId}:${position}`} data-testid="reach-pin-row">
              <Dot colour="var(--ink)" size={14} />
              <button type="button" className="reach-panel__pin" aria-pressed={several ? position === focus : undefined} disabled={!several}
                data-testid={`reach-pick-${position + 1}`} onClick={() => setActive(position)}>
                Pin {position + 1}{pin.at ? "" : " · Area centre"}{several ? ` · ${labelOf(pin)}` : ""}
              </button>
              <button type="button" className="reach-panel__remove" aria-label={`Remove pin ${position + 1}`} data-testid={`reach-remove-${position + 1}`}
                onClick={() => { setPins((held) => held.filter((_, kept) => kept !== position)); setActive(0); }}>Remove</button>
            </li>
          ))}
        </ul>
      )}
      {(pins.length > 0 && pins.length < MAX_REACH_PINS || canPinSelected) && (
        <div className="reach-panel__actions">
          {pins.length > 0 && pins.length < MAX_REACH_PINS && (
            <button type="button" aria-pressed={placing} data-testid="reach-second-pin" onClick={() => { setNotice(null); setPlacing(!placing); }}>
              {placing ? "Tap the map" : pins.length === 1 ? "Add a second pin" : "Add another pin"}
            </button>
          )}
          {canPinSelected && (
            <button type="button" data-testid="reach-pin-area" onClick={() => { setPlacing(false); addPin({ lsoaId: selected!, at: null }); }}>Pin this area</button>
          )}
        </div>
      )}
      {several && (
        <SubGroup label="Show" testId="reach-views">
          <div className="show-sub__chips">
            <button type="button" aria-pressed={view === "all"} data-testid="reach-view-all" onClick={() => setView("all")}>Within every limit</button>
            <button type="button" aria-pressed={view === "fairest"} data-testid="reach-view-fairest" onClick={() => setView("fairest")}>Fairest</button>
          </div>
        </SubGroup>
      )}
      {choices.length > 1 && (
        <SubGroup label={several ? `How, pin ${focus + 1}` : "How"} testId="reach-modes">
          <div className="show-sub__chips">
            {choices.map((entry) => (
              <button key={entry.id} type="button" aria-pressed={mode === entry.id} disabled={entry.status !== "ready"}
                data-testid={`reach-mode-${entry.id}`} onClick={() => edit({ mode: entry.id as ReachModeId })}>{entry.label}</button>
            ))}
          </div>
        </SubGroup>
      )}
      {!street && <SubGroup label={several ? `When, pin ${focus + 1}` : "When"} testId="reach-bands">
        <div className="show-sub__chips">
          {meta.bands.map((entry) => (
            <button key={entry.id} type="button" aria-pressed={band === entry.id} disabled={entry.status !== "ready"} title={entry.departure}
              data-testid={`reach-band-${entry.id}`} onClick={() => edit({ band: entry.id as ReachBandId })}>{entry.label}</button>
          ))}
        </div>
      </SubGroup>}
      {!street && current?.confidence === "low" && current.caveat && <p className="reach-panel__caveat" data-testid="reach-caveat">{current.caveat}</p>}
      {(street && way?.caveat || anyTransit && meta.caveats?.length) && (
        <details className="reach-panel__about" data-testid="reach-about">
          <summary>About these minutes</summary>
          {street && way?.caveat && <p className="reach-panel__caveat" data-testid="reach-mode-caveat">{way.caveat}</p>}
          {anyTransit && meta.caveats?.map((caveat) => <p key={caveat} className="reach-panel__caveat" data-testid="reach-model-caveat">{caveat}</p>)}
        </details>
      )}
    </div>
  );

  const toggle = (
    <button type="button" className="reach-panel__toggle" aria-expanded={!collapsed} data-testid="reach-collapse" onClick={onToggle}>
      {collapsed ? "Show" : "Hide"}
    </button>
  );

  if (collapsed) {
    return (
      <div className="legend-range reach-panel" role="group" aria-label="Reach" data-testid="reach-panel" data-collapsed>
        <div className="reach-panel__head">
          <p className="reach-panel__summary" data-testid="reach-summary">{summary}</p>
          {toggle}
        </div>
        <p className="reach-panel__credit" data-testid="reach-attribution">{reachCredit(meta)}</p>
      </div>
    );
  }

  return (
    <div className="legend-range reach-panel" role="group" aria-label="Reach" data-testid="reach-panel" data-loading={loading || undefined}>
      <div className="reach-panel__head">
        <p className="reach-panel__line" data-testid="reach-line">{reachPinsLegendLine(pins, shownView, shown)}</p>
        {toggle}
      </div>
      <div className="reach-panel__strip">
        <div className="legend-range__slider reach-panel__slider">
          <span className="legend-range__in" aria-hidden="true" style={{ "--from": 0, "--to": at.toFixed(4) } as CSSProperties} />
          <input type="range" className="legend-range__input" min={REACH_MIN_MINUTES} max={REACH_MAX_MINUTES} step={REACH_MINUTES_STEP} value={minutes}
            aria-label={several ? `Minutes to pin ${focus + 1}` : "Minutes to the pin"} aria-valuetext={`${minutes} minutes`} data-testid="reach-minutes"
            onChange={(event) => slide(Number(event.target.value))}
            onPointerUp={release} onKeyUp={release} onBlur={release} onTouchEnd={release} />
        </div>
        <output className="reach-panel__minutes" data-testid="reach-minutes-value">{several ? `Pin ${focus + 1}: ` : ""}{minutes} min</output>
        <button type="button" className="reach-panel__more" aria-haspopup="dialog" aria-expanded={sheetOpen} data-testid="reach-more"
          onClick={() => openMapSheet(SHEET_ID)}>More</button>
      </div>
      <p className="reach-panel__status" role="status" data-testid="reach-status" hidden={!status}>
        {status}
        {failed && !notice && <button type="button" className="reach-panel__retry" onClick={() => setAttempt((count) => count + 1)}>Try again</button>}
      </p>
      {!sheetOpen && details}
      <p className="reach-panel__credit" data-testid="reach-attribution">{reachCredit(meta)}</p>
      {sheetOpen && <MapSheet id={SHEET_ID} title="Reach" testId="reach-sheet" onClose={() => closeMapSheet(SHEET_ID)}>{details}</MapSheet>}
    </div>
  );
}
