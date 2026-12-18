"use client";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { FormField } from "@/components/form";
import { DataTable, type Column } from "@/components/ui/data-table";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, Field, Input, Select } from "@/components/ui/primitives";
import type { InviteIn } from "@/lib/types";
import { inviteMember, listMembers, removeMember } from "./api";
import {
  addPendingInvite, canManageMembers, expiresLabel, HANDOVER_PATH, inviteLink, isHandoverRequired, memberErrorMessage, memberLabel,
  removeBlock, type MemberProfile, type PendingInvite,
} from "./logic";
import { MEMBER_COLUMNS } from "./member-columns";
import { ConfirmDialog, CopyButton, CopyField, ListSkeleton, Notice } from "./settings-ui";
import { useTenant } from "./tenant-provider";

type Role = NonNullable<InviteIn["role"]>;
const ROLE_TONE = { owner: "accent", admin: "info", member: "neutral" } as const;

function RoleBadge({ role }: { role: string }) {
  return <Badge tone={ROLE_TONE[role as keyof typeof ROLE_TONE] ?? "neutral"}><span className="capitalize">{role}</span></Badge>;
}

function InviteForm({ tenantId, onInvited }: { tenantId: string; onInvited: (inv: PendingInvite) => void }) {
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role>("member");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [touched, setTouched] = useState(false);
  const emailError = touched && email.trim() && !/^\S+@\S+\.\S+$/.test(email.trim()) ? "Enter an email like tech@example.com." : null;
  return (
    <form className="space-y-3 px-4 py-3" onSubmit={async (e) => {
      e.preventDefault();
      setBusy(true); setError(null);
      try {
        const r = await inviteMember(tenantId, { email: email.trim(), role });
        onInvited({ email: r.invite.email, role: (r.invite.role ?? role) as Role, expires_at: r.invite.expires_at, link: inviteLink(window.location.origin, r.token) });
        setEmail("");
      } catch (err) { setError(err); } finally { setBusy(false); }
    }}>
      <div className="grid gap-3 sm:grid-cols-[1fr_10rem_auto] sm:items-end">
        <FormField id="invite-email" label="Email" required error={emailError}>
          <Input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} onBlur={() => setTouched(true)} placeholder="tech@example.com" autoComplete="off" />
        </FormField>
        <Field label="Role">
          <Select value={role} onChange={(e) => setRole(e.target.value as Role)}>
            <option value="member">Member</option>
            <option value="admin">Admin</option>
          </Select>
        </Field>
        <Button type="submit" variant="primary" disabled={busy || !email.trim()} className="h-10 sm:h-9">{busy ? "Inviting…" : "Send invite"}</Button>
      </div>
      <p className="text-xs text-ink-faint">Admins can invite people and manage API keys. Members can view and upload.</p>
      {error != null && <ErrorNotice error={error} />}
    </form>
  );
}

