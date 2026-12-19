/** Offline stand-in for the program mapping API: a synthetic Filler and Capper, made up. */
import type { MachineChecks, ProgramCandidate, ProgramRole, ProgramSuggestions } from "./types";

function cand(role: ProgramRole, tag: string, address: string, why: [string, string][], extra: Partial<ProgramCandidate> = {}): ProgramCandidate {
  return { address, tag, role, score: 5 + why.length, data_type: "BOOL", polarity: null, notes: [],
    evidence: why.map(([text, source]) => ({ kind: "name", text, source })), ...extra };
}

export function programSuggestionsMock(): ProgramSuggestions {
  return {
    source: "Pack_Line (synthetic)", warnings: ["Capper: no candidate for e_stop. Map those by hand."],
    machines: [
      { machine: "Filler", machine_id: "m1", machine_name: "Filler 2", roles: {
        run_state: [cand("run_state", "Filler_Running", "Program:Filler.Filler_Running", [["name contains 'running'", "tag Filler_Running"], ["driven by logic: XIC(Filler_Run_Cmd)XIC(Line_Safety_Ok)OTE(Filler_Running);", "Filler/Main rung 0"]])],
        good_count: [cand("good_count", "Good_Count", "Program:Filler.Good_Count", [["name contains 'goodcount'", "tag Good_Count"], ["adds to itself (ADD): ADD(Good_Count,1,Good_Count)", "Filler/Main rung 1"]], { data_type: "DINT" })],
        fault_code: [cand("fault_code", "Fault_Code", "Program:Filler.Fault_Code", [["receives fault code 21, 22", "Filler/Main rung 4"]], { data_type: "DINT" })],
        cycle_complete: [cand("cycle_complete", "Cycle_Complete", "Program:Filler.Cycle_Complete", [["set through a one-shot (a pulse): XIC(Fill_Done)ONS(Cycle_ONS)OTE(Cycle_Complete);", "Filler/Main rung 2"]])],
        e_stop: [cand("e_stop", "EStop_Pressed", "Program:Filler.EStop_Pressed", [["comment says 'emergency stop'", "comment on EStop_Pressed"]], { polarity: "true_means_stopped" })],
      } },
      { machine: "Capper", machine_id: null, machine_name: null, roles: {
        run_state: [cand("run_state", "Capper_Running", "Program:Capper.Capper_Running", [["name contains 'running'", "tag Capper_Running"]])],
        good_count: [cand("good_count", "Parts_Counter", "Program:Capper.Parts_Counter.ACC", [["comment says 'counter'", "comment on Parts_Counter"], ["counts up (CTU): CTU(Parts_Counter,?,?)", "Capper/Main rung 0"]], { data_type: "COUNTER" })],
      } },
    ],
  };
}

/** What a 10-minute watch of the mock plant would say: the Capper's count is flat while it "runs". */
export function programChecksMock(): MachineChecks {
  return {
    Filler: { status: "confirmed", roles: {
      run_state: { status: "confirmed", reasons: [] }, good_count: { status: "confirmed", reasons: [] },
      fault_code: { status: "confirmed", reasons: [] }, cycle_complete: { status: "confirmed", reasons: [] },
      e_stop: { status: "confirmed", reasons: [] } } },
    Capper: { status: "flagged", roles: {
      run_state: { status: "flagged", reasons: ["The count did not move while this bit said running; one of the two is the wrong tag."] },
      good_count: { status: "flagged", reasons: ["Never changed during the watch."] } } },
  };
}
