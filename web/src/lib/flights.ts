/**
 * My match's "Flights to" place (board "Flights · direct", docs/flights-2026-10/plan.md): a destination with a direct
 * flight from an English airport. The limit is minutes to the airport (default 60, 15–120); the door-to-destination
 * line adds a fixed 2 h at the airport and the flight time, and is never part of the score (api/area_api/flights.py).
 */
import type { MatchCriterion, PlacePreference } from "./contracts";
import { newPlaceId } from "./match-brief";
import { hoursMinutes } from "./match-words";

export const FLIGHT_DEFAULT_MINUTES = 60;
export const FLIGHT_MINUTES = { min: 15, max: 120, step: 5 } as const;
/** Fixed time at the airport in the door-to-destination line (flights.AIRPORT_MINUTES). */
export const AIRPORT_MINUTES = 120;

/** One answer of GET /api/v1/flights/destinations (flight-destinations.v1). */
export interface FlightDestination {
  iata: string;
  name: string;
  airportName: string;
  country: string;
  latitude: number;
  longitude: number;
  ukAirports: number;
}

/** One English airport with the route (flight-destination.v1, and area-commute's place.flight.airports). */
export interface FlightAirport {
  iata: string;
  name: string;
  latitude: number;
  longitude: number;
  months: number[];
  monthsLabel: string;
  seasonal: boolean;
  maybeEnded: boolean;
  mostlyCharter: boolean;
  flightMinutes: number;
  /** Area commute only: ground minutes in the place's mode (null: over two hours or not routed). */
  minutes?: number | null;
}

/** area-commute.v1 places[].flight. */
export interface PlaceFlight {
  destination: { iata: string; name: string; country?: string };
  airport: string | null;
  bufferMinutes: number;
  doorMinutes: number | null;
  airports: FlightAirport[];
  allYear?: string;
  routeSource: "caa" | "eurostat" | null;
  period: { start: string; end: string } | null;
  attribution: string[];
  caveats: string[];
}

/** The option line: "Palma de Mallorca · PMI", under it "Spain · 12 UK airports". */
export function destinationText(destination: FlightDestination): { text: string; sub: string } {
  const airports = destination.ukAirports === 1 ? "1 UK airport" : `${destination.ukAirports} UK airports`;
  return { text: `${destination.name} · ${destination.iata}`, sub: `${destination.country} · ${airports}` };
}

/** The card a picked destination adds: "Flights · Palma de Mallorca", ≤ 60 min to the airport by public transport. */
export function flightCriterion(destination: FlightDestination, places: PlacePreference[]): Extract<MatchCriterion, { kind: "place" }> {
  const label = `Flights · ${destination.name}`.slice(0, 60);
  return {
    kind: "place", id: newPlaceId(`flights-${destination.iata}`, places), label,
    target: { kind: "flight", destination: destination.iata }, mode: "transit", targetMinutes: FLIGHT_DEFAULT_MINUTES, must: false,
  };
}

/** True when a typed place asks for flights ("fly", "flights to palma"): Travel to offers "Flights to…". */
export function asksForFlights(query: string): boolean {
  return /^(fly\b|flying\b|flig|planes?\b|airports?\b)/i.test(query.trim());
}

/** What the query names once "flights to" is dropped: "flights to palma" -> "palma". */
export function destinationQuery(query: string): string {
  return query.trim().replace(/^(flights?|fly(ing)?|planes?)( (to|direct to|direct))?\s*/i, "");
}

/** "≈ 5 h 20 door to Palma at 60 min": the limit, the airport's 2 h and the shortest flight from England there. */
export function doorAtLimit(minutes: number, flightMinutes: number | null, destination: string): string | null {
  if (flightMinutes === null) return null;
  return `≈ ${hoursMinutes(roundFive(minutes + AIRPORT_MINUTES + flightMinutes))} door to ${destination} at ${minutes} min`;
}

export function roundFive(minutes: number): number {
  return 5 * Math.round(minutes / 5);
}

/** An airport's months in the card: "all year", "May–Oct", with the flags as words. */
export function airportNote(airport: FlightAirport): string {
  const notes = [airport.seasonal ? airport.monthsLabel : "all year"];
  if (airport.maybeEnded) notes.push("may have stopped: check with the airline");
  if (airport.mostlyCharter) notes.push("mostly charter / package holidays");
  return notes.join(" · ");
}

/** The source line under a flight card: "Eurostat routes 2024-01 – 2024-12, EU/EEA only". */
export function routeSourceLine(flight: Pick<PlaceFlight, "routeSource" | "period">): string | null {
  if (!flight.routeSource || !flight.period) return null;
  const span = `${flight.period.start} – ${flight.period.end}`;
  return flight.routeSource === "caa" ? `UK CAA passengers ${span}; not a timetable` : `Eurostat passengers ${span}, EU/EEA only; not a timetable`;
}

/** "London Gatwick Airport" -> "Gatwick", "Manchester Airport" -> "Manchester". */
export function airportShort(name: string): string {
  return name.replace(/^London /, "").replace(/ (International )?Airport$/, "").replace(/ International$/, "");
}

/**
 * The area card's line for a Flights to place (board "Area card · Getting around"):
 * "1 h 20 to Gatwick · direct, all year · ≈ 5 h 40 door to Palma"; a seasonal nearest adds the nearest all-year
 * airport; none within two hours: "no direct flight within 2 h".
 */
export function flightRowValue(flight: PlaceFlight | undefined, destination: string): string | null {
  if (!flight) return null;
  if (!flight.airports.length) return "no direct flight from England in the data";
  const best = flight.airports.find((airport) => airport.iata === flight.airport);
  if (!best || best.minutes == null) return "no direct flight within 2 h";
  const parts = [`${hoursMinutes(best.minutes)} to ${airportShort(best.name)}`, `direct, ${airportNote(best)}`];
  if (flight.doorMinutes != null) parts.push(`≈ ${hoursMinutes(flight.doorMinutes)} door to ${destination}`);
  const allYear = flight.allYear ? flight.airports.find((airport) => airport.iata === flight.allYear) : undefined;
  if (allYear?.minutes != null) parts.push(`all year: ${airportShort(allYear.name)} · ${hoursMinutes(allYear.minutes)}`);
  return parts.join(" · ");
}
