/** Me hub (brief 232): the tabs and their addresses. Pure, so it is unit-tested. */
export const TABS = [
  { key: "overview", label: "Overview" },
  { key: "work", label: "My work" },
  { key: "scorecard", label: "Scorecard" },
  { key: "contribution", label: "Contribution" },
  { key: "goals", label: "Goals" },
  { key: "alerts", label: "Alerts" },
  { key: "setup", label: "Setup" },
] as const;

export type TabKey = (typeof TABS)[number]["key"];

export const parseTab = (value: string | null | undefined): TabKey => TABS.find((t) => t.key === value)?.key ?? "overview";
export const tabHref = (key: TabKey) => (key === "overview" ? "/me" : `/me?tab=${key}`);

export type RecordKind = "record" | "one-pager";
export const recordKind = (value: string | null | undefined): RecordKind => (value === "one-pager" ? "one-pager" : "record");
export const contributionHref = (view: RecordKind, period: string) =>
  `${tabHref("contribution")}&view=${view}&period=${encodeURIComponent(period)}`;

/** A KPI value for a card. A missing number is never shown as zero. */
export function kpiText(value: number | null, unit: string): string {
  if (value === null) return "No data yet";
  const n = Math.round(value * 100) / 100;
  return unit === "%" ? `${n}%` : unit ? `${n} ${unit}` : `${n}`;
}

export const goalLabel = (status: string) => status.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
export const goalTone = (status: string): "success" | "accent" | "danger" | "neutral" =>
  status === "on_track" ? "success" : status === "at_risk" ? "accent" : status === "off_track" ? "danger" : "neutral";
