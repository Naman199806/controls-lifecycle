"use client";
import { useState } from "react";
import { Combobox, type Option } from "@/components/ui/combobox";
import { routeTicket } from "@/features/action-routing/rules";
import { useRoutingConfig } from "@/features/teams/config-store";
import { useRoutingActions } from "@/features/teams/use-routing";
import { Avatar } from "../bits";
import { usePeople } from "../store";
import { suggestMembers, suggestTeams } from "./rank";
import { REMOVE, type PickerProps } from "./shared";

export function TeamPicker({ t, run, canEdit }: PickerProps) {
  const { cfg } = useRoutingConfig();
  const actions = useRoutingActions();
  const [error, setError] = useState("");
  const options = (query: string): Option[] => {
    const res = routeTicket({ kind: t.kind, fault_code: t.fault_code, machine_id: t.machine_id, machine_name: t.machine_name, line_id: t.line_id, at: new Date() }, cfg);
    return suggestTeams(cfg.teams, res ? { team_id: res.team.id, rule_label: res.rule?.label ?? null } : null, query)
      .map((x) => ({ id: x.id, label: x.name, detail: x.why ?? undefined, hint: x.name === t.team ? "Current" : x.why ? "Suggested" : undefined }));
  };
  const pick = (o: Option) => {
    if (o.label === t.team) return;
    const closed = t.status === "done" || t.status === "verified";
    // A routed, open ticket moves through brief 200's hand-off so the person on duty and the reason follow the team.
    if (t.routing && !closed) setError(actions.handOff(t, { team_id: o.id, mode: "send" }) ?? "");
    else run({ kind: "team", to: o.label });
  };
  return (
    <>
      <p className="text-sm" data-testid="team">{t.team || <span className="text-ink-muted">No team yet.</span>}</p>
      {canEdit && <Combobox label="Team" placeholder="Change team" options={options} empty="No team matches." onPick={pick} />}
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
    </>
  );
}

export function AssigneePicker({ t, all, run, canEdit }: PickerProps) {
  const { cfg } = useRoutingConfig();
  const known = usePeople();
  const people = [...new Map([...cfg.people, ...known].map((p) => [p.id, p])).values()];
  const team = cfg.teams.find((x) => x.name === t.team);
  const ids = team ? [...team.member_ids, ...(team.lead_id ? [team.lead_id] : [])] : [];
  const options = (query: string): Option[] => suggestMembers(people, ids, all, t.assignees.map((a) => a.id), query)
    .map((p) => ({ id: p.id, label: p.name, hint: `${p.open} open`, detail: team ? (p.inTeam ? team.name : `Not in ${team.name}`) : undefined }));
  return (
    <>
      <ul className="space-y-1" aria-label="Assignees">
        {t.assignees.map((a) => (
          <li key={a.id} className="flex items-center gap-2 text-sm"><Avatar person={a} />{a.name}
            {canEdit && <button type="button" aria-label={`Remove assignee ${a.name}`} className={`ml-auto ${REMOVE}`} onClick={() => run({ kind: "assignees", to: t.assignees.filter((x) => x.id !== a.id) })}>×</button>}
          </li>
        ))}
      </ul>
      {t.assignees.length === 0 && <p className="text-xs text-ink-muted">No assignee yet.</p>}
      {canEdit && <Combobox label="Add assignee" placeholder="Add a person" options={options} empty="Nobody else matches."
        onPick={(o) => { const p = people.find((x) => x.id === o.id); if (p) run({ kind: "assignees", to: [...t.assignees, p] }); }} />}
    </>
  );
}
