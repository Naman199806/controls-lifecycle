/** Display rules of the roll-up (brief 219). Pure; unit-tested. The maths itself is the API's. */

import { minutesText } from "../metric-source/format";

export const STATUS_LABEL: Record<string, string> = {
  trusted: "Trusted", not_yet_trusted: "Not yet trusted", no_data: "No data",
};
export const STATUS_TONE: Record<string, "success" | "danger" | "neutral"> = {
  trusted: "success", not_yet_trusted: "danger", no_data: "neutral",
};

/** "Filler line 1 (12 min), Press (3 min)", largest first as the API sends them; the rest counted. */
export function lineList(lines: readonly { line_name: string; minutes: number }[], shown = 3): string {
  const head = lines.slice(0, shown).map((l) => `${l.line_name} (${minutesText(l.minutes)})`).join(", ");
  return lines.length > shown ? `${head} and ${lines.length - shown} more` : head;
}
