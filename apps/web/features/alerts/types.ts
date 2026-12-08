/**
 * Alert API shapes. They mirror the pydantic models in services/api/src/api/routes/alerts.py.
 * Swap these for `components["schemas"][...]` from lib/api/schema.d.ts once main.py registers the
 * router and contracts/openapi.json is regenerated (see the PR's integration notes).
 */
/**
 * `service_bulletin` (brief 108) is not stored in the alert table: those are bulletin matches from
 * GET /bulletin-alerts, mapped into the inbox by `bulletinAlert` (id prefixed "bulletin:").
 */
export type AlertKind = "lifecycle_change" | "spare_zero" | "risk_threshold" | "service_bulletin";

export interface Alert {
  id: string;
  kind: AlertKind;
  title: string;
  body: string;
  old_value: string | null;
  new_value: string;
  catalog_number: string | null;
  device_id: string | null;
  machine_id: string | null;
  storeroom_id: string | null;
  /** Cited source. Lifecycle alerts always have one (a confirmed catalog record). */
  source_url: string | null;
  /** What the alert is based on, e.g. "Rule verdict: risk weights risk-1.0.0". */
  source_note: string | null;
  created_at: string;
  read: boolean;
  /** Service bulletins only: the fault code the bulletin fixes (for the troubleshoot link). */
  fault_code?: string | null;
}

export interface AlertPage {
  items: Alert[];
  next_cursor: string | null;
  unread_count: number;
}

export interface MarkResult { marked: number; unread: number }

export interface AlertPreferences { digest_opt_out: boolean; updated_at: string | null }

export type AlertFilter = "all" | "unread" | AlertKind;
