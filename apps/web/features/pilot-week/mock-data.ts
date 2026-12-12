/** Sample pilots for offline (mock) mode, generated from rules.pilot_week with synthetic records (brief 147).
 *  MOCK_TEXTS is what the API returns for /text; logic.test.ts checks toPlainText against it. */
import type { PilotWeek, PilotWeekListItem } from "./types";

export const MOCK_TODAY = "2026-11-13";

export const MOCK_PILOTS: PilotWeekListItem[] = [
  {
    "plan_id": "0190a1b2-0000-7000-8000-000000000001",
    "tenant": "Synthetic Foods",
    "plant": "Plant North",
    "line": "Filler line 3",
    "start": "2026-11-02",
    "end": "2026-12-01",
    "week": 2,
    "weeks_total": 5,
    "pilot_day": 12,
    "status": "green",
    "status_reason": "Criteria moving or met, stops logged, answers used.",
    "to_raise": 0
  },
  {
    "plan_id": "0190a1b2-0000-7000-8000-000000000002",
    "tenant": "Lakeside Beverages",
    "plant": "Plant South",
    "line": "Bottling line 1",
    "start": "2026-11-02",
    "end": "2026-12-01",
    "week": 2,
    "weeks_total": 5,
    "pilot_day": 12,
    "status": "red",
    "status_reason": "Off track: Cuts mean time to repair on repeat faults by at least 20%. 10 to 8, not closer to 20.",
    "to_raise": 3
  },
  {
    "plan_id": "0190a1b2-0000-7000-8000-000000000003",
    "tenant": "Synthetic Foods",
    "plant": "Plant East",
    "line": "Case packer line 2",
    "start": "2026-11-02",
    "end": "2026-12-01",
    "week": 2,
    "weeks_total": 5,
    "pilot_day": 12,
    "status": "amber",
    "status_reason": "Use dropped: 2 answers this week against 10 last week.",
    "to_raise": 1
  }
];

