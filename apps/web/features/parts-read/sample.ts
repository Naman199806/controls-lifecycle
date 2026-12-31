/** Sample data for the pages with no API: a 12-minute stretch not read, in which the sample counter moved by 40. */
import type { PartsNotRead } from "./logic";

export function sampleNotRead(day: string, hour = "17", good = 40): PartsNotRead {
  return { good, reject: 0, at_least: false, across: [],
    stretches: [{ start: `${day}T${hour}:00:00Z`, end: `${day}T${hour}:12:00Z`, good, reject: 0, at_least: false }] };
}
