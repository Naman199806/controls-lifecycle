/**
 * Lifecycle facts shown on the device page. The v1 API has no per-device lifecycle endpoint yet,
 * so offline mode uses the synthetic records below. Each fact carries its source and the date it was
 * checked. Confirmed facts (reviewed by a person) set the status; AI suggestions never do.
 */
import type { LifecycleStatus } from "../../components/ui/primitives";

export type FactKind = "confirmed" | "ai_suggestion";

export interface LifecycleFact {
  id: string;
  kind: FactKind;
  status: LifecycleStatus;
  /** Date the vendor status took effect (ISO date), when the source gives one. */
  effective_date?: string | null;
  /** Date someone (or the research job) last checked the source (ISO date). */
  checked_at: string;
  source_title: string;
  source_url: string;
  /** 0..1, AI suggestions only. */
  confidence?: number | null;
  successors?: string[];
  note?: string | null;
  synthetic?: boolean;
}

export interface DeviceProfile {
  description: string | null;
  facts: LifecycleFact[];
}

const SRC = "https://example.com/lifecycle";
const conf = (id: string, status: LifecycleStatus, effective: string | null, checked: string, title: string, extra: Partial<LifecycleFact> = {}): LifecycleFact =>
  ({ id, kind: "confirmed", status, effective_date: effective, checked_at: checked, source_title: title,
     source_url: `${SRC}/${id}`, synthetic: true, ...extra });
const ai = (id: string, status: LifecycleStatus, checked: string, confidence: number, title: string, extra: Partial<LifecycleFact> = {}): LifecycleFact =>
  ({ id, kind: "ai_suggestion", status, effective_date: null, checked_at: checked, source_title: title,
     source_url: `${SRC}/${id}`, confidence, synthetic: true, ...extra });

/** Synthetic demo records keyed by base catalog number. Not real vendor data. */
const PROFILES: Record<string, DeviceProfile> = {
  "1756-L61": {
    description: "ControlLogix controller, 2 MB user memory",
    facts: [
      conf("l61-2017", "active_mature", "2017-03-01", "2026-11-20", "Demo vendor lifecycle notice (synthetic)"),
      conf("l61-2025", "discontinued", "2025-06-30", "2026-11-20", "Demo vendor discontinuation notice (synthetic)",
        { successors: ["1756-L81E", "1756-L83E"] }),
    ],
  },
  "1756-ENBT": {
    description: "ControlLogix EtherNet/IP bridge module",
    facts: [
      conf("enbt-2016", "active_mature", "2016-09-01", "2026-10-14", "Demo vendor lifecycle notice (synthetic)"),
      conf("enbt-2022", "end_of_life", "2022-12-31", "2026-10-14", "Demo end-of-life bulletin (synthetic)",
        { successors: ["1756-EN2T"] }),
      ai("enbt-ai-1", "discontinued", "2026-12-02", 0.64, "Demo distributor page (synthetic)",
        { note: "Page says the part is no longer orderable. Not yet confirmed against the vendor notice." }),
    ],
  },
  "1756-IB16": {
    description: "ControlLogix 16-point DC input module",
    facts: [
      conf("ib16-2024", "active", null, "2026-10-02", "Demo vendor product page (synthetic)"),
      ai("ib16-ai-1", "active_mature", "2026-12-01", 0.58, "Demo distributor page (synthetic)",
        { note: "Wording on the page is ambiguous about the status." }),
    ],
  },
  "1756-OB16E": {
    description: "ControlLogix 16-point DC output module, electronically fused",
    facts: [conf("ob16e-2024", "active", null, "2026-10-02", "Demo vendor product page (synthetic)")],
  },
  "20G1ANC022JN0NNNNN": {
    description: "AC drive, 480 V class",
    facts: [ai("20g-ai-1", "active", "2026-11-28", 0.71, "Demo vendor product page (synthetic)")],
  },
};

const base = (c: string) => c.trim().toUpperCase().replace(/\s+/g, " ").split("/")[0];

export function mockProfile(catalog: string): DeviceProfile {
  return PROFILES[base(catalog)] ?? { description: null, facts: [] };
}

/** Newest first: by effective date, then by checked date. */
export function sortFacts(facts: LifecycleFact[]): LifecycleFact[] {
  const key = (f: LifecycleFact) => `${f.effective_date ?? f.checked_at}|${f.checked_at}`;
  return [...facts].sort((a, b) => key(b).localeCompare(key(a)));
}

/** Status shown in the header: the newest confirmed fact. AI suggestions alone give "unknown". */
export function currentStatus(facts: LifecycleFact[]): LifecycleStatus {
  const confirmed = sortFacts(facts).find((f) => f.kind === "confirmed");
  return confirmed?.status ?? "unknown";
}

export function pendingSuggestions(facts: LifecycleFact[]): number {
  return facts.filter((f) => f.kind === "ai_suggestion").length;
}
