"use client";
/**
 * Settings › Team (brief 190): invite several people at once, each with a role and lines preset; then one table of
 * everyone with a status (invited, joined, active in the last 7 days) and resend / revoke / remove. Nothing is sent by
 * email: the app makes links (and a short message to paste); mail is the inviter's own.
 */
import { useCallback, useEffect, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, Field, Select, Table, Td, Th } from "@/components/ui/primitives";
import { loadAllLines, type LineOption } from "@/features/personas/all-lines";
import { listMemberProfiles } from "@/features/personas/api";
import { isAdminRole, PERSONA_HINT, PERSONA_LABEL, PERSONAS, type Persona, type Profile } from "@/features/personas/logic";
import { listMembers } from "@/features/tenants/api";
import { canManageMembers, memberErrorMessage, memberLabel, removeBlock, type MemberProfile } from "@/features/tenants/logic";
import { ConfirmDialog, CopyButton, CopyField, ListSkeleton, Notice } from "@/features/tenants/settings-ui";
import { useTenant } from "@/features/tenants/tenant-provider";
import { removeMember, resendInvite, revokeInvite, sendInvites, type SendResult } from "./invite-api";
import { inviteMessage, inviteStatus, parseEmails, STATUS_LABEL, type InviteRecord, type InviteStatus } from "./invite-logic";
import { readInvites } from "./invite-store";

const TONE: Record<InviteStatus, "neutral" | "info" | "success" | "danger"> = { invited: "info", expired: "danger", joined: "neutral", active: "success" };

