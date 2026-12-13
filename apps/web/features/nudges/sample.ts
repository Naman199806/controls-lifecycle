/** Synthetic people for the nudges preview. Dates are offsets from sign-up so the preview never goes stale. */
import type { NudgeUser } from "./types";

const DAY = 86_400_000;
const SIGNUP = Date.parse("2026-01-05T08:00:00Z");
const at = (days: number) => new Date(SIGNUP + days * DAY).toISOString();

export const SAMPLE_USERS: NudgeUser[] = [
  { id: "new", label: "Maintenance lead, Filler line 1: nothing added yet", signupAt: at(0), stopLogAt: null, fixes: [] },
  {
    id: "log-and-fixes", label: "Engineer, Filler line 1: stop log added, 3 fixes logged",
    signupAt: at(0), stopLogAt: at(0),
    fixes: [
      { machine: "Capper 2", line: "Filler line 1", doneAt: at(1) },
      { machine: "Labeler 3", line: "Filler line 1", doneAt: at(2) },
      { machine: "Filler 1", line: "Filler line 1", doneAt: at(2) },
    ],
  },
  {
    id: "history", label: "Line owner, Filler line 1: older fixes came in with the log",
    signupAt: at(0), stopLogAt: at(-3),
    fixes: [{ machine: "Capper 2", line: "Filler line 1", doneAt: at(-20) }, { machine: "Palletizer", line: "Packing line 2", doneAt: at(-16) }],
  },
];
