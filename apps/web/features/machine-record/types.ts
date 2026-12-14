/** Shapes of the machine record API (brief 197): GET/PATCH /machines/{id}/record and friends. Typed or linked by a
 *  person; nothing is read from a PLC. */
export type DocKind = "manual" | "drawing" | "wiring" | "plc_backup" | "photo" | "other";
export type ContactRole = "oem" | "integrator" | "internal_owner" | "other";

export interface Contact { role: ContactRole; name: string; phone?: string | null; email?: string | null }
export interface RecordDocument { id: string; kind: DocKind; title: string; link?: string | null; reference?: string | null; added_by_name?: string | null; created_at: string }
export interface RecordFaultCode { id: string; code: string; meaning: string; usual_fix?: string | null; source?: string | null }
export interface FaultCodeIn { code: string; meaning: string; usual_fix?: string | null; source?: string | null }

export interface MachineRecordData {
  machine_id: string;
  vendor?: string | null; model?: string | null; catalog_number?: string | null; serial_number?: string | null;
  year_built?: number | null; voltage?: string | null; controller?: string | null; firmware?: string | null;
  contacts: Contact[]; notes?: string | null;
  updated_by_name?: string | null; updated_at?: string | null;
  documents: RecordDocument[]; fault_codes: RecordFaultCode[];
}

/** The fields a PATCH can set (only the ones sent change; null clears). */
export type RecordPatch = Partial<Pick<MachineRecordData, "vendor" | "model" | "catalog_number" | "serial_number" | "year_built" | "voltage" | "controller" | "firmware" | "contacts" | "notes">>;

export interface RecordChange { id: string; kind: string; field: string; old_value?: string | null; new_value?: string | null; changed_by_name?: string | null; changed_at: string }
export interface LineMachineRecord { machine_id: string; name: string; criticality?: number | null; record: MachineRecordData }
export interface FaultCodesResult { added: number; updated: number; record: MachineRecordData }
