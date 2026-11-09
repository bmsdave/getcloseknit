"use client";

import { useState } from "react";

import { clearDeviceData } from "@/lib/device-data";

/**
 * /privacy's "Clear my data": forgets the map setup this browser keeps (layer, Show and
 * its filters, the view, the map colours and 2D/3D) and the home postcode for comparing schools, so the map
 * opens with its defaults again.
 */
export function ClearDeviceData() {
  const [cleared, setCleared] = useState(false);
  return (
    <p className="analytics-toggle" data-testid="clear-device-data">
      <button type="button" className="chip-button" data-testid="clear-device-data-button" onClick={() => {
        clearDeviceData();
        setCleared(true);
      }}>Clear my data</button>{" "}
      <span role="status">{cleared ? "Cleared from this browser." : ""}</span>
    </p>
  );
}
