"use client";

import { useEffect, useState } from "react";

import type { FlightAirport, FlightDestination, PlaceFlight } from "@/lib/flights";

/** flight-destination.v1, as the card reads it. */
export type DestinationRoutes = { airports: FlightAirport[] } & Pick<PlaceFlight, "routeSource" | "period">;

/** Destinations with a direct flight from England for a typed town, airport or code ("palma", "PMI"), debounced. */
export function useFlightOptions(query: string, active: boolean): FlightDestination[] {
  const [options, setOptions] = useState<FlightDestination[]>([]);
  useEffect(() => {
    const needle = query.trim();
    if (!active || needle.length < 2) {
      setOptions([]);
      return;
    }
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      void fetch(`/api/v1/flights/destinations?q=${encodeURIComponent(needle)}`, { signal: controller.signal })
        .then((response) => (response.ok ? response.json() : null))
        .then((body: { results?: FlightDestination[] } | null) => { if (!controller.signal.aborted) setOptions(body?.results ?? []); })
        .catch(() => undefined);
    }, 250);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [query, active]);
  return options;
}

/** The English airports with a direct route to a destination and the routes' source (the card's lines). */
export function useFlightAirports(iata: string | null): DestinationRoutes | null {
  const [routes, setRoutes] = useState<DestinationRoutes | null>(null);
  useEffect(() => {
    if (!iata) return;
    const controller = new AbortController();
    void fetch(`/api/v1/flights/destinations/${encodeURIComponent(iata)}`, { signal: controller.signal })
      .then((response) => (response.ok ? response.json() : null))
      .then((body: DestinationRoutes | null) => {
        if (!controller.signal.aborted) setRoutes(body ? { airports: body.airports ?? [], routeSource: body.routeSource, period: body.period } : null);
      })
      .catch(() => undefined);
    return () => controller.abort();
  }, [iata]);
  return routes;
}
