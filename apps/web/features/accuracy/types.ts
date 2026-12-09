/** GET /lines/{id}/accuracy (services/api/src/api/routes/answer_feedback.py, brief 120). Hand-mirrored until
 *  contracts/openapi.json carries it (see PR integration notes). */

export interface AccuracyWeek {
  period: string;
  answers: number;
  rated: number;
  share_right: number | null;
  share_verified: number | null;
}

export interface LineAccuracy {
  line_id: string;
  weeks: number;
  answers: number;
  rated: number;
  right: number;
  wrong: number;
  partly: number;
  all_verified: number;
  share_right: number | null;
  share_verified: number | null;
  direction: "up" | "down" | "flat" | "not_enough_data";
  headline: string;
  trend: AccuracyWeek[];
  pilot_evidence: { criterion: string; label: string; value: number | null; text: string };
  source: string;
}
