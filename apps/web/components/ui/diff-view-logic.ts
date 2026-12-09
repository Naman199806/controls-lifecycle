/** Pure parts of DiffView: the sign shown and the word a screen reader hears for each diff op. */
export interface DiffLine { op: "+" | "-" | " "; text: string }

export function diffOpSign(op: DiffLine["op"]): string {
  return op === " " ? "" : op === "-" ? "\u2212" : "+";
}

export function diffOpSpeech(op: DiffLine["op"]): string {
  return op === "+" ? "Added: " : op === "-" ? "Removed: " : "";
}
