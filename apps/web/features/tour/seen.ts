/** The little of the tour every page needs: its names, whether it was seen, and what the address bar asks for. The steps
 *  and the card (./tour-running) load when a tour starts. */
export const TOUR_NAME = "Take the tour";
export const DEMO_TOUR_NAME = "Sales demo";
export const SEEN_KEY = "racklore.tour.seen";

export type TourMode = "first-day" | "demo";

/** Which tour the address bar asks for: `?tour=1` the first-day tour, `?tour=demo` the sales demo. */
export function tourModeRequested(search: string): TourMode | null {
  const v = new URLSearchParams(search).get("tour");
  return v === "demo" ? "demo" : v === "1" ? "first-day" : null;
}

export function readSeen(storage: Pick<Storage, "getItem"> | undefined): boolean {
  try {
    return storage?.getItem(SEEN_KEY) === "1";
  } catch {
    return false;
  }
}

export function writeSeen(storage: Pick<Storage, "setItem"> | undefined): void {
  try {
    storage?.setItem(SEEN_KEY, "1");
  } catch {
    /* private mode or storage disabled: the tour just isn't remembered */
  }
}
