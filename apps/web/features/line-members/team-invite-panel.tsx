"use client";
/**
 * Settings › Team (brief 190, 330): invite several people at once with a job and a line; then one table of
 * everyone with a status (invited, joined, active in the last 7 days) and resend / revoke / remove. Nothing is sent by
 * email: the app makes links (and a short message to paste); mail is the inviter's own.
 */
import { useCallback, useEffect, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, Field, Input, Select, Table, Td, Th } from "@/components/ui/primitives";
import { loadAllLines, type LineOption } from "@/features/personas/all-lines";
import { listMemberProfiles } from "@/features/personas/api";
import { JOB_HINT, JOB_LABEL, JOB_PERSONA, JOBS, type Job } from "@/features/personas/jobs";
import { isAdminRole, PERSONA_LABEL, type Profile } from "@/features/personas/logic";
import { listInvites, listMembers, updateMember } from "@/features/tenants/api";
import { canManageMembers, memberErrorMessage, memberLabel, removeBlock, type MemberProfile } from "@/features/tenants/logic";
import { ConfirmDialog, CopyButton, CopyField, ListSkeleton, Notice } from "@/features/tenants/settings-ui";
import { useTenant } from "@/features/tenants/tenant-provider";
import { removeMember, resendInvite, revokeInvite, sendInvites, type SendResult } from "./invite-api";
import { inviteMessage, inviteStatus, parseEmails, STATUS_LABEL, type InviteRecord, type InviteStatus } from "./invite-logic";
import { readInvites } from "./invite-store";
import { useMayRead } from "@/features/access/may-read";

const TONE: Record<InviteStatus, "neutral" | "info" | "success" | "danger"> = { invited: "info", expired: "danger", joined: "neutral", active: "success" };

function InviteForm({ tenantId, company, by, lines, onDone }: {
  tenantId: string; company: string; by: string; lines: LineOption[]; onDone: (r: SendResult) => void;
}) {
  const [text, setText] = useState("");
  const [job, setJob] = useState<Job>("engineer");
  const [line, setLine] = useState("");
  const [busy, setBusy] = useState(false);
  const parsed = parseEmails(text);
  return (
    <form className="space-y-3 px-4 py-3" onSubmit={async (e) => {
      e.preventDefault();
      if (!parsed.valid.length) return;
      setBusy(true);
      const chosen = lines.find((l) => l.id === line);
      const r = await sendInvites(tenantId, parsed.valid, {
        persona: JOB_PERSONA[job], job, lineIds: line ? [line] : [], by, company, plant: chosen?.plant, lineNames: chosen ? [chosen.name] : undefined,
      });
      setBusy(false);
      onDone(r);
      setText(r.failed.map((f) => f.email).join("\n"));
    }}>
      {/* min-w-0: a line's long name must not widen the page. */}
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-[minmax(0,1fr)_14rem_14rem] [&>*]:min-w-0">
        <div className="sm:col-span-2 xl:col-span-1">
        <Field label="Email" hint="One or several: paste a list separated by commas or new lines.">
          <textarea rows={3} value={text} onChange={(e) => setText(e.target.value)} autoComplete="off" spellCheck={false}
            placeholder={"maria@example.com\nsam@example.com"}
            className="w-full rounded-md border border-line bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-faint focus-visible:outline-2 focus-visible:outline-accent" />
        </Field>
        </div>
        <Field label="Job" hint={JOB_HINT[job]}>
          <Select value={job} onChange={(e) => setJob(e.target.value as Job)}>
            {JOBS.map((j) => <option key={j} value={j}>{JOB_LABEL[j]}</option>)}
          </Select>
        </Field>
        <Field label="Line" hint="Their Home opens on it.">
          <Select value={line} onChange={(e) => setLine(e.target.value)}>
            <option value="">No line yet</option>
            {lines.map((l) => <option key={l.id} value={l.id}>{l.name} ({l.plant})</option>)}
          </Select>
        </Field>
      </div>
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
        <span className="text-xs text-ink-faint">A job shapes Home and the sidebar. Owner, admin and member decide who may manage the company.</span>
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
            value={inviteMessage({ by, company, roleLabel: r.job ? JOB_LABEL[r.job] : PERSONA_LABEL[r.persona], link: r.link })} />
        </div>
      ))}
      {result.sent.length > 0 && <p className="text-xs text-ink-muted">Send each person their own link. We keep only a fingerprint of it, so it cannot be shown again after you reload.</p>}
    </div>
  );
}