export const MOCK_PAGES: Record<string, PilotWeek> = {
  "0190a1b2-0000-7000-8000-000000000001": {
    "plan_id": "0190a1b2-0000-7000-8000-000000000001",
    "line_id": "0190a1b2-0000-7000-8000-0000000000a1",
    "tenant": "Synthetic Foods",
    "plant": "Plant North",
    "line": "Filler line 3",
    "week": 2,
    "weeks_total": 5,
    "window": {
      "week": 2,
      "start": "2026-11-09",
      "end": "2026-11-15"
    },
    "as_of": "2026-11-13",
    "is_current": true,
    "pilot_day": 12,
    "pilot_days": 30,
    "criteria": [
      {
        "key": "mttr_repeat_faults",
        "label": "Cuts mean time to repair on repeat faults by at least 20%",
        "unit": "percent",
        "direction": "at_least",
        "target": 20.0,
        "value": 15.0,
        "previous": 9.0,
        "trend": "up",
        "state": "moving",
        "confirmed_met": null,
        "last_evidence_at": "2026-11-12T10:00:00Z",
        "ref": "criterion:mttr_repeat_faults",
        "reason": "9 to 15, toward 20."
      },
      {
        "key": "line_live_hours",
        "label": "Line live, files in to first report, within 8 hours",
        "unit": "hours",
        "direction": "at_most",
        "target": 8.0,
        "value": 6.0,
        "previous": 6.0,
        "trend": "flat",
        "state": "met",
        "confirmed_met": null,
        "last_evidence_at": "2026-11-03T10:00:00Z",
        "ref": "criterion:line_live_hours",
        "reason": "6 meets the target of 8."
      }
    ],
    "impact": {
      "status": "too_few_stops",
      "headline": "Too few stops to compare: 8 in the baseline window, 12 in the pilot window (need 10 in each).",
      "recovered_minutes_per_month": null,
      "mttr_before_minutes": null,
      "mttr_after_minutes": null,
      "repeat_stops_before": null,
      "repeat_stops_after": null,
      "notes": [
        "Pilot window is 12 days, baseline 30 days: per-month figures are scaled."
      ],
      "method_version": null
    },
    "stops": {
      "logged": 5,
      "handled_with_racklore": 5,
      "open_at_end": 0,
      "last_stop_at": "2026-11-13T10:00:00Z",
      "handled_refs": [
        "incident:stop-8",
        "incident:stop-9",
        "incident:stop-10",
        "incident:stop-11",
        "incident:stop-12"
      ],
      "not_handled_refs": []
    },
    "answers": {
      "shown": 6,
      "confirmed": 4,
      "partly": 0,
      "rejected": 0,
      "unanswered": 2,
      "previous_week_shown": 5
    },
    "gaps": [
      {
        "key": "impact_sample",
        "message": "Too few stops to compare: 8 in the baseline window, 12 in the pilot window (need 10 in each).",
        "ref": "plan:0190a1b2-0000-7000-8000-000000000001",
        "days": null
      }
    ],
    "flags": [],
    "to_raise": [],
    "status": "green",
    "status_reason": "Criteria moving or met, stops logged, answers used.",
    "method_version": "pilot-week-1"
  },
  "0190a1b2-0000-7000-8000-000000000002": {
    "plan_id": "0190a1b2-0000-7000-8000-000000000002",
    "line_id": "0190a1b2-0000-7000-8000-0000000000a2",
    "tenant": "Lakeside Beverages",
    "plant": "Plant South",
    "line": "Bottling line 1",
    "week": 2,
    "weeks_total": 5,
    "window": {
      "week": 2,
      "start": "2026-11-09",
      "end": "2026-11-15"
    },
    "as_of": "2026-11-13",
    "is_current": true,
    "pilot_day": 12,
    "pilot_days": 30,
    "criteria": [
      {
        "key": "mttr_repeat_faults",
        "label": "Cuts mean time to repair on repeat faults by at least 20%",
        "unit": "percent",
        "direction": "at_least",
        "target": 20.0,
        "value": 8.0,
        "previous": 10.0,
        "trend": "down",
        "state": "off_track",
        "confirmed_met": null,
        "last_evidence_at": "2026-11-11T10:00:00Z",
        "ref": "criterion:mttr_repeat_faults",
        "reason": "10 to 8, not closer to 20."
      },
      {
        "key": "stop_hours_avoided",
        "label": "Avoids at least 4 hours of unplanned stop, confirmed by the plant",
        "unit": "hours",
        "direction": "at_least",
        "target": 4.0,
        "value": null,
        "previous": null,
        "trend": "none",
        "state": "off_track",
        "confirmed_met": null,
        "last_evidence_at": null,
        "ref": "criterion:stop_hours_avoided",
        "reason": "No value yet in week 2."
      }
    ],
    "impact": null,
    "stops": {
      "logged": 2,
      "handled_with_racklore": 1,
      "open_at_end": 0,
      "last_stop_at": "2026-11-10T10:00:00Z",
      "handled_refs": [
        "incident:stop-9"
      ],
      "not_handled_refs": [
        "incident:stop-8"
      ]
    },
    "answers": {
      "shown": 3,
      "confirmed": 1,
      "partly": 0,
      "rejected": 2,
      "unanswered": 0,
      "previous_week_shown": 6
    },
    "gaps": [
      {
        "key": "stop_log",
        "message": "No stop log since Tuesday 10 Nov (3 days).",
        "ref": "incident:stop-9",
        "days": 3
      }
    ],
    "flags": [
      {
        "rule": "criterion_off_track",
        "severity": "red",
        "message": "Off track: Cuts mean time to repair on repeat faults by at least 20%. 10 to 8, not closer to 20.",
        "ref": "criterion:mttr_repeat_faults"
      },
      {
        "rule": "criterion_off_track",
        "severity": "red",
        "message": "Off track: Avoids at least 4 hours of unplanned stop, confirmed by the plant. No value yet in week 2.",
        "ref": "criterion:stop_hours_avoided"
      },
      {
        "rule": "data_gap",
        "severity": "amber",
        "message": "No stop log since Tuesday 10 Nov (3 days).",
        "ref": "incident:stop-9"
      },
      {
        "rule": "rejected_answers",
        "severity": "amber",
        "message": "2 of 3 answers with a verdict were marked wrong this week. Ask what was wrong.",
        "ref": "answer:w-9-1"
      }
    ],
    "to_raise": [
      {
        "rule": "criterion_off_track",
        "severity": "red",
        "message": "Off track: Cuts mean time to repair on repeat faults by at least 20%. 10 to 8, not closer to 20.",
        "ref": "criterion:mttr_repeat_faults"
      },
      {
        "rule": "criterion_off_track",
        "severity": "red",
        "message": "Off track: Avoids at least 4 hours of unplanned stop, confirmed by the plant. No value yet in week 2.",
        "ref": "criterion:stop_hours_avoided"
      },
      {
        "rule": "data_gap",
        "severity": "amber",
        "message": "No stop log since Tuesday 10 Nov (3 days).",
        "ref": "incident:stop-9"
      }
    ],
    "status": "red",
    "status_reason": "Off track: Cuts mean time to repair on repeat faults by at least 20%. 10 to 8, not closer to 20.",
    "method_version": "pilot-week-1"
  },
  "0190a1b2-0000-7000-8000-000000000003": {
    "plan_id": "0190a1b2-0000-7000-8000-000000000003",
    "line_id": "0190a1b2-0000-7000-8000-0000000000a3",
    "tenant": "Synthetic Foods",
    "plant": "Plant East",
    "line": "Case packer line 2",
    "week": 2,
    "weeks_total": 5,
    "window": {
      "week": 2,
      "start": "2026-11-09",
      "end": "2026-11-15"
    },
    "as_of": "2026-11-13",
    "is_current": true,
    "pilot_day": 12,
    "pilot_days": 30,
    "criteria": [
      {
        "key": "cited_answers_verified",
        "label": "At least 90% of cited answers have every citation verified",
        "unit": "percent",
        "direction": "at_least",
        "target": 90.0,
        "value": 82.0,
        "previous": 70.0,
        "trend": "up",
        "state": "moving",
        "confirmed_met": null,
        "last_evidence_at": "2026-11-13T10:00:00Z",
        "ref": "criterion:cited_answers_verified",
        "reason": "70 to 82, toward 90."
      },
      {
        "key": "discontinued_no_spare",
        "label": "Flags at least 5 discontinued or end-of-life parts with no spare on the shelf",
        "unit": "parts",
        "direction": "at_least",
        "target": 5.0,
        "value": 6.0,
        "previous": 6.0,
        "trend": "flat",
        "state": "met",
        "confirmed_met": null,
        "last_evidence_at": "2026-11-04T10:00:00Z",
        "ref": "criterion:discontinued_no_spare",
        "reason": "6 meets the target of 5."
      }
    ],
    "impact": null,
    "stops": {
      "logged": 5,
      "handled_with_racklore": 5,
      "open_at_end": 0,
      "last_stop_at": "2026-11-13T10:00:00Z",
      "handled_refs": [
        "incident:stop-8",
        "incident:stop-9",
        "incident:stop-10",
        "incident:stop-11",
        "incident:stop-12"
      ],
      "not_handled_refs": []
    },
    "answers": {
      "shown": 2,
      "confirmed": 2,
      "partly": 0,
      "rejected": 0,
      "unanswered": 0,
      "previous_week_shown": 10
    },
    "gaps": [],
    "flags": [
      {
        "rule": "usage_dropped",
        "severity": "amber",
        "message": "Use dropped: 2 answers this week against 10 last week.",
        "ref": "line:0190a1b2-0000-7000-8000-0000000000a3"
      }
    ],
    "to_raise": [
      {
        "rule": "usage_dropped",
        "severity": "amber",
        "message": "Use dropped: 2 answers this week against 10 last week.",
        "ref": "line:0190a1b2-0000-7000-8000-0000000000a3"
      }
    ],
    "status": "amber",
    "status_reason": "Use dropped: 2 answers this week against 10 last week.",
    "method_version": "pilot-week-1"
  }
};

