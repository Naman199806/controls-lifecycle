import { test } from "node:test";
import assert from "node:assert/strict";
import type { ServerStatus } from "@/lib/api/server-status";
import { formatSyncTime, staleNote, statusView, wakeHint } from "./labels";

const at = (h: number, m: number, day = 10) => new Date(2026, 11, day, h, m).getTime();
const S = (state: ServerStatus["state"], lastSyncAt: number | null = null, wakingSince: number | null = null): ServerStatus =>
  ({ state, lastSyncAt, wakingSince });

test("formatSyncTime: time today, date and time on another day", () => {
  assert.equal(formatSyncTime(at(14, 2), at(15, 0)), "14:02");
  assert.equal(formatSyncTime(at(23, 55, 9), at(0, 10)), "Dec 9, 23:55");
});

test("statusView covers mock, connecting, up, waking and down", () => {
  const now = at(15, 0);
  assert.deepEqual(statusView(S("up", at(14, 2)), false, now), { tone: "muted", label: "Sample data", detail: "No server connected" });
  assert.equal(statusView(S("unknown"), true, now).label, "Connecting");
  assert.deepEqual(statusView(S("up", at(14, 2)), true, now), { tone: "success", label: "Server up", detail: "Last sync 14:02" });
  assert.deepEqual(statusView(S("waking", at(14, 2), now), true, now), { tone: "accent", label: "Waking the server", detail: "About a minute" });
  assert.deepEqual(statusView(S("down", at(14, 2)), true, now), { tone: "danger", label: "Server not answering", detail: "Last sync 14:02" });
  assert.equal(statusView(S("down"), true, now).detail, null);
});

test("staleNote only while the server is waking or down and there is earlier data", () => {
  const now = at(15, 0);
  assert.equal(staleNote(S("up", at(14, 2)), true, now), null);
  assert.equal(staleNote(S("waking"), true, now), null);
  assert.equal(staleNote(S("waking", at(14, 2)), false, now), null);
  assert.match(staleNote(S("waking", at(14, 2), now), true, now) ?? "", /^Showing data from 14:02, the last successful sync\./);
  assert.match(staleNote(S("down", at(14, 2)), true, now) ?? "", /not answering/);
});

test("wakeHint counts down the expected minute, then stays patient", () => {
  assert.equal(wakeHint(null, 0, 60_000), "Starting up");
  assert.equal(wakeHint(0, 20_000, 60_000), "About 40 s left");
  assert.equal(wakeHint(0, 58_000, 60_000), "Almost there");
  assert.equal(wakeHint(0, 200_000, 60_000), "Almost there");
});
