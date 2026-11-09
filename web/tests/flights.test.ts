import assert from "node:assert/strict";
import test from "node:test";

import { assertPlaces, type MatchComponent, type PlacePreference } from "../src/lib/contracts";
import { DEFAULT_PROFILE } from "../src/lib/fixtures";
import {
  airportShort, asksForFlights, destinationQuery, destinationText, doorAtLimit, flightCriterion, flightRowValue,
  type FlightAirport, type PlaceFlight,
} from "../src/lib/flights";
import { hoursMinutes, itemLine, itemMeasure, valueWords } from "../src/lib/match-words";
import { decodeSharedProfile, encodeShareLink } from "../src/lib/profile-state";

const PALMA = { iata: "PMI", name: "Palma de Mallorca", airportName: "Palma de Mallorca Airport", country: "Spain",
  latitude: 39.55, longitude: 2.74, ukAirports: 12 };
const airport = (iata: string, name: string, minutes: number | null, seasonal = false): FlightAirport => ({
  iata, name, latitude: 51, longitude: 0, months: seasonal ? [5, 6, 7, 8, 9, 10] : [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12],
  monthsLabel: seasonal ? "May–Oct" : "all year", seasonal, maybeEnded: false, mostlyCharter: false, flightMinutes: 138, minutes });
const flight = (airports: FlightAirport[], best: string | null, door: number | null, allYear?: string): PlaceFlight => ({
  destination: { iata: "PMI", name: "Palma" }, airport: best, bufferMinutes: 120, doorMinutes: door, airports,
  ...(allYear ? { allYear } : {}), routeSource: "eurostat", period: { start: "2024-01", end: "2024-12" }, attribution: [], caveats: [] });

test("a picked destination adds a 60-minute place to the airport", () => {
  const criterion = flightCriterion(PALMA, []);
  assert.deepEqual(criterion, { kind: "place", id: "flights-pmi", label: "Flights · Palma de Mallorca",
    target: { kind: "flight", destination: "PMI" }, mode: "transit", targetMinutes: 60, must: false });
  assert.deepEqual(destinationText(PALMA), { text: "Palma de Mallorca · PMI", sub: "Spain · 12 UK airports" });
});

test("typing flights offers Flights to, and the destination is what follows", () => {
  assert.ok(asksForFlights("flights to palma"));
  assert.ok(asksForFlights("fly"));
  assert.ok(!asksForFlights("Finsbury Park"));
  assert.ok(!asksForFlights("Flat 3, Highbury"));
  assert.equal(destinationQuery("flights to palma"), "palma");
  assert.equal(destinationQuery("Barcelona"), "Barcelona");
});

test("the card names minutes to the airport; the door line adds 2 h and the flight", () => {
  const place = { ...flightCriterion(PALMA, []), label: "Flights · Palma" };
  assert.equal(itemLine(place, DEFAULT_PROFILE), "≤ 60 min to the airport · up to 90");
  assert.equal(itemLine({ ...place, must: true }, DEFAULT_PROFILE), "≤ 60 min to the airport");
  assert.equal(itemMeasure(place), "to the airport");
  assert.equal(doorAtLimit(60, 138, "Palma"), "≈ 5 h 20 door to Palma at 60 min");
  assert.equal(doorAtLimit(60, null, "Palma"), null);
  const component = { rawValue: 80, quality: "observed", detail: { airport: "LGW" } } as unknown as MatchComponent;
  assert.equal(valueWords(place, component, DEFAULT_PROFILE), "Palma 1 h 20 · LGW");
  assert.equal(hoursMinutes(45), "45 min");
  assert.equal(hoursMinutes(120), "2 h 00");
});

test("the area card line: nearest airport, months, door to destination, an all-year fallback", () => {
  const gatwick = airport("LGW", "London Gatwick Airport", 80);
  assert.equal(airportShort("London Gatwick Airport"), "Gatwick");
  assert.equal(flightRowValue(flight([gatwick], "LGW", 340), "Palma"),
    "1 h 20 to Gatwick · direct, all year · ≈ 5 h 40 door to Palma");
  const seasonal = airport("LHR", "London Heathrow Airport", 95, true);
  const stansted = airport("STN", "London Stansted Airport", 120);
  assert.equal(flightRowValue(flight([seasonal, stansted], "LHR", 355, "STN"), "Menorca"),
    "1 h 35 to Heathrow · direct, May–Oct · ≈ 5 h 55 door to Menorca · all year: Stansted · 2 h 00");
  assert.equal(flightRowValue(flight([airport("LTN", "London Luton Airport", null)], null, null), "Reykjavík"),
    "no direct flight within 2 h");
});

test("a flight place validates and survives a share link", () => {
  const place: PlacePreference = { id: "flights-pmi", label: "Flights · Palma", target: { kind: "flight", destination: "PMI" },
    mode: "car", targetMinutes: 45, weight: 3, must: false };
  assertPlaces([place]);
  assert.throws(() => assertPlaces([{ ...place, target: { kind: "flight", destination: "pmi" } }]), /flight destination/);
  const decoded = decodeSharedProfile(encodeShareLink({ ...DEFAULT_PROFILE, places: [place] }))!;
  assert.deepEqual(decoded.places?.[0].target, { kind: "flight", destination: "PMI" });
});