export const MOCK_TEXTS: Record<string, string> = {
  "0190a1b2-0000-7000-8000-000000000001": "Plant North - Filler line 3: pilot week 2 of 5 (09 Nov to 15 Nov 2026), status GREEN\n\nSuccess criteria\n- Cuts mean time to repair on repeat faults by at least 20%: 15 (last week 9), moving\n- Line live, files in to first report, within 8 hours: 6 (last week 6), met\n\nImpact so far: Too few stops to compare: 8 in the baseline window, 12 in the pilot window (need 10 in each).\n  Note: Pilot window is 12 days, baseline 30 days: per-month figures are scaled.\nStops this week: 5 logged, 5 handled with Racklore\nAnswers this week: 6 shown, 4 confirmed, 0 partly right, 0 rejected, 2 unanswered\n\nTo raise on the call:\n- Nothing flagged. Ask what would make next week better.\n",
  "0190a1b2-0000-7000-8000-000000000002": "Plant South - Bottling line 1: pilot week 2 of 5 (09 Nov to 15 Nov 2026), status RED\n\nSuccess criteria\n- Cuts mean time to repair on repeat faults by at least 20%: 8 (last week 10), off track\n- Avoids at least 4 hours of unplanned stop, confirmed by the plant: none, off track\n\nImpact so far: not computed yet\nStops this week: 2 logged, 1 handled with Racklore\nAnswers this week: 3 shown, 1 confirmed, 0 partly right, 2 rejected, 0 unanswered\nData still missing:\n- No stop log since Tuesday 10 Nov (3 days).\n\nTo raise on the call:\n1. Off track: Cuts mean time to repair on repeat faults by at least 20%. 10 to 8, not closer to 20.\n2. Off track: Avoids at least 4 hours of unplanned stop, confirmed by the plant. No value yet in week 2.\n3. No stop log since Tuesday 10 Nov (3 days).\n",
  "0190a1b2-0000-7000-8000-000000000003": "Plant East - Case packer line 2: pilot week 2 of 5 (09 Nov to 15 Nov 2026), status AMBER\n\nSuccess criteria\n- At least 90% of cited answers have every citation verified: 82 (last week 70), moving\n- Flags at least 5 discontinued or end-of-life parts with no spare on the shelf: 6 (last week 6), met\n\nImpact so far: not computed yet\nStops this week: 5 logged, 5 handled with Racklore\nAnswers this week: 2 shown, 2 confirmed, 0 partly right, 0 rejected, 0 unanswered\n\nTo raise on the call:\n1. Use dropped: 2 answers this week against 10 last week.\n"
};
