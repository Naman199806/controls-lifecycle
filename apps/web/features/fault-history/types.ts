/** Fault history (brief 242). Shapes match services/api routes/fault_history.py. */
export type MatchRule = "machine_code" | "model_code" | "alarm_text";

export interface PastFix {
  id: string;
  ticket_id: string;
  ticket_number: number;
  title: string;
  rule: MatchRule;
  /** Why it matched, in words, from the server. */
  why: string;
  cause: string;
  fix_text: string;
  parts: string[];
  minutes: number | null;
  fixed_by: string;
  fixed_at: string;
  /** The original ticket. */
  href: string;
}

export interface LastTime { fault_code: string | null; alarm_text: string | null; items: PastFix[] }
export interface ExplainLine { text: string; cites: string[] }
export interface Explained { ai_status: "ok" | "not_configured" | "failed" | "no_fixes"; message: string | null; label: string; lines: ExplainLine[] }

export interface FaultFix { ticket_id: string; answered: "fixed" | "skipped" | null; cause: string; fix_text: string; parts: string[]; minutes: number | null }
export interface FixStats { days: number; closed: number; written: number; skipped: number; not_asked: number }

export type LastFix = "held" | "watching" | "unfixed";
export interface RepeatTicket { id: string; label: string; href: string; occurred_at: string; fixed_at: string | null }
export interface RepeatFault {
  machine_id: string | null; machine: string | null; fault_code: string | null; alarm_text: string | null;
  times: number; recurrences: number; days_between: number[]; last_fix: LastFix; last_occurred_at: string; tickets: RepeatTicket[];
}
export interface RepeatFaults { window_days: number; lookback_days: number; repeat_faults: number; recurrences: number; items: RepeatFault[] }

/** What the panel is open on: a ticket, a stop, an alarm or a machine. */
export interface Subject { ticketId?: string | null; machineId?: string | null; faultCode?: string | null; alarmText?: string | null }
