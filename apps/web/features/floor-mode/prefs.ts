/** Brief 304: what a floor page outside /floor applies from this device's floor settings. Pure, so it is tested in node.
 *  Glare follows the saved sunlight switch. Glove mode is on by default inside /floor, but on the other pages (which a
 *  desk also uses) only once somebody has turned it on for this device. */
import { parseDisplay } from "../floor/display";

/** Set when a person switches glove mode themselves. */
export const GLOVE_CHOSEN_KEY = "racklore.floor.glove.chosen.v1";

export function offFloor(displayRaw: string | null, chosenRaw: string | null): { glove: boolean; contrast: boolean } {
  const d = parseDisplay(displayRaw);
  return { glove: chosenRaw === "1" && d.glove, contrast: d.contrast };
}
