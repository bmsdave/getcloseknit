import { saveHomePoint } from "./home-point";
import { clearMapSetup } from "./map-setup";

/** /privacy's "Clear my data": the map setup and the schools comparison's home point this browser keeps. */
export function clearDeviceData(): void {
  clearMapSetup();
  saveHomePoint(null);
}
