/** Synthetic demo plant teams, owners and rules (brief 200). Nothing here is customer data. */
import { DEFAULT_RULES, DEFAULT_SETTINGS, DEFAULT_SHIFTS, TEAM_IDS, defaultTeams } from "../action-routing/rules";
import type { MachineOwner, RoutingConfig, Team } from "../action-routing/types";
import { BOSS, CREW, ME, PEOPLE, TEAM } from "../tickets/seed";

const [maria, dev, sam] = TEAM;
const [ravi, lena, tom] = CREW;

const MEMBERS: Record<string, { lead: string | null; members: string[] }> = {
  [TEAM_IDS.maintenance]: { lead: sam.id, members: [sam.id, maria.id, ME.id] },
  [TEAM_IDS.controls]: { lead: BOSS.id, members: [dev.id, ravi.id, ME.id] },
  [TEAM_IDS.quality]: { lead: lena.id, members: [lena.id, sam.id] },
  [TEAM_IDS.rework]: { lead: tom.id, members: [tom.id, maria.id] },
  [TEAM_IDS.production]: { lead: tom.id, members: [tom.id] },
  [TEAM_IDS.engineering]: { lead: BOSS.id, members: [BOSS.id, dev.id] },
};

export const demoTeams = (): Team[] => defaultTeams().map((t) => ({ ...t, lead_id: MEMBERS[t.id].lead, member_ids: MEMBERS[t.id].members }));

const own = (machine_id: string, team_id: string, shift_id: string, owner_id: string | null, backup_id: string | null): MachineOwner => ({ machine_id, team_id, shift_id, owner_id, backup_id });
export const demoOwners = (): MachineOwner[] => [
  own("mach-filler", TEAM_IDS.controls, "night", ravi.id, dev.id), own("mach-filler", TEAM_IDS.controls, "day", dev.id, ME.id),
  own("mach-filler", TEAM_IDS.controls, "evening", dev.id, ravi.id),
  own("mach-press", TEAM_IDS.controls, "*", dev.id, ravi.id), own("mach-press", TEAM_IDS.maintenance, "*", maria.id, sam.id),
  own("mach-wrap", TEAM_IDS.maintenance, "*", sam.id, maria.id), own("mach-wrap", TEAM_IDS.quality, "*", lena.id, sam.id),
  own("mach-wrap", TEAM_IDS.rework, "*", maria.id, tom.id),
  own("mach-robot", TEAM_IDS.maintenance, "*", maria.id, null), own("mach-air", TEAM_IDS.maintenance, "*", sam.id, null),
];

export function demoConfig(): RoutingConfig {
  return {
    teams: demoTeams(), people: PEOPLE, rules: DEFAULT_RULES.map((r) => ({ ...r })), owners: demoOwners(),
    shifts: DEFAULT_SHIFTS.map((s) => ({ ...s })), settings: { ...DEFAULT_SETTINGS, channels: { ...DEFAULT_SETTINGS.channels } }, unavailable: [],
    line_owners: { "line-a1": BOSS, "line-a2": BOSS, "line-a4": BOSS },
  };
}
