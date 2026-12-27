/** Weekly line review (brief 212). The envelope comes from the generated OpenAPI types; the report inside is built by
 *  rules.weekly_review (fixed rules, no model) and typed here because the API schema carries it as an open object. */
import type { components } from "@/lib/api/schema";

export type ReviewEnvelope = components["schemas"]["WeeklyReviewOut"];

export interface SourceLink { label: string; href: string; rows: number }

export interface KpiRow {
  key: "availability" | "performance" | "quality" | "oee";
  label: string; unit: "%";
  value: number | null; last_week: number | null; avg_4w: number | null; avg_weeks: number;
  vs_last_points: number | null; vs_avg_points: number | null;
  reference: string; source: SourceLink;
}

export interface LossItem {
  rank: number; key: string; label: string; minutes: number; stops: number; share: number; no_reason: boolean;
  rows: string[]; rows_total: number; source: SourceLink;
}

export interface FixItem {
  ticket_id: string; number: string; title: string; fault: string; done_at: string;
  week_minutes: number; month_minutes: number; before_stops: number; before_minutes: number;
  after_stops: number; after_minutes: number; elapsed_days: number; saved: number; no_baseline: boolean; source: SourceLink;
}

export interface TeamRow { team: string; opened: number; closed: number; overdue: number }
export interface RiskProject { id: string; title: string; status: string; owner: string; due_date: string; reason: string }
export interface BookChange { id: string; ref: string; title: string; published_at: string; kind: string }

export interface Trust {
  state: "trusted" | "not_yet_trusted";
  reasons: string[]; gap_days: string[]; sample: boolean;
  coverage: { state: "coming_soon" | "ok"; value: number | null; min: number };
  badges: { state: "coming_soon" | "ok"; items: { label: string; tone?: string }[] };
}

export interface Report {
  version: number; line_id: string; line_name: string; sample: boolean; generated_at: string; reference: string;
  week: { monday: string; sunday: string; label: string; tz: string; start: string; end: string; hours: number };
  kpis: KpiRow[]; has_counts: boolean; unplanned_minutes: number; stops: number;
  /** Brief 357: absent in reports published before it, which keep the numbers they were published with. */
  downtime_minutes?: number; downtime?: import("@/components/metric/downtime-source").Downtime | null;
  losses: { total_minutes: number; items: LossItem[]; others_minutes: number; reference: string };
  fixes: { week_minutes: number; month_minutes: number; count: number; items: FixItem[]; reference: string; source: SourceLink };
  tickets: { teams: TeamRow[]; source: SourceLink };
  projects: { at_risk: RiskProject[]; source: SourceLink };
  book: { changes: BookChange[]; source: SourceLink };
  reason_share: number | null;
  trust: Trust;
  /** What of the week was not read (brief 358); absent when nothing is missing. */
  not_read?: import("@/features/kpis/gap-notice").NotRead | null;
}

export type Review = Omit<ReviewEnvelope, "report"> & { report: Report };

/** The screens of meeting mode and the sections of the page, in reading order. */
export const SECTION_KEYS = ["summary", "losses", "fixes", "tickets", "projects", "book", "actions"] as const;
export type SectionKey = (typeof SECTION_KEYS)[number];