function PendingInvites({ invites, justAdded }: { invites: PendingInvite[]; justAdded: string | null }) {
  return (
    <Card>
      <CardHeader title="Pending invites" subtitle="Links created in this browser session. Each link works once and is shown only here, so copy it now." />
      {invites.length === 0 ? (
        <p className="px-4 py-4 text-sm text-ink-muted">No pending invites. Send one above; the link appears here to copy and share.</p>
      ) : (
        <ul className="divide-y divide-line">
          {invites.map((inv) => (
            <li key={inv.link} className="space-y-2 px-4 py-3">
              <div className="flex flex-wrap items-center gap-2">
                <span className="min-w-0 truncate font-medium text-ink">{inv.email}</span>
                <RoleBadge role={inv.role} />
                <span className="text-xs text-ink-faint">{expiresLabel(inv.expires_at)}</span>
                {justAdded !== inv.link && <span className="ml-auto"><CopyButton value={inv.link} label={`Copy invite link for ${inv.email}`} /></span>}
              </div>
              {justAdded === inv.link && (
                <div className="space-y-1">
                  <CopyField label={`Invite link for ${inv.email}`} value={inv.link} />
                  <p className="text-xs text-ink-muted">Send this link yourself. We keep only a fingerprint of it, so it cannot be shown again after you leave this page.</p>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

export function TeamView() {
  const { active, tenants, userId } = useTenant();
  const [members, setMembers] = useState<MemberProfile[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [removeError, setRemoveError] = useState<string | null>(null);
  const [needsHandover, setNeedsHandover] = useState(false);
  const [invites, setInvites] = useState<PendingInvite[]>([]);
  const [justAdded, setJustAdded] = useState<string | null>(null);
  const [pending, setPending] = useState<MemberProfile | null>(null);
  const [busy, setBusy] = useState(false);
  const [tick, setTick] = useState(0);
  const tenantId = active?.id ?? null;

  useEffect(() => {
    if (!tenantId) return;
    let live = true;
    listMembers(tenantId).then((m) => { if (live) { setMembers(m); setError(null); } }, (e) => { if (live) setError(e); });
    return () => { live = false; };
  }, [tenantId, tick]);

  const manage = canManageMembers(active?.role);
  const columns = useMemo<Column<MemberProfile>[]>(() => {
    const cells: Record<string, Column<MemberProfile>["cell"]> = {
      name: (m) => {
        const { primary } = memberLabel(m);
        const hasName = !!m.name?.trim();
        return <span className="font-medium">{hasName ? primary : <span className="font-normal text-ink-muted">{m.email ? "No name set" : primary}</span>}{m.user_id === userId && <span className="ml-2 text-xs font-normal text-ink-muted">(you)</span>}</span>;
      },
      email: (m) => <span className="text-ink-muted">{m.email?.trim() || <span className="text-ink-faint">Not shared</span>}</span>,
      role: (m) => <RoleBadge role={m.role} />,
      actions: (m) => {
        const self = m.user_id === userId;
        const block = members ? removeBlock(members, m.user_id) : null;
        return (manage || self) ? (
          <Button size="sm" variant={block ? "ghost" : "danger"} aria-disabled={!!block} title={block ?? ""} onClick={() => askRemove(m)}>{self ? "Leave" : "Remove"}</Button>
        ) : null;
      },
    };
    return MEMBER_COLUMNS.map((c) => ({ ...c, cell: cells[c.id] }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [members, userId, manage]);

  if (!active) {
    return tenants === null ? <ListSkeleton label="Loading team" /> : (
      <EmptyState title="You are not in a company yet" body="Create a company, or open the invite link a colleague sent you to join theirs." />
    );
  }

  function askRemove(m: MemberProfile) {
    if (!members) return;
    const block = removeBlock(members, m.user_id);
    if (block) { setRemoveError(block); return; }
    setRemoveError(null);
    setNeedsHandover(false);
    setPending(m);
  }

  async function confirmRemove() {
    if (!tenantId || !pending) return;
    setBusy(true);
    try {
      await removeMember(tenantId, pending.user_id);
      setPending(null);
      setTick((t) => t + 1);
    } catch (e) {
      setPending(null);
      setNeedsHandover(isHandoverRequired(e));
      setRemoveError(memberErrorMessage(e) ?? (e instanceof Error ? e.message : "Could not remove the member"));
    } finally {
      setBusy(false);
    }
  }

  const pendingSelf = pending?.user_id === userId;

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader title={`Invite people to ${active.name}`}
          subtitle={manage ? "They get a link to join this company. Nothing is sent by email; you share the link." : undefined} />
        {manage ? (
          <InviteForm tenantId={active.id} onInvited={(inv) => { setInvites((cur) => addPendingInvite(cur, inv)); setJustAdded(inv.link); }} />
        ) : (
          <p className="px-4 py-3 text-sm text-ink-muted">Only owners and admins can invite or remove people. Your role: <span className="capitalize">{active.role}</span>.</p>
        )}
      </Card>

      {manage && <PendingInvites invites={invites} justAdded={justAdded} />}

      <section aria-labelledby="members-title" className="space-y-2">
        <div className="flex items-baseline justify-between">
          <h2 id="members-title" className="text-sm font-semibold text-ink">Members</h2>
        </div>
        {removeError && (
          <Notice tone="danger">
            {removeError}
            {needsHandover && <> <Link href={HANDOVER_PATH} className="font-medium underline">Hand over their work</Link></>}
          </Notice>
        )}
        <DataTable<MemberProfile> tableId="team-members" label="Members" noun={{ one: "person", many: "people" }} columns={columns}
          rows={members} error={error} rowId={(m) => m.user_id} rowTestId="member-row" csvName="members" maxHeightClass="max-h-none"
          emptyText={{ title: "No members yet", body: "Invite a colleague above. Once they open the link and sign in, they appear here." }} />
      </section>

      <ConfirmDialog open={!!pending} busy={busy} onClose={() => setPending(null)} onConfirm={confirmRemove}
        title={pendingSelf ? `Leave ${active.name}?` : `Remove ${pending ? memberLabel(pending).primary : ""}?`}
        body={pendingSelf
          ? "You lose access to this company's plants and inventory. An admin can invite you again."
          : "They lose access to this company's plants and inventory right away. You can invite them again later."}
        confirmLabel={pendingSelf ? "Leave company" : "Remove member"} />
    </div>
  );
}
