"use client";

import { useEffect, useState } from "react";

import { addressLabel } from "@/lib/place-kinds";

export interface PlaceOption { key: string; text: string; label: string; latitude: number; longitude: number }

type StationRow = { stationId: string; name: string; center: [number, number] };
type SearchRow = { geographyId: string; addressId?: string | null; label: string; center?: [number, number] | null };

/**
 * Up to four stations and four search results, each line once: neighbourhoods that share a name and district
 * ("King's Cross & Bloomsbury North · WC1H", three areas) read as one suggestion, the first (best) of them.
 */
export function placeOptionsFrom(stations: readonly StationRow[], found: readonly SearchRow[]): PlaceOption[] {
  const once = <T extends PlaceOption>(rows: T[]) => rows.filter((row, index) => rows.findIndex((other) => other.text === row.text) === index);
  const fromStations = once(stations.map((station) => ({
    key: station.stationId, text: `Station: ${station.name}`, label: station.name,
    longitude: station.center[0], latitude: station.center[1] }))).slice(0, 4);
  const fromSearch = once(found.filter((row) => row.center).map((row) => ({
    key: row.addressId ?? row.geographyId, text: row.label, label: addressLabel(row.label),
    longitude: row.center![0], latitude: row.center![1] }))).slice(0, 4);
  return [...fromStations, ...fromSearch];
}

/** Stations and addresses for a typed place ("King's Cross", "N5 1AA"): four of each, debounced. */
export function usePlaceOptions(query: string): PlaceOption[] {
  const [options, setOptions] = useState<PlaceOption[]>([]);
  useEffect(() => {
    const needle = query.trim();
    if (needle.length < 2) {
      setOptions([]);
      return;
    }
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      const encoded = encodeURIComponent(needle);
      void Promise.all([
        fetchJson<{ results: StationRow[] }>(`/api/v1/stations?q=${encoded}`, controller.signal),
        fetchJson<{ results: SearchRow[] }>(`/api/v1/search?q=${encoded}`, controller.signal),
      ]).then(([stations, found]) => {
        if (controller.signal.aborted) return;
        setOptions(placeOptionsFrom(stations?.results ?? [], found?.results ?? []));
      });
    }, 250);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [query]);
  return options;
}

async function fetchJson<T>(url: string, signal: AbortSignal): Promise<T | null> {
  try {
    const response = await fetch(url, { signal });
    return response.ok ? (await response.json()) as T : null;
  } catch {
    return null;
  }
}
