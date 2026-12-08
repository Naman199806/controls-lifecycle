"use client";
/**
 * Settings › Team › Workspaces and lines (brief 104): owners and admins set each member's persona and who owns
 * which line (owner) or works on it (member). Everyone else sees it read-only. A persona shapes the app only; it
 * grants nothing.
 */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Select, Table, Td, Th } from "@/components/ui/primitives";
import { listMembers } from "@/features/tenants/api";
import { memberLabel } from "@/features/tenants/logic";
import { useTenant } from "@/features/tenants/tenant-provider";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { loadAllLines } from "./all-lines";
import { assignLine, listMemberProfiles, setMemberProfile, unassignLine } from "./api";
import { isAdminRole, PERSONA_LABEL, PERSONAS, type LineRole, type Persona, type Profile } from "./logic";

function AddLine({ lines, onAdd, label }: { lines: { id: string; name: string }[]; onAdd: (lineId: string, role: LineRole) => Promise<void>; label: string }) {
  const [line, setLine] = useState("");
  const [role, setRole] = useState<LineRole>("owner");
  return (
    <div className="mt-2 flex flex-wrap gap-2">
      <Select aria-label={`Line for ${label}`} className="h-9 w-44" value={line} onChange={(e) => setLine(e.target.value)}>
        <option value="">Add a line…</option>
        {lines.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
      </Select>
      <Select aria-label={`Role on the line for ${label}`} className="h-9 w-28" value={role} onChange={(e) => setRole(e.target.value as LineRole)}>
        <option value="owner">Owner</option><option value="member">Works on</option>
      </Select>
      <Button size="sm" disabled={!line} onClick={async () => { await onAdd(line, role); setLine(""); }}>Add</Button>
    </div>
  );
}

export function TeamPersonasPanel() {
  const { active } = useTenant();
  const admin = isAdminRole(active?.role);
  const data = useLoad(async () => {
    const [profiles, members, lines] = await Promise.all([
      listMemberProfiles(), active ? listMembers(active.id).catch(() => []) : Promise.resolve([]), loadAllLines().catch(() => []),
    ]);
    return { profiles, members, lines };
  }, [active?.id]);
  const [error, setError] = useState<unknown>(null);

  const run = async (fn: () => Promise<unknown>) => {
    setError(null);
    try { await fn(); data.reload(); } catch (e) { setError(e); }
  };

  if (data.error != null) return <ErrorNotice error={data.error} />;
  if (!data.data) return <SkeletonRows rows={3} label="Loading workspaces" />;
  const { profiles, members, lines } = data.data;
  const lineName = Object.fromEntries(lines.map((l) => [l.id, l.name]));
  const who = (p: Profile) => {
    const m = members.find((x) => x.user_id === p.user_id);
    return m ? memberLabel(m).primary : p.user_id.slice(0, 8);
  };
  return (
    <Card>
      <CardHeader title="Workspaces and lines"
        subtitle="What each person sees first (line engineer, manager, maintenance) and which lines they own or work on. A workspace shapes the app; it does not change permissions." />
      <div className="px-4 py-3">
        {error != null && <div className="mb-3"><ErrorNotice error={error} /></div>}
        <Table>
          <thead><tr><Th>Member</Th><Th>Workspace</Th><Th>Lines</Th></tr></thead>
          <tbody>
            {profiles.map((p) => {
              const label = who(p);
              return (
                <tr key={p.user_id}>
                  <Td><span className="font-medium">{label}</span><span className="block text-xs text-ink-muted">{p.tenant_role}</span></Td>
                  <Td>
                    {admin ? (
                      <Select aria-label={`Workspace for ${label}`} className="h-9 w-40" value={p.persona}
                        onChange={(e) => run(() => setMemberProfile(p.user_id, { persona: e.target.value as Persona }))}>
                        {PERSONAS.map((x) => <option key={x} value={x}>{PERSONA_LABEL[x]}</option>)}
                      </Select>
                    ) : PERSONA_LABEL[p.persona]}
                    {p.persona_source === "default" && <span className="ml-1 text-xs text-ink-muted">(default)</span>}
                  </Td>
                  <Td>
                    <div className="flex flex-wrap gap-1.5">
                      {p.lines.length === 0 && <span className="text-sm text-ink-muted">No lines</span>}
                      {p.lines.map((l) => (
                        <span key={l.line_id} className="inline-flex items-center gap-1">
                          <Badge tone={l.role === "owner" ? "accent" : "neutral"}>{lineName[l.line_id] ?? "Line"} · {l.role === "owner" ? "owner" : "works on"}{l.confirmed === false ? " · unconfirmed" : ""}</Badge>
                          {admin && l.confirmed === false && (
                            <Button size="sm" variant="ghost" aria-label={`Confirm ${label} on ${lineName[l.line_id] ?? "the line"}`}
                              onClick={() => run(() => assignLine(l.line_id, p.user_id, l.role))}>Confirm</Button>
                          )}
                          {admin && (
                            <button type="button" aria-label={`Remove ${label} from ${lineName[l.line_id] ?? "the line"}`} onClick={() => run(() => unassignLine(l.line_id, p.user_id))}
                              className="grid size-7 place-items-center rounded text-ink-muted hover:bg-surface-sunken hover:text-ink">×</button>
                          )}
                        </span>
                      ))}
                    </div>
                    {admin && <AddLine label={label} lines={lines.filter((l) => !p.lines.some((x) => x.line_id === l.id))} onAdd={(lineId, role) => run(() => assignLine(lineId, p.user_id, role))} />}
                  </Td>
                </tr>
              );
            })}
          </tbody>
        </Table>
      </div>
    </Card>
  );
}
