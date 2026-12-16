/** Display rules of the roll-up (brief 219). Pure; unit-tested. The maths itself is the API's. */

/** A 0..1 ratio as a percentage with one decimal, or null when there is nothing to show (never 0). */
export const pctValue = (ratio: number | null | undefined): number | null =>
  ratio == null ? null : Math.round(ratio * 1000) / 10;

export const pctText = (ratio: number | null | undefined): string => {
  const v = pctValue(ratio);
  return v == null ? "—" : `${v.toFixed(1)}%`;
};

export const STATUS_LABEL: Record<string, string> = {
  trusted: "Trusted", not_yet_trusted: "Not yet trusted", no_data: "No data",
};
export const STATUS_TONE: Record<string, "success" | "danger" | "neutral"> = {
  trusted: "success", not_yet_trusted: "danger", no_data: "neutral",
};

export const minutesText = (m: number): string => `${Math.round(m).toLocaleString("en-US")} min`;

export const signedMinutes = (m: number): string => `${m > 0 ? "+" : ""}${minutesText(m)}`;

/** "Filler line 1 (12 min), Press (3 min)", largest first as the API sends them; the rest counted. */
export function lineList(lines: readonly { line_name: string; minutes: number }[], shown = 3): string {
  const head = lines.slice(0, shown).map((l) => `${l.line_name} (${minutesText(l.minutes)})`).join(", ");
  return lines.length > shown ? `${head} and ${lines.length - shown} more` : head;
}