function InviteForm({ tenantId, company, by, lines, onDone }: {
  tenantId: string; company: string; by: string; lines: LineOption[]; onDone: (r: SendResult) => void;
}) {
  const [text, setText] = useState("");
  const [persona, setPersona] = useState<Persona>("engineer");
  const [picked, setPicked] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const parsed = parseEmails(text);
  const toggle = (id: string) => setPicked((c) => (c.includes(id) ? c.filter((x) => x !== id) : [...c, id]));
  return (
    <form className="space-y-3 px-4 py-3" onSubmit={async (e) => {
      e.preventDefault();
      if (!parsed.valid.length) return;
      setBusy(true);
      const r = await sendInvites(tenantId, parsed.valid, { persona, lineIds: picked, by, company });
      setBusy(false);
      onDone(r);
      setText(r.failed.map((f) => f.email).join("\n"));
    }}>
      <div className="grid gap-3 md:grid-cols-[1fr_14rem]">
        <Field label="Email" hint="One or several: paste a list separated by commas or new lines.">
          <textarea rows={3} value={text} onChange={(e) => setText(e.target.value)} autoComplete="off" spellCheck={false}
            placeholder={"maria@example.com\nsam@example.com"}
            className="w-full rounded-md border border-line bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-faint focus-visible:outline-2 focus-visible:outline-accent" />
        </Field>
        <Field label="Role" hint={PERSONA_HINT[persona]}>
          <Select value={persona} onChange={(e) => setPersona(e.target.value as Persona)}>
            {PERSONAS.slice().sort((a, b) => ["manager", "maintenance", "engineer"].indexOf(a) - ["manager", "maintenance", "engineer"].indexOf(b))
              .map((p) => <option key={p} value={p}>{PERSONA_LABEL[p]}</option>)}
          </Select>
        </Field>
      </div>
      {lines.length > 0 && (
        <fieldset className="space-y-1">
          <legend className="text-sm font-medium text-ink">Lines</legend>
          <div className="flex flex-wrap gap-x-4 gap-y-1">
            {lines.map((l) => (
              <label key={l.id} className="flex min-h-9 items-center gap-2 text-sm text-ink">
                <input type="checkbox" checked={picked.includes(l.id)} onChange={() => toggle(l.id)} className="size-4 accent-[var(--color-accent,currentColor)]" />
                {l.name}<span className="text-xs text-ink-faint">{l.plant}</span>
              </label>
            ))}
          </div>
        </fieldset>
      )}
      {(parsed.invalid.length > 0 || parsed.tooMany > 0) && (
        <p role="status" className="text-xs text-danger">
          {parsed.invalid.length > 0 && <>Check these addresses: {parsed.invalid.slice(0, 5).join(", ")}. </>}
          {parsed.tooMany > 0 && <>Only the first 50 are invited at once; {parsed.tooMany} left out.</>}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" variant="primary" disabled={busy || !parsed.valid.length} className="h-10 sm:h-9">
          {busy ? "Inviting…" : parsed.valid.length > 1 ? `Send invites (${parsed.valid.length})` : "Send invite"}
        </Button>
        <span className="text-xs text-ink-faint">A role shapes Home and the sidebar. It does not change what someone is allowed to do.</span>
      </div>
    </form>
  );
}

function Fresh({ result, company, by }: { result: SendResult; company: string; by: string }) {
  return (
    <div className="space-y-3 border-t border-line px-4 py-3" data-fresh-invites>
      {result.failed.length > 0 && <Notice tone="danger" role="alert">Could not invite: {result.failed.map((f) => `${f.email} (${f.message})`).join("; ")}</Notice>}
      {result.sent.map((r) => (
        <div key={r.id} className="space-y-1">
          <CopyField label={`Invite link for ${r.email}`} value={r.link} />
          <CopyButton label={`Copy message for ${r.email}`}
            value={inviteMessage({ by, company, roleLabel: PERSONA_LABEL[r.persona], link: r.link })} />
        </div>
      ))}
      {result.sent.length > 0 && <p className="text-xs text-ink-muted">Send each person their own link. We keep only a fingerprint of it, so it cannot be shown again after you reload.</p>}
    </div>
  );
}

type Row = {
  key: string; name: string; email: string | null; role: string; lines: string[]; status: InviteStatus;
  member?: MemberProfile; invite?: InviteRecord; self: boolean;
};

export function TeamInvitePanel() {
  const { active, tenants, userId } = useTenant();
  const [members, setMembers] = useState<MemberProfile[] | null>(null);
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [lines, setLines] = useState<LineOption[]>([]);
  const [invites, setInvites] = useState<InviteRecord[]>([]);
  const [error, setError] = useState<unknown>(null);
  const [note, setNote] = useState<string | null>(null);
  const [fresh, setFresh] = useState<SendResult | null>(null);
  const [confirm, setConfirm] = useState<MemberProfile | null>(null);
  const [busy, setBusy] = useState(false);
  const [tick, setTick] = useState(0);
  const tenantId = active?.id ?? null;
  const by = (members?.find((m) => m.user_id === userId) && memberLabel(members.find((m) => m.user_id === userId)!).primary) || "";

  useEffect(() => {
    if (!tenantId) return;
    let live = true;
    Promise.resolve().then(() => { if (live) setInvites(readInvites(tenantId)); });
    listMembers(tenantId).then((m) => { if (live) { setMembers(m); setError(null); } }, (e) => { if (live) setError(e); });
    listMemberProfiles().then((p) => { if (live) setProfiles(p); }, () => {});
    loadAllLines().then((l) => { if (live) setLines(l); }, () => {});
    return () => { live = false; };
  }, [tenantId, tick]);

  const refresh = useCallback(() => setTick((t) => t + 1), []);

  if (!active) {
    return tenants === null ? <ListSkeleton label="Loading team" /> : (
      <EmptyState title="You are not in a company yet" body="Create a company, or open the invite link a colleague sent you to join theirs." />
    );
  }
  const manage = canManageMembers(active.role) || isAdminRole(active.role);
  const lineName = Object.fromEntries(lines.map((l) => [l.id, l.name]));
  const memberEmails = new Set((members ?? []).map((m) => m.email?.toLowerCase()).filter(Boolean));

  const rows: Row[] = [
    ...(members ?? []).map((m): Row => {
      const p = profiles.find((x) => x.user_id === m.user_id);
      const { primary } = memberLabel(m);
      const self = m.user_id === userId;
      const rec = invites.find((r) => r.email.toLowerCase() === m.email?.toLowerCase());
      return {
        key: m.user_id, name: m.name?.trim() || (m.email ? "No name set" : primary), email: m.email?.trim() || null,
        role: p ? PERSONA_LABEL[p.persona] : m.role, lines: (p?.lines ?? []).map((l) => lineName[l.line_id] ?? "A line"),
        status: inviteStatus({ joined: true, lastActiveAt: self ? new Date().toISOString() : rec?.lastActiveAt }), member: m, self,
      };
    }),
    ...invites.filter((r) => !memberEmails.has(r.email.toLowerCase())).map((r): Row => ({
      key: r.id, name: "Invited", email: r.email, role: PERSONA_LABEL[r.persona], lines: r.lineIds.map((id) => lineName[id] ?? "A line"),
      status: inviteStatus({ joined: !!r.joinedAt, expiresAt: r.expiresAt, lastActiveAt: r.lastActiveAt }), invite: r, self: false,
    })),
  ];

  async function run(fn: () => Promise<void>) {
    setNote(null);
    try { await fn(); } catch (e) { setError(e); }
  }

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader title={`Invite people to ${active.name}`}
          subtitle={manage ? "Each person gets a link with their role and lines already set. Nothing is sent by email; you share the link." : undefined} />
        {manage && tenantId ? (
          <>
            <InviteForm tenantId={tenantId} company={active.name} by={by} lines={lines} onDone={(r) => { setFresh(r); refresh(); }} />
            {fresh && <Fresh result={fresh} company={active.name} by={by} />}
          </>
        ) : (
          <p className="px-4 py-3 text-sm text-ink-muted">Only owners and admins can invite or remove people. Your role: <span className="capitalize">{active.role}</span>.</p>
        )}
      </Card>

      <section aria-labelledby="team-title" className="space-y-2">
        <div className="flex items-baseline justify-between">
          <h2 id="team-title" className="text-sm font-semibold text-ink">Team</h2>
          <span className="text-xs tabular-nums text-ink-muted">{rows.length} {rows.length === 1 ? "person" : "people"}</span>
        </div>
        {note && <Notice tone="info" role="status">{note}</Notice>}
        {error != null && <ErrorNotice error={error} />}
        {!members && error == null ? <ListSkeleton label="Loading members" /> : rows.length === 0 ? (
          <EmptyState title="No one here yet" body="Invite a colleague above. Once they open the link and sign in, they appear here." />
        ) : (
          <div className="overflow-x-auto rounded-lg border border-line bg-surface">
            <Table>
              <thead><tr><Th>Name</Th><Th>Role</Th><Th>Lines</Th><Th>Status</Th><Th className="text-right"><span className="sr-only">Actions</span></Th></tr></thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.key} data-team-row={r.email ?? r.name} className="last:[&>td]:border-b-0">
                    <Td className="font-medium">
                      <span>{r.invite ? r.email : r.name}</span>{r.self && <span className="ml-2 text-xs font-normal text-ink-muted">(you)</span>}
                      {!r.invite && r.email && <span className="block text-xs font-normal text-ink-muted">{r.email}</span>}
                    </Td>
                    <Td>{r.role}</Td>
                    <Td className="text-ink-muted">{r.lines.length ? r.lines.join(", ") : "No lines"}</Td>
                    <Td><Badge tone={TONE[r.status]}>{STATUS_LABEL[r.status]}</Badge></Td>
                    <Td className="text-right">
                      <div className="flex justify-end gap-1.5">
                        {manage && r.invite && (
                          <>
                            <Button size="sm" aria-label={`Resend invite to ${r.email}`} onClick={() => run(async () => {
                              await resendInvite(tenantId!, r.invite!, by, active.name);
                              setFresh({ sent: readInvites(tenantId!).filter((x) => x.email === r.invite!.email), failed: [] });
                              refresh();
                            })}>Resend</Button>
                            <Button size="sm" variant="danger" aria-label={`Revoke invite for ${r.email}`} onClick={() => run(async () => {
                              const ok = await revokeInvite(tenantId!, r.invite!);
                              setFresh(null);
                              setNote(ok ? `Revoked the invite for ${r.email}.` : `Removed ${r.email} from this list. The server cannot cancel the link yet, so it still works until ${new Date(r.invite!.expiresAt).toLocaleDateString()}.`);
                              refresh();
                            })}>Revoke</Button>
                          </>
                        )}
                        {r.member && (manage || r.self) && (
                          <Button size="sm" variant={removeBlock(members!, r.member.user_id) ? "ghost" : "danger"} title={removeBlock(members!, r.member.user_id) ?? ""}
                            aria-disabled={!!removeBlock(members!, r.member.user_id)}
                            onClick={() => { const b = removeBlock(members!, r.member!.user_id); if (b) setNote(b); else { setNote(null); setConfirm(r.member!); } }}>
                            {r.self ? "Leave" : "Remove"}
                          </Button>
                        )}
                      </div>
                    </Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          </div>
        )}
      </section>

      <ConfirmDialog open={!!confirm} busy={busy} onClose={() => setConfirm(null)}
        onConfirm={async () => {
          if (!confirm || !tenantId) return;
          setBusy(true);
          try { await removeMember(tenantId, confirm.user_id); refresh(); }
          catch (e) { setNote(memberErrorMessage(e) ?? (e instanceof Error ? e.message : "Could not remove the member")); }
          finally { setBusy(false); setConfirm(null); }
        }}
        title={confirm?.user_id === userId ? `Leave ${active.name}?` : `Remove ${confirm ? memberLabel(confirm).primary : ""}?`}
        body={confirm?.user_id === userId
          ? "You lose access to this company's plants and inventory. An admin can invite you again."
          : "They lose access to this company's plants and inventory right away. You can invite them again later."}
        confirmLabel={confirm?.user_id === userId ? "Leave company" : "Remove member"} />
    </div>
  );
}
