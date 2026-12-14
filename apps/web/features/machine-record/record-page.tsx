"use client";
import { MachinePage } from "@/features/machines/machine-page";
import { MachineRecord } from "./record-view";

/** /machines/[id]/record: the machine's complete record (brief 197). */
export function MachineRecordPage() {
  return (
    <MachinePage title="What do we know about this machine?" description="Nameplate, manuals, drawings, fault codes, PLC program backup and who to call, with what is still missing.">
      {({ machine, line }) => <MachineRecord machine={machine} line={line} />}
    </MachinePage>
  );
}
