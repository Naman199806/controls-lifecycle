import assert from "node:assert/strict";
import { test } from "node:test";
import { ago, configState, isSilent, offerState, parseDocument, releaseNote, toText, updateReason, updateState } from "./logic";
import type { Collector, Release } from "./types";

const NOW = Date.parse("2026-01-05T10:00:00Z");
const base: Collector = {
  id: "c", tenant_id: "t", tenant: "Sample Plant", site: "Line 1", version: "1.0.0", ring: "stable", last_heartbeat: "2026-01-05T09:59:30Z",
  applied_config_version: 2, latest_config_version: 2, pending_config: false, config_error: null, update_status: null, update_version: null, update_detail: null,
  updates_paused: false, offered_version: null, opens_every_line: false,
};

test("heartbeat age and silence", () => {
  assert.equal(ago("2026-01-05T09:59:30Z", NOW), "30 s ago");
  assert.equal(ago("2026-01-05T09:30:00Z", NOW), "30 min ago");
  assert.equal(ago("2026-01-05T04:00:00Z", NOW), "6 h ago");
  assert.equal(ago("2026-01-01T10:00:00Z", NOW), "4 days ago");
  assert.equal(isSilent(base, NOW), false);
  assert.equal(isSilent({ ...base, last_heartbeat: "2026-01-05T09:50:00Z" }, NOW), true);
});

test("config and update state in words", () => {
  assert.equal(configState(base).label, "v2 applied");
  assert.equal(configState({ ...base, pending_config: true, latest_config_version: 3 }).label, "Waiting for v3");
  assert.equal(configState({ ...base, config_error: "v3: refused" }).tone, "danger");
  assert.equal(configState({ ...base, latest_config_version: 0, applied_config_version: 0 }).label, "Local config only");
  assert.equal(updateState(base), null);
  assert.equal(updateState({ ...base, update_status: "rolled_back", update_version: "1.1.0" })?.label, "1.1.0 rolled back");
  assert.equal(updateState({ ...base, update_status: "failed", update_version: "" })?.label, "Update refused");
  assert.equal(updateState({ ...base, update_status: "updated", update_version: "1.1.0" })?.label, "Updated to 1.1.0");
});

test("the config editor only accepts a JSON object", () => {
  assert.deepEqual(parseDocument(toText({ read: { period_ms: 500 } })), { document: { read: { period_ms: 500 } } });
  assert.equal(toText(undefined), "{}");
  assert.ok("error" in parseDocument("{"));
  assert.ok("error" in parseDocument("[1]"));
  assert.ok("error" in parseDocument("null"));
});

test("a refused update says why, and a failed download is not called refused", () => {
  const refused = { ...base, update_status: "failed", update_version: "1.5.0", update_detail: "refused: the release has no signature" };
  assert.equal(updateState(refused)?.label, "1.5.0 refused");
  assert.equal(updateReason(refused), "The release has no signature");
  const download = { ...base, update_status: "failed", update_version: "1.5.0", update_detail: "download failed: timed out" };
  assert.equal(updateState(download)?.label, "1.5.0 not installed");
  assert.equal(updateReason(download), "Download failed: timed out");
  assert.equal(updateReason({ ...base, update_status: "updated", update_detail: "1.0.0 -> 1.1.0" }), null);
  assert.equal(updateReason(base), null);
});

test("what a collector is waiting for, and why a release is not being offered", () => {
  assert.equal(offerState(base), null);
  assert.equal(offerState({ ...base, offered_version: "1.1.0" })?.label, "Waiting to install 1.1.0");
  assert.equal(offerState({ ...base, updates_paused: true })?.label, "Updates paused");
  const r: Release = { version: "1.1.0", stage: "canary", published_at: "2026-01-05T09:00:00Z", blockers: [], paused: false, hosted: true, file_ready: true };
  assert.equal(releaseNote(r), null);
  assert.equal(releaseNote({ ...r, file_ready: false }), "File not uploaded yet: not offered");
  assert.equal(releaseNote({ ...r, hosted: false, file_ready: false }), null);
  assert.equal(releaseNote({ ...r, paused: true }), "Paused: not offered");
  assert.equal(releaseNote({ ...r, stage: "halted", paused: true }), null);
});
