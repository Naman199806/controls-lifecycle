/** Mock HMI data for mock mode (no API configured): a filler with an infeed jam. Synthetic, not customer data. */
import type { AlarmRow, HmiSettings, HmiToken, HmiView, MapReview } from "./types";

const INCIDENT_ID = "0190f3c2-7d10-7a3b-9c11-4e2a5d6b7c80";
/** QR modules for https://racklore.plant.local/incidents/<id>, made by the API's qr_modules (reportlab). */
const QR: string[] = ["1111111000111001001010111010001111111", "1000001000000011000100100011101000001", "1011101010001111001111101011101011101", "1011101011111001110100101100001011101", "1011101010110000001111010100101011101", "1000001011001110101011101001001000001", "1111111010101010101010101010101111111", "0000000010100101000001100010000000000", "1011111001000010001100111111001111100", "1110000101111001100001010100010001010", "1001011001000110000000001111001100111", "0000010010010110100001111000000000001", "1000111101100010110000101111111111111", "1110110001011000011111010010100100010", "1110011111011001110011101101101111001", "1011010000111001011101010010101110000", "0010111110101101100010010100001110111", "1001100101000011011101111010100001010", "0010101010110011110001000001101000111", "0011110111101001001001100000011101001", "0000111111111101110100101111011010100", "0111110111101010000111011000100001000", "1101001100011111001000101001010111011", "1010010010001011000111000011111110001", "1111011110011011001110101100101010101", "1010010100000001100100010110010101000", "1011011111110000000011101011101111111", "1001010010110100101101000001010101010", "1000111001011000110000000111111111100", "0000000011001000010111010001100011010", "1111111000110101110010001000101010101", "1000001011000100111001010010100011011", "1011101010001010100100010101111110100", "1011101010100101001110111000111010101", "1011101010110011111010100001100000011", "1000001001000001000111100011111011001", "1111111010010011011000111110010010111"];

export function mockHmiView(machineId: string, now = Date.now()): HmiView {
  const since = new Date(now - 4 * 60_000 - 12_000).toISOString();
  return {
    machine_id: machineId, machine_name: "Filler 3", line_name: "Line 1 · Bottling", state: "faulted",
    state_since: since, last_seen: new Date(now - 2_000).toISOString(), fault_code: "101",
    alarm_text: "Infeed jam at star wheel",
    faults: [{
      code: "101", meaning: "Bottle jammed in the infeed star wheel",
      first_checks: ["Fallen or broken bottle at the star wheel", "Infeed sensor B12 dirty or misaligned",
        "Star wheel guide rail loose"],
      remedy: "Clear the infeed with the guard open and the machine locked out. If B12 does not switch, replace it.",
      manual: "Filler 3 operating manual.pdf", page: 42,
    }],
    spares: [{ catalog_number: "42EF-D2MPAK-F4", on_shelf: 3, locations: ["Storeroom A (bin 12): 3"], lifecycle: "active" }],
    seen_before: { count: 4, last_at: new Date(now - 6 * 86_400_000).toISOString(), last_minutes: 12,
      fixes: ["Cleaned sensor B12 lens, realigned to the reflector"] },
    open_incident: { id: INCIDENT_ID, title: "101: Infeed jam at star wheel", status: "open", started_at: since,
      url: `https://racklore.plant.local/incidents/${INCIDENT_ID}`, qr: QR },
    notes: [], refresh_seconds: 5, generated_at: new Date(now).toISOString(), read_only: true,
  };
}

const row = (n: string, text: string, tag: string, bit: number | null, status: "proposed" | "confirmed",
  fault = n): AlarmRow => ({
  id: `00000000-0000-4000-8000-${n.padStart(12, "0")}`, alarm_number: n, alarm_text: text, fault_code: fault, tag, bit,
  trigger: "bit", trigger_value: null, severity: null, source_file: "HMIAlarms.xlsx", source_format: "wincc",
  source_row: Number(n) + 1, status, confirmed_at: status === "confirmed" ? "2026-12-08T06:00:00Z" : null,
});

export const MOCK_ALARMS: AlarmRow[] = [
  row("1", "Infeed jam at star wheel", "DB_Alarms.AlarmWord1", 0, "confirmed", "101"),
  row("2", "Low air pressure", "DB_Alarms.AlarmWord1", 3, "confirmed", "E-104"),
  row("3", "Filler bowl level low", "DB_Alarms.AlarmWord1", 4, "proposed"),
  row("17", "Guard door open", "DB_Alarms.AlarmWord2", 0, "proposed"),
  row("18", "Capper torque fault", "DB_Alarms.AlarmWord2", 1, "proposed"),
];
export const MOCK_REVIEW: MapReview = { total: 5, proposed: 3, confirmed: 2, matched: 2, unmatched_codes: ["17", "18", "3"] };
export const MOCK_SETTINGS = (machineId: string): HmiSettings => ({ machine_id: machineId, auto_open_incident: true, incidents_available: false });
export const MOCK_TOKENS = (machineId: string): HmiToken[] => [
  { id: "0190f3c2-0000-7000-8000-000000000001", machine_id: machineId, prefix: "hmi_Xk3q", label: "Line 1 HMI panel",
    created_at: "2026-12-01T08:00:00Z", last_used_at: "2026-12-08T06:04:00Z", revoked_at: null },
  { id: "0190f3c2-0000-7000-8000-000000000002", machine_id: machineId, prefix: "hmi_7bPz", label: "QR sticker",
    created_at: "2026-11-20T08:00:00Z", last_used_at: null, revoked_at: "2026-11-28T10:00:00Z" },
];
