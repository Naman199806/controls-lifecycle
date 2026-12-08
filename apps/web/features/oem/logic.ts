/** Pure helpers for the OEM portal (brief 100). Unit-tested in logic.test.ts. */
import type {
  FaultCodeEntry, FieldStat, PublicationKind, Reach, Severity, ShareChoice, StatKind,
} from "./types";

export const K_MIN_PLANTS = 3;

export const KIND_LABEL: Record<PublicationKind, string> = {
  manual: "Manual",
  fault_code_set: "Fault-code set",
  service_bulletin: "Service bulletin",
};

export const SEVERITY_LABEL: Record<Severity, string> = { info: "Info", advisory: "Advisory", urgent: "Urgent" };
export const SEVERITY_TONE: Record<Severity, "info" | "accent" | "danger"> = { info: "info", advisory: "accent", urgent: "danger" };

export const STAT_LABEL: Record<StatKind, string> = {
  fault_code: "Top fault codes",
  part_interval: "Part replacement intervals",
  mtbf: "Mean time between failures",
  common_fix: "Common fixes (root-cause category)",
};

export const SHARE_OPTIONS: { key: keyof ShareChoice; label: string; hint: string }[] = [
  { key: "fault_counts", label: "Failure counts by fault code", hint: "How often each fault code occurred on their machines." },
  { key: "part_failures", label: "Part failures", hint: "Days between replacements of the same part number." },
  { key: "mtbf", label: "MTBF", hint: "Stops per machine over the period, as a number of days." },
  { key: "fixes", label: "Root-cause categories", hint: "The 6M category of approved problem reports, never their text." },
];

export const NEVER_SHARED = ["Plant, line and machine names", "People", "Free text (notes, root-cause text, summaries)", "Documents and files"];

/** "Shared with Krones: fault counts, MTBF" style summary; "Not shared" when nothing is on. */
export function shareSummary(choice: ShareChoice | null | undefined): string {
  if (!choice) return "Not shared";
  const on = SHARE_OPTIONS.filter((o) => choice[o.key]).map((o) => (o.label === "MTBF" ? o.label : o.label.toLowerCase()));
  return on.length ? `Sharing ${on.join(", ")}` : "Not shared";
}

/** What a publish told the OEM about bulletin reach. The number only from k plants up. */
export function reachText(reach: Reach | null | undefined): string | null {
  if (!reach) return null;
  if (reach.fewer_than_k || reach.plants == null) return `Fewer than ${reach.k} plants run this model, so we do not show a number.`;
  return `${reach.plants} plants run this model and see the bulletin on their line.`;
}

export function statValue(s: FieldStat): string {
  if (s.kind === "part_interval") return s.value != null ? `${fmtDays(s.value)} typical` : "n/a";
  if (s.kind === "mtbf") return s.value != null ? fmtDays(s.value) : "n/a";
  return `${s.event_count.toLocaleString("en-US")} ${s.event_count === 1 ? "time" : "times"}`;
}

export function fmtDays(d: number): string {
  if (d >= 365) return `${(d / 365).toFixed(1)} years`;
  if (d >= 60) return `${Math.round(d / 30.4)} months`;
  return `${Math.round(d)} days`;
}

export const CATEGORY_LABEL: Record<string, string> = {
  man: "People / skills", machine: "Machine", method: "Method", material: "Material",
  measurement: "Measurement", environment: "Environment",
};

/** Stats grouped by model then kind, in the API's order. */
export function groupStats(items: FieldStat[]): { model: string; kinds: { kind: StatKind; rows: FieldStat[] }[] }[] {
  const order: StatKind[] = ["fault_code", "part_interval", "mtbf", "common_fix"];
  const models = new Map<string, Map<StatKind, FieldStat[]>>();
  for (const s of items) {
    const m = models.get(s.model) ?? new Map<StatKind, FieldStat[]>();
    m.set(s.kind, [...(m.get(s.kind) ?? []), s]);
    models.set(s.model, m);
  }
  return [...models.entries()].map(([model, kinds]) => ({
    model,
    kinds: order.filter((k) => kinds.has(k)).map((kind) => ({ kind, rows: kinds.get(kind)! })),
  }));
}

/** Parse pasted fault codes: one per line, "code | meaning | causes (; separated) | remedy" (tab or | separated).
 *  Returns codes plus 1-based line numbers that could not be read. */
export function parseFaultCodes(text: string): { codes: FaultCodeEntry[]; bad: number[] } {
  const codes: FaultCodeEntry[] = [];
  const bad: number[] = [];
  const seen = new Set<string>();
  text.split(/\r?\n/).forEach((raw, i) => {
    const line = raw.trim();
    if (!line || line.startsWith("#")) return;
    const parts = (line.includes("|") ? line.split("|") : line.split("\t")).map((p) => p.trim());
    const [code, meaning = "", causes = "", remedy = ""] = parts;
    const key = codeKey(code ?? "");
    if (!code || !key || code.length > 40 || seen.has(key) || !(meaning || causes || remedy)) {
      bad.push(i + 1);
      return;
    }
    seen.add(key);
    codes.push({
      code, meaning: meaning || null, remedy: remedy || null,
      causes: causes ? causes.split(";").map((c) => c.trim()).filter(Boolean) : [],
    });
  });
  return { codes, bad };
}

/** The fault-code library's lookup key: 'E-101' == 'e 101' -> 'E101'; 'AL.016' -> 'AL16'. */
export function codeKey(raw: string): string {
  return raw.toUpperCase().replace(/[^A-Z0-9]/g, "").replace(/(?<!\d)0+(?=\d)/g, "");
}

export function isHttps(url: string): boolean {
  return /^https:\/\/[^\s/$.?#][^\s]*$/i.test(url.trim());
}

export function oemHref(path: "" | "join" | "field-stats" | "publications/new" | `publications/${string}`): string {
  return path ? `/oem/${path}` : "/oem";
}