function OwnName({ current, onSave }: { current: string; onSave: (name: string) => void }) {
  const [name, setName] = useState(current);
  return (
    <form className="mt-1 flex gap-1.5" onSubmit={(e) => { e.preventDefault(); if (name.trim()) onSave(name.trim()); }}>
      <Input aria-label="Your name" value={name} maxLength={120} autoComplete="name" placeholder="Your name" className="h-9 w-40" onChange={(e) => setName(e.target.value)} />
      <Button size="sm" type="submit" disabled={!name.trim() || name.trim() === current}>Save name</Button>
    </form>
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
  const mayInvites = useMayRead("/tenants/{tenant_id}/invites");
  const by = (members?.find((m) => m.user_id === userId) && memberLabel(members.find((m) => m.user_id === userId)!).primary) || "";

  useEffect(() => {
    if (!tenantId || mayInvites === undefined) return;
    let live = true;
    // The server's list is the truth; this browser adds the links it made. Members may not list invites.
    (mayInvites ? listInvites(tenantId).catch(() => null) : Promise.resolve(null)).then((server) => {
      if (!live) return;
      const local = readInvites(tenantId);
      setInvites(server === null ? local : server.map((s): InviteRecord => local.find((r) => r.id === s.id) ?? {
        id: s.id, email: s.email, job: s.job ?? undefined, persona: s.job ? JOB_PERSONA[s.job] : "engineer",
        lineIds: s.line_id ? [s.line_id] : [], token: "", link: "", createdAt: "", expiresAt: s.expires_at,
      }));
    });
    listMembers(tenantId).then((m) => { if (live) { setMembers(m); setError(null); } }, (e) => { if (live) setError(e); });
    listMemberProfiles().then((p) => { if (live) setProfiles(p); }, () => {});
    loadAllLines().then((l) => { if (live) setLines(l); }, () => {});
    return () => { live = false; };
  }, [tenantId, tick, mayInvites]);

  const refresh = useCallback(() => setTick((t) => t + 1), []);

  if (!active) {
    return tenants === null ? <ListSkeleton label="Loading team" /> : (
      <EmptyState title="You are not in a company yet" body="Create a company, or open the invite link a colleague sent you to join theirs." />
    );
  }
  const manage = canManageMembers(active.role) || isAdminRole(active.role);
  const lineName = Object.fromEntries(lines.map((l) => [l.id, l.name]));
  const memberEmails = new Set((members ?? []).map((m) => m.email?.toLowerCase()).filter(Boolean));
  const jobLabel = (job: Job | null | undefined, persona: Profile["persona"]) => (job ? JOB_LABEL[job] : PERSONA_LABEL[persona]);

  const rows: Row[] = [
    ...(members ?? []).map((m): Row => {
      const p = profiles.find((x) => x.user_id === m.user_id);
      const self = m.user_id === userId;
      const rec = invites.find((r) => r.email.toLowerCase() === m.email?.toLowerCase());
      return {
        key: m.user_id, name: m.name?.trim() || "Name not set", email: m.email?.trim() || null,
        role: m.job || p ? jobLabel(m.job ?? p?.job, p?.persona ?? "engineer") : m.role,
        lines: (p?.lines ?? []).map((l) => lineName[l.line_id] ?? "A line"),
        status: inviteStatus({ joined: true, lastActiveAt: self ? new Date().toISOString() : rec?.lastActiveAt }), member: m, self,
      };
    }),
    ...invites.filter((r) => !memberEmails.has(r.email.toLowerCase())).map((r): Row => ({
      key: r.id, name: "Invited user", email: r.email, role: jobLabel(r.job, r.persona), lines: r.lineIds.map((id) => lineName[id] ?? "A line"),
      status: inviteStatus({ joined: !!r.joinedAt, expiresAt: r.expiresAt, lastActiveAt: r.lastActiveAt }), invite: r, self: false,
    })),
  ];

  // Admins change members and admins; only an owner changes an owner.
  const canChange = (m?: MemberProfile) => !!m && manage && (m.role !== "owner" || active.role === "owner");
  const who = (r: Row) => (r.name !== "Name not set" ? r.name : r.email ?? "this member");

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
                      <span>{r.name}</span>{r.self && <span className="ml-2 text-xs font-normal text-ink-muted">(you)</span>}
                      {r.email && <span className="block text-xs font-normal text-ink-muted">{r.email}</span>}
                      {r.self && r.member && <OwnName key={r.member.name ?? ""} current={r.member.name ?? ""}
                        onSave={(name) => run(async () => { await updateMember(tenantId!, r.member!.user_id, { name }); refresh(); })} />}
                    </Td>
                    <Td>
                      {canChange(r.member) ? (
                        <Select aria-label={`Job for ${who(r)}`} className="h-9 w-36" value={r.member!.job ?? ""}
                          onChange={(e) => run(async () => { await updateMember(tenantId!, r.member!.user_id, { job: e.target.value as Job }); refresh(); })}>
                          {!r.member!.job && <option value="">{r.role}</option>}
                          {JOBS.map((j) => <option key={j} value={j}>{JOB_LABEL[j]}</option>)}
                        </Select>
                      ) : r.role}
                    </Td>
                    <Td className="text-ink-muted">
                      {r.lines.length ? r.lines.join(", ") : "No lines"}
                      {canChange(r.member) && r.member!.job && lines.length > 0 && (
                        <Select aria-label={`Line for ${who(r)}`} className="mt-1 block h-9 w-40" value={r.member!.line_id ?? ""}
                          onChange={(e) => run(async () => { await updateMember(tenantId!, r.member!.user_id, { job: r.member!.job!, line_id: e.target.value }); refresh(); })}>
                          {!r.member!.line_id && <option value="">Set their line…</option>}
                          {lines.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
                        </Select>
                      )}
                    </Td>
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
                              setNote(ok ? `Revoked the invite for ${r.email}.` : `The invite for ${r.email} was already used or cancelled.`);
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
