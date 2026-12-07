"use client";
import { useEffect, useState } from "react";
import { CopyOnce } from "@/components/ui/copy-once";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Empty, Loading } from "@/components/ui/states";
import type { InviteIn, Member } from "@/lib/types";
import { inviteMember, listMembers, removeMember } from "./api";
import { canManageMembers, inviteLink, memberErrorMessage, removeBlock } from "./logic";
import { useTenant } from "./tenant-provider";

function InviteForm({ tenantId, onInvited }: { tenantId: string; onInvited: (link: string, email: string) => void }) {
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<NonNullable<InviteIn["role"]>>("member");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  return (
    <form className="flex flex-wrap items-end gap-2 border border-slate-300 bg-white p-3" onSubmit={async (e) => {
      e.preventDefault();
      setBusy(true); setError(null);
      try {
        const r = await inviteMember(tenantId, { email: email.trim(), role });
        onInvited(inviteLink(window.location.origin, r.token), r.invite.email);
        setEmail("");
      } catch (err) { setError(err); } finally { setBusy(false); }
    }}>
      <label className="flex flex-col gap-1">
        <span className="text-xs text-slate-600">Email</span>
        <input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="tech@example.com" className="w-64 border border-slate-400 px-2 py-1" />
      </label>
      <label className="flex flex-col gap-1">
        <span className="text-xs text-slate-600">Role</span>
        <select value={role} onChange={(e) => setRole(e.target.value as typeof role)} className="border border-slate-400 px-2 py-1">
          <option value="member">Member</option>
          <option value="admin">Admin</option>
        </select>
      </label>
      <button type="submit" disabled={busy || !email.trim()} className="bg-sky-800 px-3 py-1 text-white disabled:opacity-50">{busy ? "Inviting…" : "Invite"}</button>
      {error != null && <ErrorNotice error={error} className="w-full" />}
    </form>
  );
}

export function TeamView() {
  const { active, tenants, userId } = useTenant();
  const [members, setMembers] = useState<Member[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [removeError, setRemoveError] = useState<string | null>(null);
  const [invite, setInvite] = useState<{ link: string; email: string } | null>(null);
  const [tick, setTick] = useState(0);
  const tenantId = active?.id ?? null;

  useEffect(() => {
    if (!tenantId) return;
    let live = true;
    listMembers(tenantId).then((m) => { if (live) { setMembers(m); setError(null); } }, (e) => { if (live) setError(e); });
    return () => { live = false; };
  }, [tenantId, tick]);

  if (!active) return tenants === null ? <Loading /> : <Empty>You are not in a company yet.</Empty>;
  const manage = canManageMembers(active.role);

  async function remove(m: Member) {
    if (!tenantId || !members) return;
    const block = removeBlock(members, m.user_id);
    if (block) { setRemoveError(block); return; }
    const self = m.user_id === userId;
    if (!window.confirm(self ? `Leave ${active!.name}?` : `Remove this member from ${active!.name}?`)) return;
    setRemoveError(null);
    try {
      await removeMember(tenantId, m.user_id);
      setTick((t) => t + 1);
    } catch (e) {
      setRemoveError(memberErrorMessage(e) ?? (e instanceof Error ? e.message : "Could not remove the member"));
    }
  }

  return (
    <div className="space-y-3">
      <h1 className="text-lg font-semibold">Team: {active.name}</h1>
      {manage ? (
        <InviteForm tenantId={active.id} onInvited={(link, email) => setInvite({ link, email })} />
      ) : (
        <p className="text-slate-600">Only owners and admins can invite or remove people. Your role: {active.role}.</p>
      )}
      {invite && (
        <CopyOnce label={`Invite link for ${invite.email}`} value={invite.link}
          warning="This link is shown once. Send it to them yourself; we only keep a fingerprint of it, so it cannot be shown again."
          onDone={() => setInvite(null)} />
      )}
      {removeError && <p role="alert" className="border border-red-300 bg-red-50 p-2 text-red-800">{removeError}</p>}
      {error != null ? <ErrorNotice error={error} /> : !members ? <Loading /> : (
        <table className="w-full border border-slate-300 bg-white text-left">
          <thead className="bg-slate-50 text-xs uppercase text-slate-500"><tr><th className="px-3 py-2">User</th><th className="px-3 py-2">Role</th><th className="px-3 py-2" /></tr></thead>
          <tbody className="divide-y divide-slate-200">
            {members.map((m) => {
              const self = m.user_id === userId;
              const block = removeBlock(members, m.user_id);
              const allowed = manage || self;
              return (
                <tr key={m.user_id}>
                  <td className="px-3 py-2 font-mono text-xs">{m.user_id}{self && <span className="ml-2 rounded bg-slate-200 px-1 font-sans">you</span>}</td>
                  <td className="px-3 py-2 capitalize">{m.role}</td>
                  <td className="px-3 py-2 text-right">
                    {allowed && (
                      <span title={block ?? ""} className="inline-block">
                        <button type="button" onClick={() => remove(m)} aria-disabled={!!block}
                          className={`border px-2 py-0.5 ${block ? "cursor-not-allowed border-slate-300 text-slate-400" : "border-red-400 text-red-800"}`}>
                          {self ? "Leave" : "Remove"}
                        </button>
                      </span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </div>
  );
}
