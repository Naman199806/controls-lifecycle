/**
 * Offline stand-in for GET /machines/{id}/fixes (mock mode). Synthetic: the demo Cap press and its E-415 cap jam,
 * ranked the way rules.fault_rank ranks (OEM entry, then the plant's fix, then a manual page), with the demo SOP
 * and one bulletin. Every name, code and part number is made up.
 */
import { DEMO_FAULT, DEMO_FIX_PART, DEMO_MACHINES, DEMO_MANUAL } from "../demo/line";
import { codeKey } from "./fixes-logic";
import type { BulletinAlert, Fixes, RankedFix } from "./fixes-types";

const SOURCE = "Ranking policy fault-rank-1.0 (brief 108, docs/integration-map.md): the equipment maker's documented remedy first (OEM publication, then the confirmed fault table of the OEM manual), then the plant's own recorded fixes from resolved incidents, then other manual pages that mention the code.";
const LABEL = "Rule ranking · OEM first, then plant fixes, then manual pages";

const blank = { origin: null, document_id: null, page: null, quote: null, times_fixed: 0, last_fixed_on: null, incident_ids: [] };

export const MOCK_BULLETIN: BulletinAlert = {
  id: "bm-1", machine_id: DEMO_MACHINES.capper.id, machine_name: DEMO_MACHINES.capper.name, line_id: "line-a1",
  matched_on: "model", catalog_number: null, device_id: null, alert_text: "Bulletin: firmware 2.1 fixes fault E415",
  status: "open", decided_at: null, created_at: "2026-11-30T02:00:00Z",
  bulletin: {
    id: "sb-1", source: "oem", oem_publication_id: "pub-sb-21", oem: "Capco Machines", model: "CP-200",
    title: "SB-21 spindle drive firmware", summary: "Spindle drive firmware 2.1 fixes fault E415 (false torque trips at start-up).",
    action: "Update the drive at the next planned stop.", url: "https://oem.example/bulletins/sb-21", severity: "advisory",
    published_on: "2026-11-20", firmware_fix: "2.1", part_numbers: [], fault_codes: ["E415"], alert_text: "Bulletin: firmware 2.1 fixes fault E415",
    created_at: "2026-11-30T02:00:00Z",
  },
};

export function mockFixes(machineId: string, code: string | null): Fixes {
  const shown = code ? code.trim().toUpperCase() : null;
  const demo = machineId === DEMO_MACHINES.capper.id && codeKey(code) === codeKey(DEMO_FAULT.code);
  const items: RankedFix[] = demo ? [
    { ...blank, position: 1, tier: "oem", kind: "oem_fault_code", title: DEMO_FAULT.meaning, detail: DEMO_FAULT.remedy,
      reason: "OEM fault-code entry: published by Capco Machines for CP-200, ranked first", source: "Published by Capco Machines", ref: "pub-cp200", origin: "oem" },
    { ...blank, position: 2, tier: "oem", kind: "oem_fault_code", title: DEMO_FAULT.meaning, detail: DEMO_FAULT.remedy,
      reason: `OEM fault-code entry: fault table in ${DEMO_MANUAL.filename} p. ${DEMO_FAULT.page}, confirmed by a person`,
      source: `${DEMO_MANUAL.filename} p. ${DEMO_FAULT.page}`, ref: DEMO_FAULT.id, origin: "rule", document_id: DEMO_MANUAL.documentId,
      page: DEMO_FAULT.page, quote: DEMO_FAULT.quote },
    { ...blank, position: 3, tier: "plant", kind: "plant_fix", title: `Replaced spindle drive ${DEMO_FIX_PART.catalogNumber}`,
      detail: "Cap jams, spindle torque high", reason: "Plant fix: fixed E-415 here 2 times, last on 2026-09-15",
      source: "Incident: Cap jams, spindle torque high", ref: "inc-cap-0915", times_fixed: 2, last_fixed_on: "2026-09-15",
      incident_ids: ["inc-cap-0915", "inc-cap-0612"] },
    { ...blank, position: 4, tier: "plant", kind: "plant_fix", title: "Replaced worn chuck inserts", detail: "Caps cross-threaded",
      reason: "Plant fix: fixed E-415 here 1 time, last on 2026-10-02, 1 failed tries before it", source: "Incident: Caps cross-threaded",
      ref: "inc-cap-1002", times_fixed: 1, last_fixed_on: "2026-10-02", incident_ids: ["inc-cap-1002"] },
    { ...blank, position: 5, tier: "manual", kind: "manual_page", title: `${DEMO_MANUAL.filename} p. 31`,
      detail: "E-415 after a drive replacement: set torque limit P104 per the drive label.",
      reason: `Manual page: ${DEMO_MANUAL.filename} p. 31 mentions E-415`, source: `${DEMO_MANUAL.filename} p. 31`,
      ref: DEMO_MANUAL.documentId, document_id: DEMO_MANUAL.documentId, page: 31,
      quote: "E-415 after a drive replacement: set torque limit P104 per the drive label." },
  ] : [];
  const counts = { oem: 0, plant: 0, manual: 0 };
  for (const i of items) counts[i.tier] += 1;
  return {
    machine_id: machineId, code: shown, items, counts,
    sops: demo ? [{ id: "sop-capjam", title: "Clear a cap jam (E-415) and check the spindle", kind: "sop", fault_code: "E-415", version: 1, same_code: true }] : [],
    bulletins: demo ? [MOCK_BULLETIN] : [], policy_version: "fault-rank-1.0", source: SOURCE, label: LABEL,
  };
}
